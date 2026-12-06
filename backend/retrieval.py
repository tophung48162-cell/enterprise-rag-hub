"""Exact cosine vector index persisted in SQLite, with atomic versioned rebuilds."""
import json
import math
import time
from uuid import uuid4
from fastapi import BackgroundTasks, HTTPException
from pydantic import BaseModel, Field

class SearchInput(BaseModel):
    query: str = Field(min_length=1,max_length=4000)
    topK: int = Field(default=5,ge=1,le=20)
    threshold: float = Field(default=0.25,ge=-1,le=1)
    rerank: bool = False

def cosine(left,right):
    if len(left)!=len(right):raise HTTPException(409,'向量维度不一致，请重建索引')
    denominator=math.sqrt(sum(x*x for x in left)*sum(x*x for x in right))
    return sum(x*y for x,y in zip(left,right))/denominator if denominator else 0.0

class Retriever:
    def __init__(self,db,gateway,now,require_kb,require_doc):
        self.db,self.gateway,self.now,self.require_kb,self.require_doc=db,gateway,now,require_kb,require_doc

    def index_job(self,job_id,kb_id,doc_id):
        try:
            config=self.gateway.config('embedding')
            with self.db() as conn:
                rows=[dict(r) for r in conn.execute('SELECT * FROM chunks WHERE documentId=? ORDER BY position',(doc_id,))]
            if not rows:raise HTTPException(409,'没有可索引分块，请先解析文件')
            vectors=[]
            for start in range(0,len(rows),10):
                vectors.extend(self.gateway.embed([r['text'] for r in rows[start:start+10]],kb_id,config))
            dimensions={len(v) for v in vectors}
            if len(dimensions)!=1:raise HTTPException(502,'批次间向量维度不一致')
            with self.db() as conn:
                conn.execute('BEGIN IMMEDIATE')
                current=self.gateway.config('embedding')
                if current['fingerprint']!=config['fingerprint']:raise HTTPException(409,'向量模型配置发生变化，请重新构建')
                self.require_doc(conn,kb_id,doc_id)
                for row,vector in zip(rows,vectors):
                    changed=conn.execute('UPDATE chunks SET vector=?,embeddingConfig=?,updated=? WHERE id=? AND version=?',
                                        (json.dumps(vector),config['fingerprint'],self.now(),row['id'],row['version'])).rowcount
                    if changed!=1:raise HTTPException(409,'分块已改变，请重试')
                conn.execute("UPDATE documents SET state='ready',updated=? WHERE id=?",(self.now(),doc_id))
                conn.execute("UPDATE jobs SET status='completed',updated=? WHERE id=?",(self.now(),job_id))
        except Exception as exc:
            error=exc.detail if isinstance(exc,HTTPException) else '索引构建失败，请检查模型并重试'
            with self.db() as conn:
                conn.execute("UPDATE documents SET state='parsed',updated=? WHERE id=?",(self.now(),doc_id))
                conn.execute("UPDATE jobs SET status='failed',error=?,updated=? WHERE id=?",(str(error)[:500],self.now(),job_id))

    def search(self,kb_ids,body):
        if not body.query.strip():raise HTTPException(422,'问题不能为空')
        start=time.perf_counter()
        config=self.gateway.config('embedding')
        marks=','.join('?' for _ in kb_ids)
        with self.db() as conn:
            for kb_id in kb_ids:self.require_kb(conn,kb_id)
            rows=[dict(r) for r in conn.execute(f'''SELECT c.id,c.documentId,c.kbId,c.text,c.page,c.location,c.kind,c.vector,d.name
                FROM chunks c JOIN documents d ON c.documentId=d.id
                WHERE c.kbId IN ({marks}) AND c.vector IS NOT NULL AND c.embeddingConfig=? AND d.state='ready' ''',tuple(kb_ids)+(config['fingerprint'],))]
        if len(rows)>20000:raise HTTPException(409,'当前单机精确索引超过 2 万分块，请迁移向量引擎')
        if not rows:return {'items':[],'durationMs':(time.perf_counter()-start)*1000,'index':'sqlite-exact-cosine'}
        vector=self.gateway.embed([body.query],kb_ids[0],config)[0]
        hits=[]
        for row in rows:
            score=cosine(vector,json.loads(row.pop('vector')))
            if score>=body.threshold:
                hits.append({**row,'score':score,'downloadUrl':f"/api/v1/knowledge/{row['kbId']}/documents/{row['documentId']}/original"})
        hits.sort(key=lambda h:h['score'],reverse=True)
        hits=hits[:max(body.topK*4,20) if body.rerank else body.topK]
        if body.rerank and hits:hits=self.gateway.rerank(body.query,hits,body.topK,kb_ids[0])
        if self.gateway.config('embedding')['fingerprint']!=config['fingerprint']:raise HTTPException(409,'模型配置已改变，请重试检索')
        return {'items':hits,'durationMs':(time.perf_counter()-start)*1000,'index':'sqlite-exact-cosine'}


def install_retrieval(app,retriever):
    @app.post('/api/v1/knowledge/{kb_id}/documents/{doc_id}/index',status_code=202)
    def start_index(kb_id: str,doc_id: str,background: BackgroundTasks):
        retriever.gateway.config('embedding')
        with retriever.db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            doc=retriever.require_doc(conn,kb_id,doc_id)
            if doc['state'] not in ('parsed','ready'):raise HTTPException(409,'请先完成解析，或等待现有任务结束')
            if not conn.execute('SELECT 1 FROM chunks WHERE documentId=?',(doc_id,)).fetchone():raise HTTPException(409,'没有可索引分块')
            job_id=uuid4().hex
            conn.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?)',(job_id,kb_id,doc_id,'index','running',None,retriever.now(),retriever.now()))
            conn.execute("UPDATE documents SET state='indexing',updated=? WHERE id=?",(retriever.now(),doc_id))
        background.add_task(retriever.index_job,job_id,kb_id,doc_id)
        return {'jobId':job_id,'status':'running'}

    @app.post('/api/v1/knowledge/{kb_id}/search')
    def search(kb_id: str,body: SearchInput):return retriever.search([kb_id],body)
