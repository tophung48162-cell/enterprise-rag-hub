import hashlib,json,sqlite3,zipfile
from fastapi.testclient import TestClient
from backend.app import create_app
from scripts.local_service import backup

def test_static_spa_keeps_api_auth_and_missing_assets_404(tmp_path):
    dist=tmp_path/'dist';dist.mkdir();(dist/'index.html').write_text('<html>local frontend</html>');(dist/'assets').mkdir();(dist/'assets/app.js').write_text('console.log("ok")')
    with TestClient(create_app(tmp_path/'data',frontend_dir=dist)) as c:
        assert c.get('/workbench').status_code==200
        assert 'local frontend' in c.get('/knowledge/example').text
        assert c.get('/workbench').headers['cache-control']=='no-store'
        assert c.get('/api/v1/knowledge').status_code==401
        assert c.get('/api/missing').status_code==404
        assert c.get('/assets/missing.js').status_code==404
        assert c.get('/assets/app.js').headers['cache-control'].endswith('immutable')
        assert c.get('/api/v1/health').json()['frontend'] is True

def test_verified_backup_can_reopen_database_and_originals(tmp_path):
    data=tmp_path/'data'
    with TestClient(create_app(data,require_access=False)) as c:
        kb=c.post('/api/v1/knowledge',json={'name':'备份验收'}).json()['id']
        c.post('/api/v1/knowledge/'+kb+'/documents',files={'files':('备份.md',b'original backup content')})
    target=backup(data,tmp_path/'backups')
    restored=tmp_path/'restored';restored.mkdir()
    with zipfile.ZipFile(target) as archive:archive.extractall(restored)
    with sqlite3.connect(str(restored/'hub.sqlite3')) as conn:
        key,digest=conn.execute('SELECT storageKey,sha256 FROM documents').fetchone()
    assert hashlib.sha256((restored/'originals'/key).read_bytes()).hexdigest()==digest
    assert (restored/'master.key').read_bytes()==(data/'master.key').read_bytes()
    with TestClient(create_app(restored,require_access=False)) as c:
        assert c.get('/api/v1/knowledge').json()['items'][0]['name']=='备份验收'
