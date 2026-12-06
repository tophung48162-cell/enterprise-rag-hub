import pytest
from fastapi.testclient import TestClient
from backend.app import create_app

def test_parse_api_and_edit_invalidation(tmp_path):
    with TestClient(create_app(tmp_path, require_access=False)) as c:
        kb=c.post('/api/v1/knowledge',json={'name':'解析测试'}).json()['id'];base='/api/v1/knowledge/'+kb
        doc=c.post(base+'/documents',files={'files':('actual.md','差旅报销上限为600元。'.encode())}).json()['items'][0]['id'];url=base+'/documents/'+doc
        assert c.post(url+'/parse',json={'ocr':False}).status_code==202
        jobs=c.get(base+'/jobs').json()['items'];assert jobs[0]['status']=='completed',jobs
        assert c.get(url).json()['state']=='parsed'
        chunks=c.get(url+'/chunks').json()['items'];assert chunks[0]['text']=='差旅报销上限为600元。'
        assert c.patch(base+'/chunks/'+chunks[0]['id'],json={'text':'修订后的600元标准'}).json()['indexed']==False
        assert c.post(url+'/rechunk').json()['chunks']==1
        assert c.get(url+'/chunks').json()['items'][0]['text']=='差旅报销上限为600元。'
        assert c.post(url+'/parse',json={'ocr':True}).status_code==409

def test_failed_job_has_actionable_error(tmp_path):
    with TestClient(create_app(tmp_path, require_access=False)) as c:
        kb=c.post('/api/v1/knowledge',json={'name':'失败测试'}).json()['id'];base='/api/v1/knowledge/'+kb
        doc=c.post(base+'/documents',files={'files':('broken.pdf',b'broken')}).json()['items'][0]['id']
        c.post(base+'/documents/'+doc+'/parse',json={})
        assert c.get(base+'/documents/'+doc).json()['state']=='failed'
        job=c.get(base+'/jobs').json()['items'][0];assert job['status']=='failed' and '解析' in job['error']

def test_cloud_ocr_adapter_to_persistent_chunks(tmp_path):
    import io,json,httpx
    from PIL import Image
    from backend.tests.test_retrieval import configure,vendor
    app=create_app(tmp_path,require_access=False,transport=httpx.MockTransport(vendor))
    with TestClient(app) as c:
        configure(c,'ocr','qwen-vl-ocr')
        kb=c.post('/api/v1/knowledge',json={'name':'OCR 契约测试'}).json()['id'];base='/api/v1/knowledge/'+kb
        image=io.BytesIO();Image.new('RGB',(30,30),'white').save(image,format='PNG')
        doc=c.post(base+'/documents',files={'files':('scan.png',image.getvalue())}).json()['items'][0]['id'];url=base+'/documents/'+doc
        assert c.post(url+'/parse',json={'ocr':True}).status_code==202
        chunks=c.get(url+'/chunks').json()['items'];assert chunks[0]['text']=='OCR 文字' and chunks[0]['kind']=='ocr'
        logs=c.get('/api/v1/usage-logs').json()['items'];assert logs[0]['totalTokens']==13 and logs[0]['kbId']==kb

def test_existing_nonnullable_page_schema_migrates(tmp_path):
    import sqlite3
    with sqlite3.connect(str(tmp_path/'hub.sqlite3')) as conn:
        conn.execute('''CREATE TABLE chunks(id TEXT PRIMARY KEY, documentId TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
          kbId TEXT NOT NULL REFERENCES knowledge(id) ON DELETE CASCADE, text TEXT NOT NULL,
          page INTEGER NOT NULL,location TEXT NOT NULL,kind TEXT NOT NULL,position INTEGER NOT NULL,
          version INTEGER NOT NULL DEFAULT 1,vector TEXT,embeddingConfig TEXT,updated TEXT NOT NULL)''')
    app=create_app(tmp_path,require_access=False)
    with app.state.db() as conn:
        columns={r['name']:r for r in conn.execute('PRAGMA table_info(chunks)')}
        assert columns['page']['notnull']==0
        assert conn.execute('SELECT max(version) FROM schema_versions').fetchone()[0]>=6
