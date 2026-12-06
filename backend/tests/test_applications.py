"""Application lifecycle against persisted storage and simulated HTTP vendor contracts."""
import httpx
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.tests.test_retrieval import configure,prepared
from backend.tests.test_chat import streaming_vendor

def draft(client,kb,name='差旅助手'):
    result=client.post('/api/v1/applications',json={'name':name,'description':'回答差旅问题','kbIds':[kb],'model':'llm','prompt':'仅回答差旅资料','topK':3,'threshold':0.2})
    assert result.status_code==201,result.text
    return result.json()

def test_published_snapshot_chat_edit_conflict_unpublish_and_restart(tmp_path):
    app=create_app(tmp_path,require_access=False,transport=httpx.MockTransport(streaming_vendor))
    with TestClient(app) as c:
        configure(c,'embedding');configure(c,'llm');kb,base,url=prepared(c)
        item=draft(c,kb)
        assert not item['published'] and not item['canChat']
        assert c.post('/api/v1/chat/sessions',json={'assistantId':item['id']}).status_code==409
        published=c.post('/api/v1/applications/'+item['id']+'/publish',json={'version':1})
        assert published.status_code==200,published.text
        assert published.json()['canChat']
        session=c.post('/api/v1/chat/sessions',json={'assistantId':item['id'],'kbIds':['ignored'],'prompt':'ignored'}).json()
        assert session['kbIds']==[kb] and session['assistantVersion']==1
        result=c.post('/api/v1/chat/sessions/'+session['id']+'/stream',json={'question':'报销标准'})
        assert '600元 [1]' in result.text,result.text
        updated=c.put('/api/v1/applications/'+item['id'],json={'name':'差旅助手新版','kbIds':[kb],'model':'llm','prompt':'新的提示词','topK':2,'threshold':0.1,'version':1})
        assert updated.status_code==200 and updated.json()['hasUnpublishedChanges']
        with app.state.db() as conn:
            import json
            row=conn.execute('SELECT publishedConfig FROM applications WHERE id=?',(item['id'],)).fetchone()
            assert json.loads(row['publishedConfig'])['prompt']=='仅回答差旅资料'
        assert c.post('/api/v1/applications/'+item['id']+'/publish',json={'version':1}).status_code==409
        assert c.post('/api/v1/applications/'+item['id']+'/publish',json={'version':2}).status_code==200
        assert c.post('/api/v1/chat/sessions/'+session['id']+'/stream',json={'question':'报销'}).status_code==409
        assert c.delete('/api/v1/applications/'+item['id']).status_code==409
        assert c.get('/api/v1/workbench').json()['metrics']['applications']==1
        assert c.get('/api/v1/workbench').json()['metrics']['queries']==1
    with TestClient(create_app(tmp_path,require_access=False,transport=httpx.MockTransport(streaming_vendor))) as c:
        saved=c.get('/api/v1/applications/'+item['id']).json()
        assert saved['publishedVersion']==2 and saved['name']=='差旅助手新版'
        assert c.post('/api/v1/applications/'+item['id']+'/unpublish').status_code==200
        assert c.post('/api/v1/chat/sessions',json={'assistantId':item['id']}).status_code==409
        assert c.delete('/api/v1/applications/'+item['id']).status_code==204
        assert c.get('/api/v1/workbench').json()['metrics']['applications']==0

def test_publish_requires_real_configuration_and_every_library_index(tmp_path):
    app=create_app(tmp_path,require_access=False,transport=httpx.MockTransport(streaming_vendor))
    with TestClient(app) as c:
        kb=c.post('/api/v1/knowledge',json={'name':'未索引库'}).json()['id']
        item=draft(c,kb);url='/api/v1/applications/'+item['id']
        assert c.post(url+'/publish',json={'version':1}).status_code==409
        configure(c,'embedding');configure(c,'llm')
        result=c.post(url+'/publish',json={'version':1});assert result.status_code==409 and '索引' in result.text
        kb2,_,_=prepared(c,'已索引库')
        item2=draft(c,kb2,'可发布助手')
        assert c.post('/api/v1/applications/'+item2['id']+'/publish',json={'version':1}).status_code==200
        mixed=c.post('/api/v1/applications',json={'name':'多库校验','kbIds':[kb,kb2],'model':'llm'}).json()
        assert c.post('/api/v1/applications/'+mixed['id']+'/publish',json={'version':1}).status_code==409
        configure(c,'llm','changed-llm')
        saved=c.get('/api/v1/applications/'+item2['id']).json()
        assert saved['published'] and not saved['canChat'] and saved['unavailableReasons']
        assert c.post('/api/v1/chat/sessions',json={'assistantId':item2['id']}).status_code==409

def test_permissions_published_visibility_draft_isolation_and_scope(tmp_path):
    app=create_app(tmp_path,transport=httpx.MockTransport(streaming_vendor))
    with TestClient(app) as admin:
        admin.headers['Authorization']='Bearer '+(tmp_path/'admin-access-token').read_text().strip()
        configure(admin,'embedding');configure(admin,'llm');kb,base,url=prepared(admin)
        admin.patch(base,json={'published':True})
        other=admin.post('/api/v1/knowledge',json={'name':'未授权库'}).json()['id']
        item=draft(admin,kb);app_url='/api/v1/applications/'+item['id']
        reader=admin.post('/api/v1/access/keys',json={'name':'读者','role':'user','kbIds':[kb]}).json()['token']
        manager=admin.post('/api/v1/access/keys',json={'name':'管理员','role':'manager','kbIds':[kb]}).json()['token']
        with TestClient(app) as user:
            user.headers['Authorization']='Bearer '+reader
            assert user.get('/api/v1/applications').json()['items']==[]
            assert user.get(app_url).status_code==404
            assert user.post('/api/v1/applications',json={'name':'越权'}).status_code==403
            admin.post(app_url+'/publish',json={'version':1})
            assert user.get(app_url).json()['prompt']=='仅回答差旅资料'
            edit={'name':'未发布名称','kbIds':[kb],'model':'llm','prompt':'未发布提示词','version':1}
            assert admin.put(app_url,json=edit).status_code==200
            assert user.get(app_url).json()['name']=='差旅助手'
            session=user.post('/api/v1/chat/sessions',json={'assistantId':item['id']});assert session.status_code==201,session.text
            assert user.get('/api/v1/workbench').json()['metrics']['knowledge']==1
            admin.post(app_url+'/unpublish')
            assert user.post('/api/v1/chat/sessions/'+session.json()['id']+'/stream',json={'question':'报销'}).status_code==409
        with TestClient(app) as mgr:
            mgr.headers['Authorization']='Bearer '+manager
            assert mgr.post('/api/v1/applications',json={'name':'越权关联','kbIds':[other]}).status_code==403
            assert mgr.get(app_url).json()['canManage']
            assert mgr.get('/api/v1/model-catalog').status_code==200
        doc_id=admin.get(base+'/documents').json()['items'][0]['id']
        assert admin.delete(base+'/documents/'+doc_id).status_code==204
        assert admin.delete(base).status_code==409 # application reference still protects the library

def test_workbench_starts_empty_no_seed_failure(tmp_path):
    with TestClient(create_app(tmp_path,require_access=False)) as c:
        result=c.get('/api/v1/workbench').json()
        assert result['metrics']=={'knowledge':0,'documents':0,'indexedDocuments':0,'applications':0,'publishedApplications':0,'queries':0}
        assert result['applications']==[] and result['jobs']==[]
