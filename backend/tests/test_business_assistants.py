import httpx
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.tests.test_retrieval import configure, prepared, vendor
from scripts.restore_business_assistants import restore


def test_business_assistants_restore_real_links_publish_and_preserve_existing(tmp_path):
    with TestClient(create_app(tmp_path,require_access=False,transport=httpx.MockTransport(vendor))) as client:
        for capability in ('embedding','rerank','llm'):configure(client,capability)
        for name in ('特色菜知识库','企业制度与员工服务','产品与技术文档'):prepared(client,name)
        result=restore(client)
        assert len(result)==3
        apps={app['name']:app for app in client.get('/api/v1/applications').json()['items']}
        assert apps['地方饮食知识助手']['canChat']
        assert apps['员工服务助手']['canChat']
        assert not apps['产品支持助手']['published']
        assert all(len(app['kbIds'])==1 for app in apps.values())
        assert all(item['status']=='existing' for item in restore(client))
        again={app['name']:app['id'] for app in client.get('/api/v1/applications').json()['items']}
        assert again=={name:app['id'] for name,app in apps.items()}
