#!/usr/bin/env python3
"""Live acceptance against the running local API; uses only synthetic fixtures.
No mock transports, no key output. Each run creates an isolated acceptance library.
Run with backend/.venv/bin/python scripts/accept_bailian.py.
"""
import hashlib
import io
import json
from pathlib import Path
import time
from datetime import datetime, timezone
import httpx
from PIL import Image, ImageDraw, ImageFont

ROOT=Path(__file__).resolve().parent.parent
REPORT=ROOT/'backend/data/runtime/cloud-acceptance.json'

def main():
    report={'started':datetime.now(timezone.utc).isoformat(),'status':'running','checks':{}}
    REPORT.parent.mkdir(parents=True,exist_ok=True)
    def save():REPORT.write_text(json.dumps(report,ensure_ascii=False,indent=2))
    def checked(name,value=True):report['checks'][name]=value;save();print(name,'passed',flush=True)
    token=(ROOT/'backend/data/admin-access-token').read_text().strip()
    with httpx.Client(base_url='http://127.0.0.1:4173',headers={'Authorization':'Bearer '+token},timeout=120,trust_env=False) as c:
        def call(method,path,**kwargs):
            response=c.request(method,path,**kwargs)
            if response.is_error:
                detail=response.json().get('detail','请求失败')
                raise RuntimeError(f'{method} {path}: {response.status_code} {detail}')
            return response.json() if response.status_code!=204 else None
        def wait_document(base,doc_id,target):
            for _ in range(180):
                doc=call('GET',f'{base}/documents/{doc_id}')
                if doc['state']==target:return doc
                jobs=call('GET',base+'/jobs')['items']
                latest=next((job for job in jobs if job['documentId']==doc_id),None)
                if latest and latest['status']=='failed':raise RuntimeError(latest['error'])
                time.sleep(1)
            raise RuntimeError('等待后台任务超时')
        try:
            models=call('GET','/api/v1/model-configs')['items']
            for item in models:
                assert item['configured'] and item['enabled'],item['capability']+' 未配置'
            report['models']={item['capability']:item['model'] for item in models}
            stamp=datetime.now().strftime('%m%d-%H%M%S')
            kb=call('POST','/api/v1/knowledge',json={'name':'百炼全链路验收 '+stamp,'department':'开发验收','description':'合成资料：验证真实 OCR、向量、重排、流式问答、引用及用量。','embedding':report['models']['embedding'],'published':True})
            report['kbId']=kb['id'];base='/api/v1/knowledge/'+kb['id'];save()
            text='''# 青松项目归档规则（合成验收资料）
青松项目资料归档编号为 QS-2026-1206。项目完成验收后，应在 7 个工作日内提交归档。
必交材料有三项：验收单、变更记录和签字版交付清单。资料管理员为林工，项目负责人复核。
本资料仅供开发测试，不是真实企业制度。
'''.encode()
            image=Image.new('RGB',(1100,340),'white');draw=ImageDraw.Draw(image)
            font_path=Path('/System/Library/Fonts/Supplemental/Arial.ttf')
            font=ImageFont.truetype(str(font_path),40) if font_path.exists() else ImageFont.load_default()
            draw.text((30,35),'QINGSONG ARCHIVE',font=font,fill='black')
            draw.text((30,115),'CODE QS-2026-1206',font=font,fill='black')
            chinese_font=Path('/System/Library/Fonts/STHeiti Medium.ttc')
            if chinese_font.exists():draw.text((30,200),'归档期限：7个工作日',font=ImageFont.truetype(str(chinese_font),40),fill='black')
            buffer=io.BytesIO();image.save(buffer,format='PNG');png=buffer.getvalue()
            docs=call('POST',base+'/documents',files=[('files',('归档规则.md',text,'text/markdown')),('files',('归档编号.png',png,'image/png'))])['items']
            report['documentIds']=[doc['id'] for doc in docs];save()
            for doc,data in zip(docs,(text,png)):
                response=c.get(doc['downloadUrl']);response.raise_for_status();assert hashlib.sha256(response.content).digest()==hashlib.sha256(data).digest()
            checked('original_file_sha256')
            all_chunks=[]
            for doc in docs:
                call('POST',f"{base}/documents/{doc['id']}/parse",json={'ocr':doc['name'].endswith('.png')})
                wait_document(base,doc['id'],'parsed')
                chunks=call('GET',f"{base}/documents/{doc['id']}/chunks")['items'];assert chunks
                all_chunks.extend(chunks)
                if doc['name'].endswith('.png'):
                    ocr_text=' '.join(chunk['text'] for chunk in chunks)
                    assert 'QS-2026-1206' in ocr_text, 'OCR 未识别合成验收编号'
                    assert not chinese_font.exists() or ('归档' in ocr_text and '7' in ocr_text), '中文 OCR 未通过'
                    report['ocrText']=ocr_text;checked('cloud_ocr_content')
                call('POST',f"{base}/documents/{doc['id']}/index")
                wait_document(base,doc['id'],'ready')
            checked('real_embedding_index')
            question='青松项目验收后应在多少个工作日内归档？必交的三项材料是什么？'
            hits=call('POST',base+'/search',json={'query':question,'topK':3,'threshold':0.1,'rerank':True})['items']
            assert hits and any('7 个工作日' in hit['text'] for hit in hits)
            assert all(hit['kbId']==kb['id'] and hit.get('rerankScore') is not None for hit in hits)
            checked('semantic_retrieval_and_rerank')
            application=call('POST','/api/v1/applications',json={'name':'百炼验收助手 '+stamp,'description':'使用合成归档规则验收完整问答流程。','kbIds':[kb['id']],'model':report['models']['llm'],'prompt':'严格根据资料回答，列出时限和三项材料，并标注 [1] 等来源编号。','topK':3,'threshold':0.1,'rerank':True})
            application=call('POST',f"/api/v1/applications/{application['id']}/publish",json={'version':application['version']})
            assert application['canChat'];report['applicationId']=application['id'];checked('application_published')
            session=call('POST','/api/v1/chat/sessions',json={'assistantId':application['id']});report['sessionId']=session['id'];save()
            events=[];name='message';payload=[]
            with c.stream('POST',f"/api/v1/chat/sessions/{session['id']}/stream",json={'question':question}) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if line.startswith('event:'):name=line[6:].strip()
                    elif line.startswith('data:'):payload.append(line[5:].strip())
                    elif not line and payload:events.append((name,json.loads('\n'.join(payload))));payload=[];name='message'
            errors=[data for name,data in events if name=='error'];assert not errors,errors
            tokens=[data['text'] for name,data in events if name=='token'];answer=''.join(tokens)
            assert len(tokens)>1,'未观察到分段输出'
            assert all(term in answer for term in ('7','验收单','变更记录','交付清单')),'回答未覆盖验收事实'
            assert '[1]' in answer,'回答缺少引用编号'
            done=next(data for name,data in events if name=='done');assert done['status']=='completed'
            report.update(answer=answer,tokenEvents=len(tokens),runId=done['runId'],usage=done.get('usage'))
            checked('langchain_stream_and_answer')
            history=call('GET',f"/api/v1/chat/sessions/{session['id']}")['messages']
            assert len(history)==2 and history[-1]['text']==answer
            citations=history[-1]['citations'];assert citations and all(citation.get('location') for citation in citations)
            assert all(citation['id'] in {chunk['id'] for chunk in all_chunks} for citation in citations)
            checked('persisted_history_and_citation_sources')
            logs=call('GET','/api/v1/usage-logs?limit=200')['items'];scoped=[log for log in logs if log['kbId']==kb['id']]
            assert all(any(log['capability']==cap and log['status']=='completed' for log in scoped) for cap in ('ocr','embedding','rerank','llm'))
            llm=next(log for log in scoped if log['capability']=='llm');assert isinstance(llm['totalTokens'],int) and llm['totalTokens']>0,'没有服务商用量'
            run=next(run for run in call('GET','/api/v1/chat-runs?limit=200')['items'] if run['id']==done['runId'])
            assert run['status']=='completed' and run['answer']==answer
            report['usageLogs']=[{key:log.get(key) for key in ('capability','model','status','totalTokens','inputTokens','outputTokens','durationMs','providerRequestId')} for log in scoped]
            checked('provider_usage_and_run_logs')
            report['status']='passed';report['finished']=datetime.now(timezone.utc).isoformat();save()
            print('全链路真实调用验收通过；报告：'+str(REPORT))
        except Exception as error:
            report['status']='failed';report['error']=str(error);save();raise

if __name__=='__main__':main()
