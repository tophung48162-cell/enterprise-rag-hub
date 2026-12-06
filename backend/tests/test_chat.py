import json
import httpx
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.tests.test_retrieval import vendor,configure,prepared

def streaming_vendor(request):
    if not request.url.path.endswith('/chat/completions'):return vendor(request)
    data=json.loads(request.content)
    assert data['stream'] is True
    assert '600' in data['messages'][0]['content']
    chunks=[{'id':'chat-real-contract','object':'chat.completion.chunk','created':1,'model':'llm','choices':[{'index':0,'delta':{'role':'assistant','content':'报销标准'},'finish_reason':None}]},
            {'id':'chat-real-contract','object':'chat.completion.chunk','created':1,'model':'llm','choices':[{'index':0,'delta':{'content':'600元 [1]'},'finish_reason':None}]},
            {'id':'chat-real-contract','object':'chat.completion.chunk','created':1,'model':'llm','choices':[],'usage':{'prompt_tokens':30,'completion_tokens':8,'total_tokens':38}}]
    raw=''.join('data: '+json.dumps(item)+'\n\n' for item in chunks)+'data: [DONE]\n\n'
    return httpx.Response(200,headers={'content-type':'text/event-stream'},content=raw.encode())

def test_langchain_stream_history_citations_and_usage(tmp_path):
    app=create_app(tmp_path,require_access=False,transport=httpx.MockTransport(streaming_vendor))
    with TestClient(app) as c:
        configure(c,'embedding');configure(c,'llm')
        kb,base,url=prepared(c)
        session=c.post('/api/v1/chat/sessions',json={'kbIds':[kb]}).json()['id']
        response=c.post('/api/v1/chat/sessions/'+session+'/stream',json={'question':'报销标准是多少'})
        assert response.status_code==200
        assert 'event: token' in response.text and '600元 [1]' in response.text,response.text
        assert '"total_tokens": 38' in response.text
        messages=c.get('/api/v1/chat/sessions/'+session).json()['messages']
        assert len(messages)==2 and messages[1]['citations'][0]['name']=='真实文本.md'
        with app.state.db() as conn:
            run=dict(conn.execute('SELECT * FROM chat_runs').fetchone());assert run['status']=='completed' and run['firstTokenMs'] is not None
            log=dict(conn.execute("SELECT * FROM usage_logs WHERE capability='llm'").fetchone());assert log['totalTokens']==38
        again=c.post('/api/v1/chat/sessions/'+session+'/stream',json={'question':'那报销上限呢'})
        assert 'event: done' in again.text

def test_no_context_and_provider_error(tmp_path):
    app=create_app(tmp_path,require_access=False,transport=httpx.MockTransport(streaming_vendor))
    with TestClient(app) as c:
        configure(c,'embedding');configure(c,'llm')
        kb=c.post('/api/v1/knowledge',json={'name':'空库'}).json()['id']
        session=c.post('/api/v1/chat/sessions',json={'kbIds':[kb]}).json()['id']
        response=c.post('/api/v1/chat/sessions/'+session+'/stream',json={'question':'任何问题'})
        assert 'no_context' in response.text and '没有找到足够依据' in response.text
        assert c.post('/api/v1/chat/sessions/missing/stream',json={'question':'x'}).status_code==404

def test_failed_generation_is_logged_without_fake_usage(tmp_path):
    def failing(request):
        if request.url.path.endswith('/chat/completions'):return httpx.Response(401,json={'error':{'message':'vendor-test-secret should never leak'}})
        return vendor(request)
    app=create_app(tmp_path,require_access=False,transport=httpx.MockTransport(failing))
    with TestClient(app) as c:
        configure(c,'embedding');configure(c,'llm');kb,_,_=prepared(c)
        session=c.post('/api/v1/chat/sessions',json={'kbIds':[kb]}).json()['id']
        result=c.post('/api/v1/chat/sessions/'+session+'/stream',json={'question':'报销'})
        assert 'event: error' in result.text and 'vendor-test-secret' not in result.text
        logs=c.get('/api/v1/chat-runs').json()['items'];assert logs[0]['status']=='failed' and logs[0]['usage'] is None
        usage=c.get('/api/v1/usage-logs').json()['items'];assert usage[0]['capability']=='llm' and usage[0]['totalTokens'] is None

def test_stop_run_is_actor_scoped(tmp_path):
    app=create_app(tmp_path,require_access=False)
    with TestClient(app) as c:
        kb=c.post('/api/v1/knowledge',json={'name':'停止测试'}).json()['id']
        session=c.post('/api/v1/chat/sessions',json={'kbIds':[kb]}).json()['id']
        with app.state.db() as conn:
            conn.execute("INSERT INTO chat_runs(id,sessionId,actor,question,status,citations,created) VALUES(?,?,?,?,?,?,?)",('run1',session,'local-admin','问题','running','[]','2026-12-06'))
        assert c.post('/api/v1/chat/runs/run1/stop').status_code==200
        with app.state.db() as conn:assert conn.execute("SELECT stop FROM chat_runs WHERE id='run1'").fetchone()[0]==1
