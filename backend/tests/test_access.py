import json
from fastapi.testclient import TestClient
from backend.app import create_app

def test_api_roles_scopes_cookie_revocation_and_audit(tmp_path):
    app=create_app(tmp_path)
    with TestClient(app) as admin:
        assert admin.get('/api/v1/knowledge').status_code==401
        token=(tmp_path/'admin-access-token').read_text().strip()
        response=admin.post('/api/v1/access/session',json={'token':token})
        assert response.status_code==200 and 'HttpOnly' in response.headers['set-cookie']
        assert admin.get('/api/v1/access/me').json()['role']=='admin'
        first=admin.post('/api/v1/knowledge',json={'name':'授权库','published':True}).json()['id']
        second=admin.post('/api/v1/knowledge',json={'name':'私有库'}).json()['id']
        manager=admin.post('/api/v1/access/keys',json={'name':'库管理员','role':'manager','kbIds':[first]}).json()
        user=admin.post('/api/v1/access/keys',json={'name':'读者','role':'user','kbIds':[first,second]}).json()
        with TestClient(app) as reader:
            reader.headers['Authorization']='Bearer '+user['token']
            assert [r['id'] for r in reader.get('/api/v1/knowledge').json()['items']]==[first]
            assert reader.get('/api/v1/knowledge/'+second).status_code==403
            assert reader.post('/api/v1/knowledge',json={'name':'越权创建'}).status_code==403
            assert reader.put('/api/v1/model-configs/llm',json={'model':'x'}).status_code==403
            assert reader.get('/api/v1/usage-logs').status_code==403
            assert reader.post('/api/v1/chat/sessions',json={'kbIds':[second]}).status_code==403
            assert reader.post('/api/v1/chat/sessions',json={'kbIds':[first]}).status_code==201
            assert admin.delete('/api/v1/access/keys/'+user['id']).status_code==204
            assert reader.get('/api/v1/knowledge').status_code==401
        with TestClient(app) as manager_client:
            manager_client.headers['Authorization']='Bearer '+manager['token']
            assert manager_client.get('/api/v1/knowledge/'+second).status_code==403
            made=manager_client.post('/api/v1/knowledge',json={'name':'管理员创建'}).json()['id']
            assert manager_client.get('/api/v1/knowledge/'+made).status_code==200
            assert manager_client.get('/api/v1/model-configs').status_code==403
        audits=admin.get('/api/v1/audit-logs').json()['items']
        assert any(a['status']==403 for a in audits)
        assert all('token' not in a['path'] for a in audits)
        assert 'digest' not in admin.get('/api/v1/access/keys').text

def test_session_ownership_and_csrf(tmp_path):
    app=create_app(tmp_path)
    with TestClient(app) as c:
        c.headers['Authorization']='Bearer '+(tmp_path/'admin-access-token').read_text().strip()
        kb=c.post('/api/v1/knowledge',json={'name':'范围','published':True}).json()['id']
        session=c.post('/api/v1/chat/sessions',json={'kbIds':[kb]}).json()['id']
        key=c.post('/api/v1/access/keys',json={'name':'reader','role':'user','kbIds':[kb]}).json()['token']
        with TestClient(app) as reader:
            reader.headers['Authorization']='Bearer '+key
            assert reader.get('/api/v1/chat/sessions/'+session).status_code==404
        assert c.put('/api/v1/model-configs/llm',json={'model':'x'},headers={'Origin':'https://evil.example'}).status_code==403

def test_copying_entire_access_file_with_whitespace_authenticates(tmp_path):
    app=create_app(tmp_path)
    raw=(tmp_path/'admin-access-token').read_text()
    assert raw.endswith('\n')
    with TestClient(app) as c:
        response=c.post('/api/v1/access/session',json={'token':' \n'+raw+'\t '})
        assert response.status_code==200,response.text
        assert c.get('/api/v1/access/me').json()['role']=='admin'
        invalid=c.post('/api/v1/access/session',json={'token':'not-a-valid-access-token'})
        assert invalid.status_code==401
        assert '无效或已过期' in invalid.json()['detail']
        assert '真实工作区' not in invalid.text and 'not-a-valid-access-token' not in invalid.text
