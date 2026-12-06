"""Knowledge storage, parsing, retrieval and grounded LangChain service."""
import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from uuid import uuid4

from fastapi import FastAPI, File, HTTPException, Query, UploadFile, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

KINDS = {'.pdf': 'PDF', '.doc': 'Word', '.docx': 'Word', '.md': 'Markdown',
         '.png': '图片', '.jpg': '图片', '.jpeg': '图片', '.webp': '图片',
         '.xls': '表格', '.xlsx': '表格', '.csv': '表格'}
MAX_FILE = 50 * 1024 * 1024

def now():
    return datetime.now(timezone.utc).isoformat()

class KnowledgeInput(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=150)
    description: str = Field(default='', max_length=4000)
    department: str = Field(default='', max_length=150)
    color: str = Field(default='blue', max_length=30)
    published: bool = False
    managed: bool = True
    embedding: str = Field(default='', max_length=200)
    rerank: str = Field(default='', max_length=200)
    chunkSize: int = Field(default=800, ge=100, le=4000)
    overlap: int = Field(default=120, ge=0, le=3999)
    strategy: str = Field(default='structure', pattern='^(structure|length|table)$')

    @model_validator(mode='after')
    def check_overlap(self):
        if self.overlap >= self.chunkSize:
            raise ValueError('重叠长度必须小于分块长度')
        return self

class KnowledgePatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: Optional[str] = None
    description: Optional[str] = None
    department: Optional[str] = None
    color: Optional[str] = None
    published: Optional[bool] = None
    managed: Optional[bool] = None
    embedding: Optional[str] = None
    rerank: Optional[str] = None
    chunkSize: Optional[int] = None
    overlap: Optional[int] = None
    strategy: Optional[str] = None


def create_app(data_dir=None, transport=None, require_access=True, frontend_dir=None):
    root = Path(data_dir or os.getenv('RAG_DATA_DIR', Path(__file__).parent / 'data')).resolve()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(root, 0o700)
    originals = root / 'originals'
    originals.mkdir(exist_ok=True)
    database = root / 'hub.sqlite3'

    @contextmanager
    def db():
        conn = sqlite3.connect(str(database), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    with db() as conn:
        conn.execute('PRAGMA journal_mode=WAL')
        conn.executescript('''
        CREATE TABLE IF NOT EXISTS schema_versions(version INTEGER PRIMARY KEY);
        INSERT OR IGNORE INTO schema_versions VALUES(1);
        CREATE TABLE IF NOT EXISTS knowledge(
          id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, description TEXT NOT NULL,
          department TEXT NOT NULL, color TEXT NOT NULL, published INTEGER NOT NULL,
          managed INTEGER NOT NULL, embedding TEXT NOT NULL, rerank TEXT NOT NULL,
          chunkSize INTEGER NOT NULL, overlap INTEGER NOT NULL, strategy TEXT NOT NULL,
          created TEXT NOT NULL, updated TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS documents(
          id TEXT PRIMARY KEY, kbId TEXT NOT NULL REFERENCES knowledge(id) ON DELETE RESTRICT,
          name TEXT NOT NULL, kind TEXT NOT NULL, sizeBytes INTEGER NOT NULL,
          sha256 TEXT NOT NULL, storageKey TEXT NOT NULL UNIQUE,
          state TEXT NOT NULL DEFAULT 'uploaded', created TEXT NOT NULL, updated TEXT NOT NULL,
          UNIQUE(kbId, name), UNIQUE(kbId, sha256));
        CREATE INDEX IF NOT EXISTS documents_kb ON documents(kbId);
        ''')

    app = FastAPI(title='知枢 · RAG API', version='0.2.0', description='真实存储、解析、检索和 LangChain 问答。模型能力需配置服务商密钥；访问 API 需要服务访问码。')
    origins = os.getenv('RAG_ALLOWED_ORIGINS', 'http://127.0.0.1:4173,http://localhost:4173').split(',')
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'], allow_headers=['Content-Type'])

    @app.middleware('http')
    async def check_origin(request, call_next):
        if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
            origin = request.headers.get('origin')
            if origin and origin not in origins:
                return JSONResponse(status_code=403, content={'detail': '来源未获允许'})
        return await call_next(request)

    @app.exception_handler(sqlite3.IntegrityError)
    async def conflict(_request, _exc):
        return JSONResponse(status_code=409, content={'detail': '名称或文件内容重复，或关联数据发生变化'})

    def require_kb(conn, kb_id):
        row = conn.execute('SELECT * FROM knowledge WHERE id=?', (kb_id,)).fetchone()
        if row is None:
            raise HTTPException(404, '知识库不存在')
        return dict(row)

    def kb_view(row):
        result = dict(row)
        result['published'] = bool(result['published'])
        result['managed'] = bool(result['managed'])
        with db() as conn:
            result['documents'] = conn.execute('SELECT count(*) FROM documents WHERE kbId=?', (result['id'],)).fetchone()[0]
            result['indexedDocuments'] = conn.execute("SELECT count(*) FROM documents WHERE kbId=? AND state='ready'", (result['id'],)).fetchone()[0]
            result['chunks'] = conn.execute('SELECT count(*) FROM chunks WHERE kbId=?', (result['id'],)).fetchone()[0]
        return result

    def doc_view(row):
        result = dict(row)
        result.pop('storageKey', None)
        with db() as conn:
            chunk_count = conn.execute('SELECT count(*) FROM chunks WHERE documentId=?', (result['id'],)).fetchone()[0]
        result.update(chunks=chunk_count, progress=100 if result['state'] in ('parsed','ready') else 0, parser='已解析' if chunk_count else '待解析', size=f"{result['sizeBytes'] / 1024:.1f} KB")
        result['downloadUrl'] = f"/api/v1/knowledge/{result['kbId']}/documents/{result['id']}/original"
        return result

    def require_doc(conn, kb_id, doc_id):
        require_kb(conn, kb_id)
        row = conn.execute('SELECT * FROM documents WHERE id=? AND kbId=?', (doc_id, kb_id)).fetchone()
        if row is None:
            raise HTTPException(404, '文件不存在')
        return dict(row)

    @app.get('/api/v1/health')
    def health():
        with db() as conn:
            conn.execute('SELECT 1').fetchone()
        return {'status': 'ok', 'frontend': getattr(app.state,'frontend_served',False), 'schemaVersion': 8, 'capabilities': ['knowledge','original-files','parsing','cloud-ocr','vector-search','rerank','langchain-chat','access-control','usage-logs']}

    @app.get('/api/v1/knowledge')
    def list_knowledge(request: Request, q: str = Query('', max_length=150), department: str = Query('', max_length=150), limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
        with db() as conn:
            args = (q, q, department, department)
            where = "WHERE (?='' OR instr(name, ?)>0) AND (?='' OR department=?)"
            principal = request.state.principal
            if principal['role'] != 'admin':
                ids = principal['kbIds']
                where += ' AND id IN (' + ','.join('?' for _ in ids) + ')'
                args += tuple(ids)
                if principal['role'] == 'user':
                    where += ' AND published=1'
            total = conn.execute('SELECT count(*) FROM knowledge ' + where, args).fetchone()[0]
            rows = conn.execute('SELECT * FROM knowledge ' + where + ' ORDER BY created DESC, id LIMIT ? OFFSET ?', args + (limit, offset)).fetchall()
        return {'items': [kb_view(r) for r in rows], 'total': total}

    @app.post('/api/v1/knowledge', status_code=201)
    def create_knowledge(body: KnowledgeInput, request: Request):
        item = dict(id=uuid4().hex, **body.model_dump(), created=now(), updated=now())
        with db() as conn:
            conn.execute('INSERT INTO knowledge (' + ','.join(item) + ') VALUES (' + ','.join('?' for _ in item) + ')', tuple(item.values()))
            principal = request.state.principal
            if principal['role'] == 'manager':
                conn.execute('UPDATE access_keys SET kbIds=? WHERE id=?', (json.dumps(principal['kbIds'] + [item['id']]), principal['id']))
        return kb_view(item)

    @app.get('/api/v1/knowledge/{kb_id}')
    def get_knowledge(kb_id: str):
        with db() as conn:
            return kb_view(require_kb(conn, kb_id))

    @app.patch('/api/v1/knowledge/{kb_id}')
    def update_knowledge(kb_id: str, body: KnowledgePatch):
        from pydantic import ValidationError
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            current = require_kb(conn, kb_id)
            if conn.execute("SELECT 1 FROM documents WHERE kbId=? AND state IN ('parsing','indexing')", (kb_id,)).fetchone():
                raise HTTPException(409, '知识库正在处理，请稍后修改配置')
            merged = {k: current[k] for k in KnowledgeInput.model_fields}
            merged.update(body.model_dump(exclude_unset=True))
            try:
                validated = KnowledgeInput.model_validate(merged).model_dump()
            except ValidationError:
                raise HTTPException(422, '字段无效，请检查名称、分块长度和重叠长度')
            if any(current[key] != validated[key] for key in ('embedding','chunkSize','overlap','strategy')):
                conn.execute('UPDATE chunks SET vector=NULL,embeddingConfig=NULL WHERE kbId=?', (kb_id,))
                conn.execute("UPDATE documents SET state='parsed' WHERE kbId=? AND state='ready'", (kb_id,))
            validated['updated'] = now()
            conn.execute('UPDATE knowledge SET ' + ','.join(k + '=?' for k in validated) + ' WHERE id=?', tuple(validated.values()) + (kb_id,))
            return kb_view(require_kb(conn, kb_id))

    @app.delete('/api/v1/knowledge/{kb_id}', status_code=204)
    def delete_knowledge(kb_id: str):
        with db() as conn:
            require_kb(conn, kb_id)
            if conn.execute('SELECT 1 FROM documents WHERE kbId=?', (kb_id,)).fetchone():
                raise HTTPException(409, '请先删除知识库内文件，再删除知识库')
            if conn.execute('SELECT 1 FROM application_knowledge WHERE kbId=?', (kb_id,)).fetchone():
                raise HTTPException(409, '知识库仍被问答应用关联，请先调整应用')
            conn.execute('DELETE FROM knowledge WHERE id=?', (kb_id,))

    @app.get('/api/v1/knowledge/{kb_id}/documents')
    def list_documents(kb_id: str, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
        with db() as conn:
            require_kb(conn, kb_id)
            total = conn.execute('SELECT count(*) FROM documents WHERE kbId=?', (kb_id,)).fetchone()[0]
            rows = conn.execute('SELECT * FROM documents WHERE kbId=? ORDER BY created DESC, id LIMIT ? OFFSET ?', (kb_id, limit, offset)).fetchall()
        return {'items': [doc_view(row) for row in rows], 'total': total}

    @app.post('/api/v1/knowledge/{kb_id}/documents', status_code=201)
    def upload_documents(kb_id: str, files: list[UploadFile] = File(...)):
        written = []
        try:
            if not 1 <= len(files) <= 20:
                raise HTTPException(422, '每批支持 1 至 20 个文件')
            with db() as conn:
                # Serialize uploads and deletion so a parent cannot vanish mid-write.
                conn.execute('BEGIN IMMEDIATE')
                require_kb(conn, kb_id)
                items = []
                for upload in files:
                    name = upload.filename or ''
                    if not name.strip() or len(name) > 255 or any(c in name for c in ('/', '\\')) or any(ord(c) < 32 for c in name):
                        raise HTTPException(422, '文件名无效')
                    suffix = Path(name).suffix.lower()
                    if suffix not in KINDS:
                        raise HTTPException(415, '不支持的文件格式')
                    doc_id = uuid4().hex
                    key = doc_id + suffix
                    target = originals / key
                    written.append(target)
                    length, digest = 0, hashlib.sha256()
                    with target.open('xb') as output:
                        while True:
                            block = upload.file.read(1024 * 1024)
                            if not block:
                                break
                            length += len(block)
                            if length > MAX_FILE:
                                raise HTTPException(413, '单文件不得超过 50 MB')
                            digest.update(block)
                            output.write(block)
                        output.flush()
                        os.fsync(output.fileno())
                    if length == 0:
                        raise HTTPException(422, '文件不能为空')
                    item = dict(id=doc_id, kbId=kb_id, name=name, kind=KINDS[suffix], sizeBytes=length, sha256=digest.hexdigest(), storageKey=key, state='uploaded', created=now(), updated=now())
                    conn.execute('INSERT INTO documents (' + ','.join(item) + ') VALUES (' + ','.join('?' for _ in item) + ')', tuple(item.values()))
                    items.append(doc_view(item))
                conn.execute('UPDATE knowledge SET updated=? WHERE id=?', (now(), kb_id))
            return {'items': items}
        except BaseException:
            for path in written:
                path.unlink(missing_ok=True)
            raise
        finally:
            for upload in files:
                upload.file.close()

    @app.get('/api/v1/knowledge/{kb_id}/documents/{doc_id}')
    def get_document(kb_id: str, doc_id: str):
        with db() as conn:
            return doc_view(require_doc(conn, kb_id, doc_id))

    @app.get('/api/v1/knowledge/{kb_id}/documents/{doc_id}/original')
    def download_original(kb_id: str, doc_id: str):
        with db() as conn:
            item = require_doc(conn, kb_id, doc_id)
        path = originals / item['storageKey']
        if not path.is_file():
            raise HTTPException(410, '原文件缺失，请从备份恢复')
        return FileResponse(path, filename=item['name'], media_type='application/octet-stream', headers={'X-Content-Type-Options': 'nosniff'})

    @app.delete('/api/v1/knowledge/{kb_id}/documents/{doc_id}', status_code=204)
    def delete_document(kb_id: str, doc_id: str):
        # Commit metadata first: interruption can leave an unreferenced file but never a live broken reference.
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            item = require_doc(conn, kb_id, doc_id)
            if item['state'] in ('parsing', 'indexing'):
                raise HTTPException(409, '文件正在处理，请稍后删除')
            conn.execute('DELETE FROM documents WHERE id=?', (doc_id,))
            conn.execute('UPDATE knowledge SET updated=? WHERE id=?', (now(), kb_id))
        (originals / item['storageKey']).unlink(missing_ok=True)

    from .gateway import Gateway, install_gateway
    from .pipeline import install_pipeline
    gateway = Gateway(db, root, now, transport)
    install_pipeline(app, db, originals, now, require_kb, require_doc, gateway)
    install_gateway(app, gateway)
    from .retrieval import Retriever, install_retrieval
    retriever = Retriever(db, gateway, now, require_kb, require_doc)
    install_retrieval(app, retriever)
    app.state.retriever = retriever
    from .access import AccessControl, install_access
    access = AccessControl(db, root, now, require_access)
    from .applications import ApplicationService, install_applications
    applications = ApplicationService(db, gateway, access, now)
    access.applications = applications
    install_applications(app, applications)
    from .chat import install_chat
    install_chat(app, db, gateway, retriever, now, require_kb, applications)
    install_access(app, access, db, now)
    from .workbench import install_workbench
    install_workbench(app, db, access, applications, gateway)
    app.state.applications = applications
    app.state.access = access
    app.state.gateway = gateway
    app.state.db = db
    from .limits import BodyLimit
    app.add_middleware(BodyLimit)
    if frontend_dir is not None or os.getenv('RAG_SERVE_FRONTEND') == '1':
        from .frontend import install_frontend
        install_frontend(app,frontend_dir or Path(__file__).resolve().parent.parent / 'dist')
    return app

app = create_app()
