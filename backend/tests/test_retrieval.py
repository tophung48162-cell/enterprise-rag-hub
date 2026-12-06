"""HTTP-contract tests use a local simulated vendor; they are not live model acceptance."""
import json
import httpx
import pytest
from fastapi.testclient import TestClient
from backend.app import create_app

def vendor(request):
    body=json.loads(request.content)
    if request.url.path.endswith('/embeddings'):
        vectors=[[1.0,0.1] if '报销' in text else [0.1,1.0] for text in body['input']]
        return httpx.Response(200,json={'data':[{'index':i,'embedding':v} for i,v in enumerate(vectors)],'usage':{'prompt_tokens':11,'total_tokens':11}})
    if 'rerank' in request.url.path:
        return httpx.Response(200,json={'output':{'results':[{'index':0,'relevance_score':0.95}]},'usage':{'total_tokens':7}})
    return httpx.Response(200,json={'choices':[{'message':{'content':'OCR 文字'}}],'usage':{'prompt_tokens':10,'completion_tokens':3,'total_tokens':13}})

def configure(c,capability,model=None):
    r=c.put('/api/v1/model-configs/'+capability,json={'model':model or capability,'apiKey':'vendor-test-secret','dimension':2 if capability=='embedding' else None})
    assert r.status_code==200,r.text
    assert 'apiKey' not in r.text and 'vendor-test-secret' not in r.text
    return r

def prepared(c,name='检索库',text='报销额度为600元'):
    kb=c.post('/api/v1/knowledge',json={'name':name}).json()['id'];base='/api/v1/knowledge/'+kb
    doc=c.post(base+'/documents',files={'files':('真实文本.md',text.encode())}).json()['items'][0]['id'];url=base+'/documents/'+doc
    assert c.post(url+'/parse',json={}).status_code==202
    assert c.post(url+'/index').status_code==202
    assert c.get(url).json()['state']=='ready',c.get(base+'/jobs').text
    return kb,base,url

def test_real_vector_persistence_retrieval_rerank_and_invalidation(tmp_path):
    app=create_app(tmp_path,require_access=False,transport=httpx.MockTransport(vendor))
    with TestClient(app) as c:
        configure(c,'embedding');configure(c,'rerank')
        kb,base,url=prepared(c)
        _,other,_=prepared(c,'另一库','天气晴朗')
        hits=c.post(base+'/search',json={'query':'报销是多少','rerank':True}).json()['items']
        assert len(hits)==1 and hits[0]['kbId']==kb and hits[0]['rerankScore']==0.95
        assert c.post(other+'/search',json={'query':'报销','threshold':0.8}).json()['items']==[]
        with app.state.db() as conn:
            row=conn.execute('SELECT * FROM provider_configs LIMIT 1').fetchone();assert b'vendor-test-secret' not in row['secret']
            logs=[dict(r) for r in conn.execute('SELECT * FROM usage_logs')];assert any(r['totalTokens']==11 for r in logs)
        chunks=c.get(url+'/chunks').json()['items']
        assert c.patch(base+'/chunks/'+chunks[0]['id'],json={'text':'修改为700元'}).status_code==200
        assert c.post(base+'/search',json={'query':'报销'}).json()['items']==[]
        assert c.post(url+'/index').status_code==202
        configure(c,'embedding','new-model')
        assert c.post(base+'/search',json={'query':'报销'}).json()['items']==[]
    with TestClient(create_app(tmp_path,require_access=False,transport=httpx.MockTransport(vendor))) as c:
        assert c.get(url+'/chunks').json()['items'][0]['text']=='修改为700元'
        assert c.post(url+'/index').status_code==202
        assert c.get(url).json()['state']=='ready'

def test_bad_vectors_fail_without_false_ready(tmp_path):
    app=create_app(tmp_path,require_access=False,transport=httpx.MockTransport(lambda req:httpx.Response(200,json={'data':[{'index':0,'embedding':[0,0]}]})))
    with TestClient(app) as c:
        configure(c,'embedding')
        kb=c.post('/api/v1/knowledge',json={'name':'失败库'}).json()['id'];base='/api/v1/knowledge/'+kb
        doc=c.post(base+'/documents',files={'files':('x.md',b'text')}).json()['items'][0]['id'];url=base+'/documents/'+doc
        c.post(url+'/parse',json={});c.post(url+'/index')
        assert c.get(url).json()['state']=='parsed'
        assert c.get(base+'/jobs').json()['items'][0]['status']=='failed'

def test_provider_url_validation_and_missing_configuration(tmp_path):
    with TestClient(create_app(tmp_path, require_access=False)) as c:
        assert c.put('/api/v1/model-configs/ocr',json={'model':'x','apiKey':'key','baseUrl':'http://127.0.0.1:8000'}).status_code==422
        assert c.put('/api/v1/model-configs/llm',json={'model':'x'}).status_code==422
        assert c.post('/api/v1/model-configs/embedding/test').status_code==409
