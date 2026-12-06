"""Dashboard aggregates only persisted records visible to the current principal."""
import json
from fastapi import Request

def install_workbench(app,db,access,applications,gateway):
    @app.get('/api/v1/workbench')
    def workbench(request: Request):
        principal=request.state.principal
        with db() as conn:
            knowledge=[dict(r) for r in conn.execute('SELECT * FROM knowledge ORDER BY updated DESC')]
            knowledge=[k for k in knowledge if access.allowed_kb(principal,k['id'])]
            ids=[k['id'] for k in knowledge];marks=','.join('?' for _ in ids)
            docs=[dict(r) for r in conn.execute(f'SELECT id,state FROM documents WHERE kbId IN ({marks})',tuple(ids))]
            rows=[dict(r) for r in conn.execute('SELECT * FROM applications ORDER BY updated DESC')]
            visible=[applications.view(r,principal) for r in rows if applications.can_read(r,principal)]
            jobs=[]
            if principal['role']!='user':
                jobs=[dict(r) for r in conn.execute(f'''SELECT j.*,k.name AS knowledgeName,d.name AS documentName
                    FROM jobs j JOIN knowledge k ON k.id=j.kbId LEFT JOIN documents d ON d.id=j.documentId
                    WHERE j.kbId IN ({marks}) ORDER BY j.created DESC LIMIT 8''',tuple(ids))]
            if principal['role']=='admin':
                calls=conn.execute('SELECT count(*) FROM chat_runs').fetchone()[0]
            else:
                session_rows=conn.execute('SELECT id,kbIds FROM chat_sessions' + (' WHERE actor=?' if principal['role']=='user' else ''), (principal['id'],) if principal['role']=='user' else ())
                sessions=[r['id'] for r in session_rows
                          if all(access.allowed_kb(principal,k) for k in json.loads(r['kbIds']))]
                callmarks=','.join('?' for _ in sessions)
                calls=conn.execute(f'SELECT count(*) FROM chat_runs WHERE sessionId IN ({callmarks})',tuple(sessions)).fetchone()[0]
        models=[gateway.public(c) for c in ('ocr','embedding','rerank','llm')]
        return {'metrics':{'knowledge':len(ids),'documents':len(docs),'indexedDocuments':sum(d['state']=='ready' for d in docs),
                           'applications':len(visible),'publishedApplications':sum(a['published'] for a in visible),'queries':calls},
                'applications':visible[:6],'jobs':jobs,'modelStatus':[{k:m.get(k) for k in ('capability','configured','enabled')} for m in models]}
