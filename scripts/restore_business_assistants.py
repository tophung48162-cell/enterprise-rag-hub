#!/usr/bin/env python3
"""Restore the original business assistants against real libraries and model configs."""
from pathlib import Path
import json
import httpx

ROOT=Path(__file__).resolve().parent.parent

def restore(client):
    def get(path):
        response=client.get(path);response.raise_for_status();return response.json()
    libraries={k['name']:k for k in get('/api/v1/knowledge?limit=200')['items']}
    existing={a['name']:a for a in get('/api/v1/applications?limit=200')['items']}
    llm=next((m for m in get('/api/v1/model-catalog')['items'] if m['capability']=='llm' and m['configured'] and m['enabled']),None)
    if not llm:raise RuntimeError('请先启用真实 LLM 模型')
    results=[]
    # Create the original first assistant last so it is the default ready option.
    for entry in reversed(json.loads((ROOT/'docs/fixtures/business-assistants.json').read_text())):
        if entry['name'] in existing:
            results.append({'name':entry['name'],'status':'existing','id':existing[entry['name']]['id']});continue
        selected=[libraries[name] for name in entry['knowledgeNames'] if name in libraries]
        if len(selected)!=len(entry['knowledgeNames']):raise RuntimeError('原业务知识库缺失，请先恢复业务分类')
        body={key:value for key,value in entry.items() if key not in ('published','knowledgeNames')}
        body.update(kbIds=[k['id'] for k in selected],model=llm['model'])
        body['prompt']+=' 如果来源标为原型恢复文本，说明其资料性质，不将其表述为已经核验的正式制度。'
        response=client.post('/api/v1/applications',json=body);response.raise_for_status();app=response.json()
        if entry['published']:
            if not all(k['indexedDocuments']>0 for k in selected):raise RuntimeError('应用已保存草稿，但关联库尚未建立索引')
            response=client.post('/api/v1/applications/'+app['id']+'/publish',json={'version':app['version']});response.raise_for_status();app=response.json()
            assert app['canChat'],'已发布应用仍不可对话'
        results.append({'name':app['name'],'status':'published' if app['published'] else 'draft','id':app['id']})
    return results

def main():
    token=(ROOT/'backend/data/admin-access-token').read_text().strip()
    with httpx.Client(base_url='http://127.0.0.1:4173',headers={'Authorization':'Bearer '+token},timeout=60) as client:
        print(json.dumps(restore(client),ensure_ascii=False,indent=2))

if __name__=='__main__':main()
