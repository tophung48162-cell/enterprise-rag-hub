import hashlib
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from backend.app import create_app

@pytest.fixture
def service(tmp_path):
    with TestClient(create_app(tmp_path, require_access=False)) as client:
        yield client, tmp_path

def kb(client, name='验收知识库'):
    response = client.post('/api/v1/knowledge', json={'name': name})
    assert response.status_code == 201, response.text
    return '/api/v1/knowledge/' + response.json()['id']

def upload(client, url, name='资料.md', content=b'original content'):
    return client.post(url + '/documents', files=[('files', (name, content))])

def test_complete_lifecycle_and_restart(service):
    client, root = service
    url = kb(client)
    assert client.patch(url, json={'description': '真实资料'}).json()['description'] == '真实资料'
    content = '原文件内容\n你好'.encode()
    response = upload(client, url, content=content)
    assert response.status_code == 201
    doc = response.json()['items'][0]
    assert doc['state'] == 'uploaded' and doc['chunks'] == 0
    assert doc['sha256'] == hashlib.sha256(content).hexdigest()
    assert doc['sizeBytes'] == len(content)
    assert 'storageKey' not in doc
    assert client.delete(url).status_code == 409
    with TestClient(create_app(root, require_access=False)) as restarted:
        assert restarted.get(url).status_code == 200
        assert restarted.get(url + '/documents').json()['total'] == 1
        downloaded = restarted.get(doc['downloadUrl'])
        assert downloaded.content == content
        assert downloaded.headers['content-disposition'].startswith('attachment;')
        assert restarted.delete(url + '/documents/' + doc['id']).status_code == 204
        assert list((root / 'originals').iterdir()) == []
        assert restarted.get(doc['downloadUrl']).status_code == 404
        assert restarted.delete(url).status_code == 204
        assert restarted.get(url).status_code == 404

def test_duplicate_and_batch_rollback(service):
    client, root = service
    url = kb(client)
    assert upload(client, url).status_code == 201
    assert upload(client, url).status_code == 409
    assert upload(client, url, '另一份.md').status_code == 409
    assert upload(client, url, content=b'other').status_code == 409
    response = client.post(url + '/documents', files=[('files', ('new.md', b'new')), ('files', ('bad.exe', b'bad'))])
    assert response.status_code == 415
    assert client.get(url + '/documents').json()['total'] == 1
    assert len(list((root / 'originals').iterdir())) == 1

def test_validation_and_scope(service, monkeypatch):
    client, root = service
    url, other = kb(client), kb(client, '另一个库')
    doc = upload(client, url).json()['items'][0]
    assert client.get(other + '/documents/' + doc['id']).status_code == 404
    assert client.delete(other + '/documents/' + doc['id']).status_code == 404
    assert upload(client, '/api/v1/knowledge/missing').status_code == 404
    for name in ['../escape.md', '..\\escape.md', 'bad.exe']:
        assert upload(client, url, name).status_code in (415, 422)
    assert upload(client, url, 'empty.md', b'').status_code == 422
    monkeypatch.setattr('backend.app.MAX_FILE', 10)
    assert upload(client, url, 'large.md', b'x' * 11).status_code == 413
    assert len(list((root / 'originals').iterdir())) == 1
    assert client.post('/api/v1/knowledge', json={'name': '  '}).status_code == 422
    assert client.patch(url, json={'chunkSize': 100, 'overlap': 120}).status_code == 422
    assert client.patch(url, json={'name': None}).status_code == 422
    assert client.patch(url, json={'name': '另一个库'}).status_code == 409
    assert client.post('/api/v1/knowledge', json={'name': 'x'}, headers={'Origin': 'https://evil.example'}).status_code == 403

def test_filters_pagination_health_and_missing_original(service):
    client, root = service
    url = kb(client)
    assert client.get('/api/v1/health').json()['status'] == 'ok'
    assert client.get('/api/v1/knowledge?q=验收&limit=1').json()['total'] == 1
    assert client.get('/api/v1/knowledge?offset=1').json()['items'] == []
    assert client.get('/api/v1/knowledge?limit=201').status_code == 422
    doc = upload(client, url).json()['items'][0]
    next((root / 'originals').iterdir()).unlink()
    assert client.get(doc['downloadUrl']).status_code == 410

def test_concurrent_duplicate_upload(service):
    client, root = service
    url = kb(client)
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: upload(client, url).status_code, range(2)))
    assert sorted(statuses) == [201, 409]
    assert len(list((root / 'originals').iterdir())) == 1

def test_batch_limit_and_allowed_extensions(service):
    client, root = service
    url = kb(client)
    response = client.post(url + '/documents', files=[('files', (f'{i}.md', str(i).encode())) for i in range(21)])
    assert response.status_code == 422
    assert list((root / 'originals').iterdir()) == []
    for extension in ['pdf', 'docx', 'png', 'xlsx', 'csv']:
        assert upload(client, url, f'文档.{extension}', extension.encode()).status_code == 201
