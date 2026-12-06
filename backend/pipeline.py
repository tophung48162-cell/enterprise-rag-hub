"""Persistent parsing jobs and editable, source-preserving chunks."""
import json
import time
from uuid import uuid4

from fastapi import BackgroundTasks, HTTPException, Query
from pydantic import BaseModel, Field
from .parsing import parse_file, split_blocks, ParseError

class ParseOptions(BaseModel):
    ocr: bool = False

class ChunkEdit(BaseModel):
    text: str = Field(min_length=1, max_length=8000)


def install_pipeline(app, db, originals, now, require_kb, require_doc, gateway):
    with db() as conn:
        conn.executescript('''
        CREATE TABLE IF NOT EXISTS parsed_documents(
          documentId TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE,
          blocks TEXT NOT NULL, updated TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS chunks(
          id TEXT PRIMARY KEY, documentId TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
          kbId TEXT NOT NULL REFERENCES knowledge(id) ON DELETE CASCADE,
          text TEXT NOT NULL, page INTEGER, location TEXT NOT NULL,
          kind TEXT NOT NULL, position INTEGER NOT NULL, version INTEGER NOT NULL DEFAULT 1,
          vector TEXT, embeddingConfig TEXT, updated TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS chunks_scope ON chunks(kbId,documentId);
        CREATE TABLE IF NOT EXISTS jobs(
          id TEXT PRIMARY KEY, kbId TEXT NOT NULL REFERENCES knowledge(id) ON DELETE CASCADE,
          documentId TEXT REFERENCES documents(id) ON DELETE CASCADE,
          kind TEXT NOT NULL, status TEXT NOT NULL, error TEXT, created TEXT NOT NULL, updated TEXT NOT NULL);
        INSERT OR IGNORE INTO schema_versions VALUES(2);
        ''')
        # Older storage builds used page=1 for non-paginated documents.
        # Rebuild once to allow NULL instead of inventing a Word/Excel page number.
        columns = {row['name']: row for row in conn.execute('PRAGMA table_info(chunks)')}
        if columns['page']['notnull']:
            conn.execute('ALTER TABLE chunks RENAME TO chunks_legacy_v5')
            conn.execute("""CREATE TABLE chunks(
              id TEXT PRIMARY KEY, documentId TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
              kbId TEXT NOT NULL REFERENCES knowledge(id) ON DELETE CASCADE,
              text TEXT NOT NULL, page INTEGER, location TEXT NOT NULL, kind TEXT NOT NULL,
              position INTEGER NOT NULL, version INTEGER NOT NULL DEFAULT 1,
              vector TEXT, embeddingConfig TEXT, updated TEXT NOT NULL)""")
            conn.execute('INSERT INTO chunks SELECT * FROM chunks_legacy_v5')
            conn.execute("UPDATE chunks SET page=NULL WHERE documentId IN (SELECT id FROM documents WHERE kind!='PDF')")
            conn.execute('DROP TABLE chunks_legacy_v5')
            conn.execute('CREATE INDEX chunks_scope ON chunks(kbId,documentId)')
        conn.execute('INSERT OR IGNORE INTO schema_versions VALUES(6)')
        # Durable jobs do not pretend to resume after a process restart.
        conn.execute("UPDATE documents SET state='failed' WHERE state IN ('parsing','indexing')")
        conn.execute("UPDATE jobs SET status='failed', error='服务重启中断，请重试' WHERE status='running'")

    def replace_chunks(conn, document_id, kb, blocks):
        conn.execute('DELETE FROM chunks WHERE documentId=?', (document_id,))
        chunks = split_blocks(blocks, kb['chunkSize'], kb['overlap'], kb['strategy'])
        for i, chunk in enumerate(chunks):
            conn.execute('INSERT INTO chunks(id,documentId,kbId,text,page,location,kind,position,updated) VALUES(?,?,?,?,?,?,?,?,?)',
                         (uuid4().hex, document_id, kb['id'], chunk['text'], chunk['page'], chunk['location'], chunk['kind'], i, now()))
        conn.execute("UPDATE documents SET state='parsed', updated=? WHERE id=?", (now(), document_id))
        return len(chunks)

    def parse_job(job_id, kb_id, doc_id, use_ocr):
        try:
            with db() as conn:
                doc = require_doc(conn, kb_id, doc_id)
            ocr = (lambda image,mime: gateway.ocr(image,mime,kb_id)) if use_ocr else None
            blocks = parse_file(originals / doc['storageKey'], ocr)
            with db() as conn:
                conn.execute('BEGIN IMMEDIATE')
                kb = require_kb(conn, kb_id)
                require_doc(conn, kb_id, doc_id)
                conn.execute('INSERT OR REPLACE INTO parsed_documents VALUES(?,?,?)', (doc_id, json.dumps(blocks, ensure_ascii=False), now()))
                replace_chunks(conn, doc_id, kb, blocks)
                conn.execute("UPDATE jobs SET status='completed', updated=? WHERE id=?", (now(),job_id))
        except Exception as exc:
            error = str(exc) if isinstance(exc, (ParseError, HTTPException)) else '解析失败，请检查文件并重试'
            with db() as conn:
                conn.execute("UPDATE jobs SET status='failed',error=?,updated=? WHERE id=?", (error[:500],now(),job_id))
                conn.execute("UPDATE documents SET state='failed',updated=? WHERE id=?", (now(),doc_id))

    @app.post('/api/v1/knowledge/{kb_id}/documents/{doc_id}/parse', status_code=202)
    def start_parse(kb_id: str, doc_id: str, options: ParseOptions, background: BackgroundTasks):
        if options.ocr:
            gateway.config('ocr')  # Fail before enqueue if unconfigured.
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            doc = require_doc(conn, kb_id, doc_id)
            if doc['state'] in ('parsing','indexing'):
                raise HTTPException(409, '文件正在处理，请稍后')
            job_id = uuid4().hex
            conn.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?)', (job_id,kb_id,doc_id,'parse','running',None,now(),now()))
            conn.execute("UPDATE documents SET state='parsing',updated=? WHERE id=?", (now(),doc_id))
        background.add_task(parse_job,job_id,kb_id,doc_id,options.ocr)
        return {'jobId':job_id,'status':'running'}

    @app.get('/api/v1/knowledge/{kb_id}/jobs')
    def list_jobs(kb_id: str, limit: int = Query(50,ge=1,le=200)):
        with db() as conn:
            require_kb(conn,kb_id)
            return {'items':[dict(r) for r in conn.execute('SELECT * FROM jobs WHERE kbId=? ORDER BY created DESC LIMIT ?', (kb_id,limit))]}

    @app.get('/api/v1/knowledge/{kb_id}/documents/{doc_id}/chunks')
    def list_chunks(kb_id: str, doc_id: str, limit: int = Query(100,ge=1,le=200), offset: int = Query(0,ge=0)):
        with db() as conn:
            require_doc(conn,kb_id,doc_id)
            total=conn.execute('SELECT count(*) FROM chunks WHERE documentId=?',(doc_id,)).fetchone()[0]
            rows=conn.execute('SELECT id,documentId,kbId,text,page,location,kind,position,version,(vector IS NOT NULL) AS indexed FROM chunks WHERE documentId=? ORDER BY position LIMIT ? OFFSET ?', (doc_id,limit,offset)).fetchall()
            return {'items':[dict(r) for r in rows],'total':total}

    @app.patch('/api/v1/knowledge/{kb_id}/chunks/{chunk_id}')
    def edit_chunk(kb_id: str,chunk_id: str,body: ChunkEdit):
        if not body.text.strip():
            raise HTTPException(422,'分块文字不能为空')
        with db() as conn:
            require_kb(conn,kb_id)
            row=conn.execute('SELECT c.*,d.state FROM chunks c JOIN documents d ON d.id=c.documentId WHERE c.id=? AND c.kbId=?',(chunk_id,kb_id)).fetchone()
            if not row:
                raise HTTPException(404,'分块不存在')
            if row['state'] in ('parsing','indexing'):
                raise HTTPException(409,'处理进行中，暂不能编辑')
            conn.execute('UPDATE chunks SET text=?,version=version+1,vector=NULL,embeddingConfig=NULL,updated=? WHERE id=?',(body.text,now(),chunk_id))
            conn.execute("UPDATE documents SET state='parsed',updated=? WHERE id=?",(now(),row['documentId']))
        return {'id':chunk_id,'indexed':False}

    @app.post('/api/v1/knowledge/{kb_id}/documents/{doc_id}/rechunk')
    def rechunk(kb_id: str,doc_id: str):
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            doc=require_doc(conn,kb_id,doc_id)
            if doc['state'] in ('parsing','indexing'):
                raise HTTPException(409,'文件正在处理')
            parsed=conn.execute('SELECT blocks FROM parsed_documents WHERE documentId=?',(doc_id,)).fetchone()
            if not parsed:
                raise HTTPException(409,'请先解析文件')
            count=replace_chunks(conn,doc_id,require_kb(conn,kb_id),json.loads(parsed['blocks']))
        return {'chunks':count,'state':'parsed'}

    return replace_chunks
