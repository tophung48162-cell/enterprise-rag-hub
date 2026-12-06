import httpx
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.tests.test_retrieval import vendor

def test_provider_key_is_encrypted_and_reused_without_browser_storage(tmp_path):
    app=create_app(tmp_path,require_access=False,transport=httpx.MockTransport(vendor))
    with TestClient(app) as c:
        r=c.put('/api/v1/providers/tongyi',json={'baseUrl':'https://dashscope.aliyuncs.com/compatible-mode/v1','apiKey':'local-test-provider-key'})
        assert r.status_code==200 and r.json()['configured']
        assert 'local-test-provider-key' not in r.text
        for capability,model in [('llm','qwen-plus'),('embedding','text-embedding-v4'),('rerank','qwen3-rerank'),('ocr','qwen-vl-ocr')]:
            result=c.put('/api/v1/model-configs/'+capability,json={'model':model,'dimension':2 if capability=='embedding' else None})
            assert result.status_code==200,result.text
        assert c.post('/api/v1/model-configs/embedding/test').status_code==200
        with app.state.db() as conn:
            secret=conn.execute('SELECT secret FROM provider_credentials').fetchone()[0]
            assert b'local-test-provider-key' not in secret
        assert c.put('/api/v1/providers/tongyi',json={'baseUrl':'http://127.0.0.1:8000','apiKey':'x'}).status_code==422
        c.put('/api/v1/providers/tongyi',json={'baseUrl':'https://dashscope.aliyuncs.com/compatible-mode/v1','apiKey':'rotated-test-key'})
        assert app.state.gateway.config('llm')['apiKey']=='rotated-test-key'
        assert 'rotated-test-key' not in c.get('/api/v1/providers').text


def test_invalid_key_is_rejected_without_revealing_it(tmp_path):
    with TestClient(create_app(tmp_path,require_access=False)) as c:
        invalid='sk-测试-invalid'
        for path,body in [('/api/v1/providers/tongyi',{'baseUrl':'https://dashscope.aliyuncs.com/compatible-mode/v1','apiKey':invalid}),('/api/v1/model-configs/llm',{'model':'qwen-plus','apiKey':invalid})]:
            response=c.put(path,json=body)
            assert response.status_code==422
            assert invalid not in response.text
            assert '重新复制' in response.json()['detail']


def test_saving_unchanged_model_does_not_invalidate_ready_index_or_published_app(tmp_path):
    from backend.tests.test_retrieval import configure, prepared
    with TestClient(create_app(tmp_path,require_access=False,transport=httpx.MockTransport(vendor))) as c:
        configure(c,'embedding');configure(c,'llm')
        kb,base,url=prepared(c)
        app=c.post('/api/v1/applications',json={'name':'保持可用','kbIds':[kb],'model':'llm'}).json()
        assert c.post('/api/v1/applications/'+app['id']+'/publish',json={'version':app['version']}).json()['canChat']
        for cap in ('embedding','llm'):
            before=next(item for item in c.get('/api/v1/model-configs').json()['items'] if item['capability']==cap)
            body={key:before[key] for key in ('provider','baseUrl','model','dimension','enabled')}
            saved=c.put('/api/v1/model-configs/'+cap,json=body)
            assert saved.status_code==200 and saved.json()['revision']==before['revision']
        assert c.get(url).json()['state']=='ready'
        assert c.get(url+'/chunks').json()['items'][0]['indexed']
        assert c.get('/api/v1/applications/'+app['id']).json()['canChat']
