"""Server-side capability keys. Roles in the prototype never grant API access."""
import hashlib
import json
import os
import re
import secrets
import time
from threading import Lock
from datetime import datetime,timezone,timedelta
from uuid import uuid4

from fastapi import HTTPException,Request,Response,Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel,Field,ConfigDict
from typing import Literal

class AccessInput(BaseModel):
    role: Literal['admin','manager','user']
    name: str = Field(min_length=1,max_length=100)
    kbIds: list[str] = Field(default_factory=list,max_length=1000)
    days: int = Field(default=30,ge=1,le=365)

class SessionCode(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra='forbid')
    token: str = Field(min_length=20,max_length=300)

class AccessControl:
    def __init__(self,db,root,now,enabled=True):
        self.db,self.now,self.enabled=db,now,enabled
        self.failures = {}
        self.failure_lock = Lock()
        with db() as conn:
            conn.executescript('''
            CREATE TABLE IF NOT EXISTS access_keys(
              id TEXT PRIMARY KEY,name TEXT NOT NULL,digest TEXT NOT NULL UNIQUE,
              role TEXT NOT NULL,kbIds TEXT NOT NULL,expires TEXT NOT NULL,revoked INTEGER NOT NULL DEFAULT 0,created TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS audit_logs(
              id TEXT PRIMARY KEY,actor TEXT NOT NULL,method TEXT NOT NULL,path TEXT NOT NULL,status INTEGER NOT NULL,created TEXT NOT NULL);
            INSERT OR IGNORE INTO schema_versions VALUES(5);
            ''')
            if not conn.execute("SELECT 1 FROM access_keys WHERE role='admin' AND revoked=0").fetchone():
                token=secrets.token_urlsafe(40)
                conn.execute('INSERT INTO access_keys VALUES(?,?,?,?,?,?,?,?)',(uuid4().hex,'本机初始化管理员',self.digest(token),'admin','[]',(datetime.now(timezone.utc)+timedelta(days=365)).isoformat(),0,now()))
                path=root/'admin-access-token'
                fd=os.open(str(path),os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
                with os.fdopen(fd,'w') as output:output.write(token+'\n')
                os.chmod(path,0o600)

    @staticmethod
    def digest(token):return hashlib.sha256(token.encode()).hexdigest()

    def principal(self,request):
        if not self.enabled:return {'id':'local-admin','role':'admin','kbIds':[]}
        authorization=request.headers.get('authorization','')
        token=authorization[7:] if authorization.startswith('Bearer ') else request.cookies.get('rag_access','')
        return self.lookup(token)

    def lookup(self,token):
        with self.db() as conn:
            row=conn.execute('SELECT * FROM access_keys WHERE digest=? AND revoked=0 AND expires>?',(self.digest(token),self.now())).fetchone()
        if not row:raise HTTPException(401,'尚未连接或服务访问已失效，请重新连接')
        return {'id':row['id'],'name':row['name'],'role':row['role'],'kbIds':json.loads(row['kbIds'])}

    def allowed_kb(self,principal,kb_id):
        if principal['role']=='admin':return True
        if kb_id not in principal['kbIds']:return False
        if principal['role']=='manager':return True
        with self.db() as conn:
            row=conn.execute('SELECT published FROM knowledge WHERE id=?',(kb_id,)).fetchone()
        return bool(row and row['published'])

    async def authorize(self,request):
        principal=self.principal(request);request.state.principal=principal
        path=request.url.path;method=request.method
        if principal['role']=='admin':return
        if path in ('/api/v1/access/me','/api/v1/workbench','/api/v1/model-catalog'):return
        if path=='/api/v1/applications' or path.startswith('/api/v1/applications/'):
            if method=='GET' or principal['role']=='manager':return
            raise HTTPException(403,'使用者不能管理问答应用')
        if path in ('/api/v1/knowledge','/api/v1/health'):
            if method=='GET' or method=='POST' and principal['role']=='manager':return
            raise HTTPException(403,'当前访问码无此权限')
        match=re.match(r'^/api/v1/knowledge/([^/]+)',path)
        if match:
            kb_id=match.group(1)
            if not self.allowed_kb(principal,kb_id):raise HTTPException(403,'无此知识库访问权限')
            if principal['role']=='manager':return
            if method=='GET' and ('/jobs' not in path) or method=='POST' and path.endswith('/search'):return
            raise HTTPException(403,'使用者不能修改知识库')
        if path=='/api/v1/chat/sessions' and method=='POST':
            body=await request.json()
            if isinstance(body,dict) and body.get('assistantId'):
                self.applications.published(body['assistantId'],principal)
                return
            ids=body.get('kbIds',[]) if isinstance(body,dict) else []
            if not isinstance(ids,list) or any(not isinstance(k,str) for k in ids):
                raise HTTPException(422,'知识库列表格式无效')
            if not ids or any(not self.allowed_kb(principal,k) for k in ids):raise HTTPException(403,'会话包含未获授权知识库')
            return
        match=re.match(r'^/api/v1/chat/sessions/([^/]+)',path)
        if match:
            with self.db() as conn:
                row=conn.execute('SELECT actor,kbIds FROM chat_sessions WHERE id=?',(match.group(1),)).fetchone()
            if not row or row['actor']!=principal['id']:raise HTTPException(404,'会话不存在')
            if any(not self.allowed_kb(principal,k) for k in json.loads(row['kbIds'])):raise HTTPException(403,'会话知识库权限已改变')
            return
        if path=='/api/v1/chat/sessions' and method=='GET':return
        if path.startswith('/api/v1/chat/runs/') and path.endswith('/stop'):return # endpoint enforces ownership
        if path in ('/api/v1/usage-logs','/api/v1/chat-runs') and principal['role']=='manager':return
        raise HTTPException(403,'仅管理员可访问此接口')


def install_access(app,control,db,now):
    @app.middleware('http')
    async def access_middleware(request,call_next):
        public=('/api/v1/health','/api/v1/access/session')
        path=request.url.path
        try:
            if path.startswith('/api/v1') and path not in public and request.method!='OPTIONS':
                await control.authorize(request)
            response=await call_next(request)
        except HTTPException as exc:
            response=JSONResponse(status_code=exc.status_code,content={'detail':exc.detail})
        except (ValueError,TypeError):
            response=JSONResponse(status_code=422,content={'detail':'请求格式无效'})
        if path.startswith('/api/v1') and request.method not in ('GET','OPTIONS'):
            principal=getattr(request.state,'principal',{})
            with db() as conn:
                conn.execute('INSERT INTO audit_logs VALUES(?,?,?,?,?,?)',(uuid4().hex,principal.get('id','anonymous'),request.method,path,response.status_code,now()))
        return response

    @app.post('/api/v1/access/session')
    def authenticate(body: SessionCode,response: Response,request: Request):
        host=request.client.host if request.client else 'local'
        clock=time.monotonic()
        with control.failure_lock:
            attempts=[t for t in control.failures.get(host,[]) if clock-t<60]
            control.failures[host]=attempts
            if len(attempts)>=10:raise HTTPException(429,'访问码验证过于频繁，请一分钟后重试')
        try:
            principal=control.lookup(body.token)
        except HTTPException:
            with control.failure_lock:control.failures[host].append(clock)
            raise HTTPException(401,'服务访问码无效或已过期，请复制访问码文件中的内容，不是文件路径') from None
        with control.failure_lock:control.failures.pop(host,None)
        request.state.principal=principal
        response.set_cookie('rag_access',body.token,httponly=True,samesite='strict',max_age=43200,path='/api/v1')
        return principal

    @app.delete('/api/v1/access/session')
    def clear_session(response: Response):
        response.delete_cookie('rag_access',path='/api/v1')
        return {'status':'ok'}

    @app.get('/api/v1/access/me')
    def me(request: Request):return request.state.principal

    @app.post('/api/v1/access/keys',status_code=201)
    def issue(body: AccessInput):
        token=secrets.token_urlsafe(40);key_id=uuid4().hex
        with db() as conn:
            for kb_id in body.kbIds:
                if not conn.execute('SELECT 1 FROM knowledge WHERE id=?',(kb_id,)).fetchone():raise HTTPException(422,'指定的知识库不存在')
            conn.execute('INSERT INTO access_keys VALUES(?,?,?,?,?,?,?,?)',(key_id,body.name,control.digest(token),body.role,json.dumps(body.kbIds),(datetime.now(timezone.utc)+timedelta(days=body.days)).isoformat(),0,now()))
        return {'id':key_id,'token':token,'role':body.role,'kbIds':body.kbIds}

    @app.get('/api/v1/access/keys')
    def keys():
        with db() as conn:
            return {'items':[dict(r) for r in conn.execute('SELECT id,name,role,kbIds,expires,revoked,created FROM access_keys ORDER BY created DESC')]}

    @app.delete('/api/v1/access/keys/{key_id}',status_code=204)
    def revoke(key_id: str,request: Request):
        with db() as conn:
            if key_id==request.state.principal['id']:raise HTTPException(409,'请使用另一个管理员访问码撤销当前码，避免失去管理入口')
            if not conn.execute('UPDATE access_keys SET revoked=1 WHERE id=?',(key_id,)).rowcount:raise HTTPException(404,'访问码不存在')

    @app.get('/api/v1/audit-logs')
    def audits(limit: int = Query(50,ge=1,le=200),offset: int = Query(0,ge=0)):
        with db() as conn:
            total=conn.execute('SELECT count(*) FROM audit_logs').fetchone()[0]
            return {'items':[dict(r) for r in conn.execute('SELECT * FROM audit_logs ORDER BY created DESC LIMIT ? OFFSET ?',(limit,offset))],'total':total}

    @app.get('/api/v1/usage-logs')
    def usage(request: Request,limit: int = Query(50,ge=1,le=200),offset: int = Query(0,ge=0)):
        principal=request.state.principal
        where='';params=()
        if principal['role']!='admin':
            ids=principal['kbIds'];where=' WHERE kbId IN ('+','.join('?' for _ in ids)+')';params=tuple(ids)
        with db() as conn:
            total=conn.execute('SELECT count(*) FROM usage_logs'+where,params).fetchone()[0]
            rows=conn.execute('SELECT * FROM usage_logs'+where+' ORDER BY created DESC LIMIT ? OFFSET ?',params+(limit,offset))
            return {'items':[dict(r) for r in rows],'total':total,'tokenSource':'provider-reported; null means unavailable'}

    @app.get('/api/v1/chat-runs')
    def runs(request: Request,limit: int = Query(50,ge=1,le=200),offset: int = Query(0,ge=0)):
        principal=request.state.principal
        with db() as conn:
            rows=[dict(r) for r in conn.execute("""SELECT r.*,s.kbIds,s.assistantId FROM chat_runs r
                 JOIN chat_sessions s ON s.id=r.sessionId ORDER BY r.created DESC""")]
        if principal['role']!='admin':
            rows=[r for r in rows if all(control.allowed_kb(principal,k) for k in json.loads(r['kbIds']))]
        for row in rows:
            row['citations']=json.loads(row['citations'])
            row['kbIds']=json.loads(row['kbIds'])
            row['usage']=json.loads(row['usage']) if row['usage'] else None
        return {'items':rows[offset:offset+limit],'total':len(rows)}
