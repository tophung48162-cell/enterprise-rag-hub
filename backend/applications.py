"""Persisted applications with separate draft and published configuration snapshots."""
import json
from typing import Optional
from uuid import uuid4
from fastapi import HTTPException, Request, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator

class ApplicationInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=1,max_length=100)
    description: str = Field(default='',max_length=2000)
    kbIds: list[str] = Field(default_factory=list,max_length=8)
    model: str = Field(default='',max_length=200)
    prompt: str = Field(default='请清楚、简洁地回答问题。',min_length=1,max_length=4000)
    topK: int = Field(default=5,ge=1,le=20)
    threshold: float = Field(default=0.25,ge=-1,le=1)
    rerank: bool = False

    @model_validator(mode='after')
    def unique_knowledge(self):
        if len(set(self.kbIds)) != len(self.kbIds):
            raise ValueError('关联知识库不能重复')
        return self

class ApplicationUpdate(ApplicationInput):
    version: int = Field(ge=1)

class PublishInput(BaseModel):
    version: int = Field(ge=1)

class ApplicationService:
    def __init__(self,db,gateway,access,now):
        self.db,self.gateway,self.access,self.now=db,gateway,access,now
        with db() as conn:
            conn.executescript('''
            CREATE TABLE IF NOT EXISTS applications(
              id TEXT PRIMARY KEY, owner TEXT NOT NULL, draft TEXT NOT NULL,
              publishedConfig TEXT, version INTEGER NOT NULL DEFAULT 1,
              publishedVersion INTEGER, created TEXT NOT NULL, updated TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS application_knowledge(
              applicationId TEXT NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
              kbId TEXT NOT NULL REFERENCES knowledge(id) ON DELETE RESTRICT,
              PRIMARY KEY(applicationId,kbId));
            INSERT OR IGNORE INTO schema_versions VALUES(7);
            ''')

    def read(self,conn,app_id):
        row=conn.execute('SELECT * FROM applications WHERE id=?',(app_id,)).fetchone()
        if not row:raise HTTPException(404,'问答应用不存在')
        return dict(row)

    def manage(self,row,principal):
        if principal['role']=='admin':return True
        if principal['role']!='manager':return False
        draft=json.loads(row['draft'])
        published=json.loads(row['publishedConfig']) if row['publishedConfig'] else {}
        ids=set(draft['kbIds']+published.get('kbIds',[]))
        return (bool(ids) or row['owner']==principal['id']) and all(self.access.allowed_kb(principal,k) for k in ids)

    def check_ids(self,conn,ids,principal):
        for kb_id in ids:
            if not conn.execute('SELECT 1 FROM knowledge WHERE id=?',(kb_id,)).fetchone():raise HTTPException(422,'关联的知识库不存在')
            if not self.access.allowed_kb(principal,kb_id):raise HTTPException(403,'无权关联此知识库')

    def can_read(self,row,principal):
        if self.manage(row,principal):return True
        if not row['publishedConfig']:return False
        return all(self.access.allowed_kb(principal,k) for k in json.loads(row['publishedConfig'])['kbIds'])

    def readiness(self,config,check_fingerprints=False):
        issues=[]
        if not config['kbIds']:issues.append('请至少关联一个知识库')
        actual={}
        for capability in ('llm','embedding')+ (('rerank',) if config['rerank'] else ()):
            try:actual[capability]=self.gateway.config(capability)
            except HTTPException as error:issues.append(str(error.detail))
        llm=actual.get('llm')
        if llm and config['model']!=llm['model']:issues.append('应用模型与当前 LLM 配置不一致，请重新选择并发布')
        if check_fingerprints:
            for capability,current in actual.items():
                if config.get(capability+'Fingerprint')!=current['fingerprint']:issues.append(f'{capability} 配置已变更，请重新发布应用')
        embedding=actual.get('embedding')
        if embedding:
            with self.db() as conn:
                for kb_id in config['kbIds']:
                    row=conn.execute('''SELECT k.name, EXISTS(SELECT 1 FROM chunks c JOIN documents d ON d.id=c.documentId
                      WHERE c.kbId=k.id AND d.state='ready' AND c.vector IS NOT NULL AND c.embeddingConfig=?) AS ready
                      FROM knowledge k WHERE k.id=?''',(embedding['fingerprint'],kb_id)).fetchone()
                    if not row:issues.append('关联知识库已删除')
                    elif not row['ready']:issues.append(f'「{row["name"]}」尚无可用索引')
        return list(dict.fromkeys(issues)),actual

    def view(self,row,principal):
        manage=self.manage(row,principal)
        config=json.loads(row['draft'] if manage else row['publishedConfig'])
        public={key:config[key] for key in ApplicationInput.model_fields}
        published=json.loads(row['publishedConfig']) if row['publishedConfig'] else None
        reasons=self.readiness(published,True)[0] if published else ['应用尚未发布']
        return dict(id=row['id'],**public,version=row['version'] if manage else row['publishedVersion'],
                    publishedVersion=row['publishedVersion'],published=bool(published),
                    hasUnpublishedChanges=bool(published and row['version']!=row['publishedVersion']),
                    canManage=manage,canChat=bool(published and not reasons),unavailableReasons=reasons,
                    created=row['created'],updated=row['updated'])

    def published(self,app_id,principal):
        with self.db() as conn:row=self.read(conn,app_id)
        if not row['publishedConfig']:raise HTTPException(409,'应用尚未发布')
        config=json.loads(row['publishedConfig'])
        if any(not self.access.allowed_kb(principal,k) for k in config['kbIds']):raise HTTPException(403,'无权使用该应用关联的知识库')
        reasons,_=self.readiness(config,True)
        if reasons:raise HTTPException(409,'；'.join(reasons))
        return row,config

    def references(self,conn,app_id,draft,published):
        conn.execute('DELETE FROM application_knowledge WHERE applicationId=?',(app_id,))
        ids=set(draft['kbIds']+(published.get('kbIds',[]) if published else []))
        for kb_id in ids:conn.execute('INSERT INTO application_knowledge VALUES(?,?)',(app_id,kb_id))


def install_applications(app,service):
    @app.get('/api/v1/applications')
    def list_applications(request: Request,limit: int = Query(50,ge=1,le=200),offset: int = Query(0,ge=0)):
        principal=request.state.principal
        with service.db() as conn:rows=[dict(r) for r in conn.execute('SELECT * FROM applications ORDER BY created DESC,id')]
        rows=[r for r in rows if service.can_read(r,principal)]
        return {'items':[service.view(r,principal) for r in rows[offset:offset+limit]],'total':len(rows)}

    @app.post('/api/v1/applications',status_code=201)
    def create_application(body: ApplicationInput,request: Request):
        principal=request.state.principal
        if principal['role']=='user':raise HTTPException(403,'使用者不能创建应用')
        with service.db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            service.check_ids(conn,body.kbIds,principal)
            app_id=uuid4().hex
            conn.execute('INSERT INTO applications VALUES(?,?,?,?,?,?,?,?)',(app_id,principal['id'],body.model_dump_json(),None,1,None,service.now(),service.now()))
            service.references(conn,app_id,body.model_dump(),None)
            row=service.read(conn,app_id)
        return service.view(row,principal)

    @app.get('/api/v1/applications/{app_id}')
    def get_application(app_id: str,request: Request):
        with service.db() as conn:row=service.read(conn,app_id)
        if not service.can_read(row,request.state.principal):raise HTTPException(404,'问答应用不存在')
        return service.view(row,request.state.principal)

    @app.put('/api/v1/applications/{app_id}')
    def update_application(app_id: str,body: ApplicationUpdate,request: Request):
        principal=request.state.principal
        with service.db() as conn:
            conn.execute('BEGIN IMMEDIATE');row=service.read(conn,app_id)
            if not service.manage(row,principal):raise HTTPException(403,'无权编辑此应用')
            if row['version']!=body.version:raise HTTPException(409,'应用已被修改，请刷新后重试')
            draft=body.model_dump(exclude={'version'});service.check_ids(conn,body.kbIds,principal)
            conn.execute('UPDATE applications SET draft=?,version=version+1,updated=? WHERE id=?',(json.dumps(draft,ensure_ascii=False),service.now(),app_id))
            service.references(conn,app_id,draft,json.loads(row['publishedConfig']) if row['publishedConfig'] else None)
            updated=service.read(conn,app_id)
        return service.view(updated,principal)

    @app.post('/api/v1/applications/{app_id}/publish')
    def publish(app_id: str,body: PublishInput,request: Request):
        principal=request.state.principal
        with service.db() as conn:
            conn.execute('BEGIN IMMEDIATE');row=service.read(conn,app_id)
            if not service.manage(row,principal):raise HTTPException(403,'无权发布此应用')
            if row['version']!=body.version:raise HTTPException(409,'草稿已变更，请刷新后发布')
            draft=json.loads(row['draft']);service.check_ids(conn,draft['kbIds'],principal)
            reasons,configs=service.readiness(draft)
            if reasons:raise HTTPException(409,'；'.join(reasons))
            published={**draft,**{c+'Fingerprint':v['fingerprint'] for c,v in configs.items()}}
            conn.execute('UPDATE applications SET publishedConfig=?,publishedVersion=version,updated=? WHERE id=?',(json.dumps(published,ensure_ascii=False),service.now(),app_id))
            conn.execute("UPDATE chat_runs SET stop=1 WHERE status='running' AND sessionId IN (SELECT id FROM chat_sessions WHERE assistantId=?)", (app_id,))
            service.references(conn,app_id,draft,published);updated=service.read(conn,app_id)
        return service.view(updated,principal)

    @app.post('/api/v1/applications/{app_id}/unpublish')
    def unpublish(app_id: str,request: Request):
        principal=request.state.principal
        with service.db() as conn:
            conn.execute('BEGIN IMMEDIATE');row=service.read(conn,app_id)
            if not service.manage(row,principal):raise HTTPException(403,'无权撤回此应用')
            conn.execute('UPDATE applications SET publishedConfig=NULL,publishedVersion=NULL,updated=? WHERE id=?',(service.now(),app_id))
            conn.execute("UPDATE chat_runs SET stop=1 WHERE status='running' AND sessionId IN (SELECT id FROM chat_sessions WHERE assistantId=?)", (app_id,))
            service.references(conn,app_id,json.loads(row['draft']),None);updated=service.read(conn,app_id)
        return service.view(updated,principal)

    @app.delete('/api/v1/applications/{app_id}',status_code=204)
    def delete(app_id: str,request: Request):
        with service.db() as conn:
            conn.execute('BEGIN IMMEDIATE');row=service.read(conn,app_id)
            if not service.manage(row,request.state.principal):raise HTTPException(403,'无权删除此应用')
            if row['publishedConfig']:raise HTTPException(409,'请先撤回发布再删除应用')
            conn.execute('DELETE FROM applications WHERE id=?',(app_id,))
