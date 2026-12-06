#!/usr/bin/env python3
"""Local lifecycle and verified backups. No credentials are printed or sent."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from datetime import datetime,timezone

ROOT=Path(__file__).resolve().parent.parent
DATA=Path(os.getenv('RAG_DATA_DIR',str(ROOT/'backend/data'))).resolve()
RUNTIME=DATA/'runtime'
STATE=RUNTIME/'service.json'

def read_state():
    try:return json.loads(STATE.read_text())
    except (OSError,ValueError):return None

def command_for(pid):
    if not isinstance(pid,int) or pid<=1:return ''
    result=subprocess.run(['/bin/ps','-p',str(pid),'-o','command='],capture_output=True,text=True)
    return result.stdout.strip()

def managed(state):
    if not state:return False
    command=command_for(state.get('pid'))
    return str(ROOT) in command and 'uvicorn' in command and 'backend.app:app' in command and f"--port {state.get('port')}" in command

def health(port):
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/v1/health',timeout=2) as response:
            return json.load(response)
    except Exception:return None

def port_in_use(port):
    with socket.socket() as sock:return sock.connect_ex(('127.0.0.1',port))==0

def start(port):
    RUNTIME.mkdir(parents=True,exist_ok=True,mode=0o700)
    current=read_state()
    if managed(current):
        print(f"服务已运行：http://127.0.0.1:{current['port']}/workbench")
        return
    if port_in_use(port):raise RuntimeError(f'{port} 端口已占用，请先停止当前开发服务；不会自动终止其他进程')
    executable=ROOT/'backend/.venv/bin/python'
    if not executable.is_file():raise RuntimeError('请先安装 backend/.venv 及锁定依赖')
    if not (ROOT/'dist/index.html').is_file():raise RuntimeError('请先运行 npm run build')
    log_path=RUNTIME/'service.log'
    if log_path.exists() and log_path.stat().st_size>5*1024*1024:os.replace(log_path,str(log_path)+'.1')
    env={**os.environ,'RAG_SERVE_FRONTEND':'1','RAG_DATA_DIR':str(DATA),'RAG_ALLOWED_ORIGINS':f'http://127.0.0.1:{port},http://localhost:{port}'}
    command=[str(executable),'-m','uvicorn','backend.app:app','--app-dir',str(ROOT),'--host','127.0.0.1','--port',str(port),'--no-access-log']
    fd=os.open(str(log_path),os.O_WRONLY|os.O_CREAT|os.O_APPEND,0o600)
    with os.fdopen(fd,'ab') as log:
        process=subprocess.Popen(command,cwd=str(ROOT),env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True,close_fds=True)
    STATE.write_text(json.dumps({'pid':process.pid,'port':port,'root':str(ROOT),'started':datetime.now(timezone.utc).isoformat()}))
    os.chmod(STATE,0o600)
    for _ in range(40):
        info=health(port)
        if info and info.get('status')=='ok' and info.get('frontend'):
            print(f'已启动：http://127.0.0.1:{port}/workbench')
            return
        if process.poll() is not None:break
        time.sleep(0.25)
    raise RuntimeError(f'启动未就绪，请查看 {log_path}；可使用 stop 停止本工具启动的进程')

def stop():
    state=read_state()
    if not managed(state):
        print('没有本工具管理的运行进程；不会终止其他服务')
        return
    os.kill(state['pid'],signal.SIGTERM)
    for _ in range(80):
        if not managed(state):
            STATE.unlink(missing_ok=True)
            print('服务已停止，数据库和原文件保留')
            return
        time.sleep(0.1)
    raise RuntimeError('服务尚未退出，请检查正在处理的任务；未强制终止进程')

def backup(data,destination=None):
    data=Path(data).resolve()
    database=data/'hub.sqlite3'
    if not database.is_file():raise RuntimeError('数据库不存在')
    directory=Path(destination or data/'backups').resolve()
    directory.mkdir(parents=True,exist_ok=True,mode=0o700)
    target=directory/('rag-backup-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.zip')
    lock=sqlite3.connect(str(database),timeout=30)
    lock.row_factory=sqlite3.Row
    try:
        lock.execute('BEGIN IMMEDIATE')
        documents=[dict(r) for r in lock.execute('SELECT storageKey,sha256 FROM documents')]
        with tempfile.TemporaryDirectory() as temp:
            snapshot=Path(temp)/'hub.sqlite3'
            source=sqlite3.connect(database.as_uri()+'?mode=ro',uri=True)
            output=sqlite3.connect(str(snapshot))
            try:source.backup(output)
            finally:source.close();output.close()
            fd=os.open(str(target),os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'wb') as handle,zipfile.ZipFile(handle,'w',compression=zipfile.ZIP_DEFLATED) as archive:
                archive.write(snapshot,'hub.sqlite3')
                for filename in ('master.key','admin-access-token'):
                    path=data/filename
                    if path.is_file():archive.write(path,filename)
                for doc in documents:
                    path=data/'originals'/doc['storageKey']
                    if path.parent.resolve()!=(data/'originals').resolve() or not path.is_file():raise RuntimeError('原文件缺失，备份未完成')
                    digest=hashlib.sha256(path.read_bytes()).hexdigest()
                    if digest!=doc['sha256']:raise RuntimeError('原文件校验失败，备份未完成')
                    archive.write(path,'originals/'+doc['storageKey'])
                archive.writestr('manifest.json',json.dumps({'version':1,'created':datetime.now(timezone.utc).isoformat(),'files':documents},ensure_ascii=False))
        with zipfile.ZipFile(target) as archive:
            if archive.testzip() is not None:raise RuntimeError('备份压缩包校验失败')
        return target
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    finally:
        lock.rollback();lock.close()

def doctor():
    state=read_state()
    print('进程：'+('运行中' if managed(state) else '本工具未启动服务'))
    if state:print('健康检查：'+('通过' if health(state['port']) else '未通过'))
    print('前端构建：'+('已存在' if (ROOT/'dist/index.html').is_file() else '待构建'))
    database=DATA/'hub.sqlite3'
    if not database.exists():print('数据库：尚未初始化');return
    with sqlite3.connect(database.as_uri()+'?mode=ro',uri=True) as conn:
        print('数据库：'+str(conn.execute('PRAGMA quick_check').fetchone()[0]))
        configs={row[0]:json.loads(row[1]) for row in conn.execute('SELECT capability,config FROM provider_configs')}
        print('模型配置：'+','.join(cap+(' 已启用' if configs.get(cap,{}).get('enabled') else ' 待配置/停用') for cap in ('llm','embedding','rerank','ocr')))
    print('数据目录：'+str(DATA))

def main():
    parser=argparse.ArgumentParser(description='本机知识中台服务管理')
    parser.add_argument('action',choices=['start','stop','restart','status','doctor','backup'])
    parser.add_argument('--port',type=int,default=4173)
    parser.add_argument('--destination',help='备份输出目录（包含私有资料，请妥善保管）')
    args=parser.parse_args()
    if not 1024<=args.port<=65535:parser.error('端口须为 1024–65535')
    try:
        if args.action=='start':start(args.port)
        elif args.action=='stop':stop()
        elif args.action=='restart':stop();start(args.port)
        elif args.action=='backup':print('备份已生成并校验：'+str(backup(DATA,args.destination)))
        else:doctor()
    except Exception as error:
        print(str(error),file=sys.stderr);return 1
    return 0

if __name__=='__main__':sys.exit(main())
