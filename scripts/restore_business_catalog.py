#!/usr/bin/env python3
"""Restore only the original business library metadata; never invent source files."""
import json
from pathlib import Path
import httpx

ROOT=Path(__file__).resolve().parent.parent

def main():
    token=(ROOT/'backend/data/admin-access-token').read_text().strip()
    catalog=json.loads((ROOT/'docs/fixtures/business-knowledge.json').read_text())
    with httpx.Client(base_url='http://127.0.0.1:4173',headers={'Authorization':'Bearer '+token},timeout=30) as c:
        names=set();offset=0
        while True:
            r=c.get('/api/v1/knowledge',params={'limit':200,'offset':offset});r.raise_for_status();data=r.json();names.update(k['name'] for k in data['items']);offset+=len(data['items'])
            if offset>=data['total'] or not data['items']:break
        r=c.get('/api/v1/model-catalog');r.raise_for_status()
        embedding=next((m['model'] for m in r.json()['items'] if m['capability']=='embedding' and m['configured']),'')
        for item in catalog:
            if item['name'] in names:print('保留已有知识库：'+item['name']);continue
            r=c.post('/api/v1/knowledge',json={**item,'embedding':embedding});r.raise_for_status();names.add(item['name']);print('恢复业务卡片：'+item['name'])
    print('仅恢复名称、描述与分类；现有文件及验收库保留。')

if __name__=='__main__':main()
