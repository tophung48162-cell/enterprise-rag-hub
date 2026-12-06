"""Encrypted provider configuration, actual HTTP adapters and measured usage."""
import base64
import hashlib
import json
import math
import os
import time
from typing import Literal, Optional
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from pydantic import BaseModel, Field, ConfigDict, model_validator, ValidationError

class ProviderConfig(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    provider: Literal['通义百炼','OpenRouter','AIHubmix'] = '通义百炼'
    baseUrl: str = 'https://dashscope.aliyuncs.com/compatible-mode/v1'
    model: str = Field(min_length=1,max_length=200)
    apiKey: Optional[str] = Field(default=None,max_length=1000)
    dimension: Optional[int] = Field(default=None,ge=1,le=8192)
    enabled: bool = True

    @model_validator(mode='after')
    def validate_url(self):
        url=urlsplit(self.baseUrl)
        host=url.hostname or ''
        valid = ((host in ('dashscope.aliyuncs.com','dashscope-intl.aliyuncs.com') or host.endswith('.maas.aliyuncs.com')) if self.provider=='通义百炼' else host==('openrouter.ai' if self.provider=='OpenRouter' else 'aihubmix.com'))
        if url.scheme!='https' or not valid or url.username or url.password or url.query or url.fragment or url.port not in (None,443):
            raise ValueError('请使用所选服务商的官方 HTTPS 地址')
        self.baseUrl=self.baseUrl.rstrip('/')
        return self

PROVIDERS = {
    'tongyi': ('通义百炼','https://dashscope.aliyuncs.com/compatible-mode/v1'),
    'openrouter': ('OpenRouter','https://openrouter.ai/api/v1'),
    'aihubmix': ('AIHubmix','https://aihubmix.com/v1'),
}

class ProviderCredentials(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    baseUrl: str = Field(max_length=1000)
    apiKey: Optional[str] = Field(default=None,max_length=1000)

def validate_api_key(value):
    if value and (not value.isascii() or any(ord(char)<=32 or ord(char)==127 for char in value)):
        raise HTTPException(422,'API Key 含中文、空格或无效字符，请从百炼等服务商控制台重新复制完整密钥')

class Gateway:
    def __init__(self,db,root,now,transport=None):
        self.db,self.now,self.transport=db,now,transport
        key_path=root/'master.key'
        if not key_path.exists():
            descriptor=os.open(str(key_path),os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(descriptor,'wb') as f:f.write(Fernet.generate_key())
        self.cipher=Fernet(key_path.read_bytes())
        with db() as conn:
            conn.executescript('''
            CREATE TABLE IF NOT EXISTS provider_configs(
              capability TEXT PRIMARY KEY, config TEXT NOT NULL, secret BLOB NOT NULL,
              revision INTEGER NOT NULL DEFAULT 1, updated TEXT NOT NULL);
            INSERT OR IGNORE INTO schema_versions VALUES(8);
            CREATE TABLE IF NOT EXISTS provider_credentials(
              provider TEXT PRIMARY KEY,baseUrl TEXT NOT NULL,secret BLOB NOT NULL,updated TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS usage_logs(
              id TEXT PRIMARY KEY, capability TEXT NOT NULL, model TEXT NOT NULL,
              kbId TEXT, actor TEXT, status TEXT NOT NULL, inputTokens INTEGER,
              outputTokens INTEGER,totalTokens INTEGER,durationMs REAL NOT NULL,
              providerRequestId TEXT,error TEXT,created TEXT NOT NULL);
            INSERT OR IGNORE INTO schema_versions VALUES(3);
            ''')

    def save(self,capability,body):
        validate_api_key(body.apiKey)
        if capability not in ('ocr','embedding','rerank','llm'):
            raise HTTPException(404,'模型能力不存在')
        if capability=='rerank' and body.provider!='通义百炼':
            raise HTTPException(422,'本版 Rerank 仅适配通义百炼，其他渠道请单独实现适配')
        with self.db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            if capability == 'embedding' and conn.execute("SELECT 1 FROM jobs WHERE kind='index' AND status='running'").fetchone():
                raise HTTPException(409, '索引构建进行中，请完成后再修改向量模型')
            row=conn.execute('SELECT * FROM provider_configs WHERE capability=?',(capability,)).fetchone()
            credential=conn.execute('SELECT * FROM provider_credentials WHERE provider=? AND baseUrl=?',(body.provider,body.baseUrl)).fetchone()
            previous=json.loads(row['config']) if row else None
            can_retain=previous and previous['provider']==body.provider and previous['baseUrl']==body.baseUrl
            if body.apiKey:
                secret=self.cipher.encrypt(body.apiKey.encode())
            elif can_retain:
                secret=row['secret']
            elif credential:
                secret=credential['secret']
            else:
                raise HTTPException(422,'请先在服务商配置中保存 API Key，或为此模型填写密钥')
            config=body.model_dump(exclude={'apiKey'})
            changed=previous!=config
            revision=(row['revision']+int(changed)) if row else 1
            conn.execute('INSERT OR REPLACE INTO provider_configs VALUES(?,?,?,?,?)',(capability,json.dumps(config,ensure_ascii=False),secret,revision,self.now()))
            # Changing embedding configuration makes ALL old vectors unusable immediately.
            if capability=='embedding' and changed:
                conn.execute("UPDATE documents SET state='parsed' WHERE id IN (SELECT documentId FROM chunks WHERE vector IS NOT NULL)")
                conn.execute('UPDATE chunks SET vector=NULL,embeddingConfig=NULL')
                conn.execute('UPDATE knowledge SET embedding=?,updated=?', (body.model,self.now()))
        return self.public(capability)

    def providers(self):
        with self.db() as conn:
            credentials={r['provider']:dict(r) for r in conn.execute('SELECT provider,baseUrl,updated FROM provider_credentials')}
            models=[dict(r) for r in conn.execute('SELECT capability,config FROM provider_configs')]
        items=[]
        for provider_id,(name,url) in PROVIDERS.items():
            configured=models_for_provider=[r for r in models if json.loads(r['config'])['provider']==name]
            credential=credentials.get(name)
            items.append({'id':provider_id,'name':name,'url':credential['baseUrl'] if credential else (json.loads(configured[0]['config'])['baseUrl'] if configured else url),
                          'configured':bool(credential or configured),'hasProviderKey':bool(credential),'modelCount':len(models_for_provider)})
        return items

    def save_provider(self,provider_id,body):
        validate_api_key(body.apiKey)
        if provider_id not in PROVIDERS:raise HTTPException(404,'服务商不存在')
        name,_=PROVIDERS[provider_id]
        try:
            validated=ProviderConfig(provider=name,baseUrl=body.baseUrl,model='provider-key')
        except ValidationError:
            raise HTTPException(422,'请使用所选服务商的官方 HTTPS 地址') from None
        with self.db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            previous=conn.execute('SELECT * FROM provider_credentials WHERE provider=?',(name,)).fetchone()
            if body.apiKey:
                secret=self.cipher.encrypt(body.apiKey.encode())
            elif previous and previous['baseUrl']==validated.baseUrl:
                secret=previous['secret']
            else:raise HTTPException(422,'首次配置或更换地址时请填写 API Key')
            conn.execute('INSERT OR REPLACE INTO provider_credentials VALUES(?,?,?,?)',(name,validated.baseUrl,secret,self.now()))
            # Credential rotation does not alter the vector model or its index identity.
            for row in conn.execute('SELECT capability,config FROM provider_configs').fetchall():
                config=json.loads(row['config'])
                if config['provider']==name and config['baseUrl']==validated.baseUrl:
                    conn.execute('UPDATE provider_configs SET secret=?,updated=? WHERE capability=?',(secret,self.now(),row['capability']))
        return next(item for item in self.providers() if item['id']==provider_id)

    def public(self,capability):
        with self.db() as conn:
            row=conn.execute('SELECT * FROM provider_configs WHERE capability=?',(capability,)).fetchone()
        if not row:return {'capability':capability,'configured':False}
        return dict(capability=capability,configured=True,revision=row['revision'],updated=row['updated'],**json.loads(row['config']))

    def config(self,capability):
        with self.db() as conn:
            row=conn.execute('SELECT * FROM provider_configs WHERE capability=?',(capability,)).fetchone()
        if not row:raise HTTPException(409,f'请先配置 {capability} 模型')
        config=json.loads(row['config'])
        if not config['enabled']:raise HTTPException(409,f'{capability} 模型已停用')
        try:config['apiKey']=self.cipher.decrypt(row['secret']).decode()
        except InvalidToken:raise HTTPException(503,'密钥解密失败，请恢复对应 master.key')
        validate_api_key(config['apiKey'])
        config['fingerprint']=hashlib.sha256((row['config']+str(row['revision'])).encode()).hexdigest()
        return config

    def record(self,capability,config,start,status,usage=None,kb_id=None,actor=None,request_id=None,error=None):
        usage=usage or {}
        def count(*keys):
            for key in keys:
                value=usage.get(key)
                if isinstance(value,int) and not isinstance(value,bool) and value>=0:return value
            return None
        with self.db() as conn:
            conn.execute('INSERT INTO usage_logs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(
                uuid4().hex,capability,config['model'],kb_id,actor,status,count('prompt_tokens','input_tokens'),
                count('completion_tokens','output_tokens'),count('total_tokens'),(time.perf_counter()-start)*1000,
                request_id,error,self.now()))

    def post(self,capability,payload,kb_id=None,config=None):
        config=config or self.config(capability)
        path='/embeddings' if capability=='embedding' else '/chat/completions'
        url=config['baseUrl']+path
        if capability=='rerank':
            url=urlsplit(config['baseUrl'])._replace(path='/api/v1/services/rerank/text-rerank/text-rerank').geturl()
        start=time.perf_counter()
        try:
            with httpx.Client(timeout=90,follow_redirects=False,transport=self.transport,trust_env=False) as client:
                response=client.post(url,headers={'Authorization':'Bearer '+config['apiKey']},json={'model':config['model'],**payload})
                response.raise_for_status()
                body=response.json()
                if body.get('code') and body.get('code')!='Success':raise ValueError('provider rejected request')
        except Exception as exc:
            error=f'模型调用失败（{type(exc).__name__}），请检查配置、额度与网络'
            self.record(capability,config,start,'failed',kb_id=kb_id,error=error)
            raise HTTPException(502,error) from None
        self.record(capability,config,start,'completed',body.get('usage'),kb_id=kb_id,request_id=body.get('request_id') or body.get('id'))
        return body

    def ocr(self,image,mime,kb_id=None):
        config=self.config('ocr')
        if len(image)>15*1024*1024:raise HTTPException(413,'OCR 图片超过 15 MB，请缩小后重试')
        encoded=base64.b64encode(image).decode()
        body=self.post('ocr',{'messages':[{'role':'user','content':[
            {'type':'image_url','image_url':{'url':f'data:{mime};base64,{encoded}'}},
            {'type':'text','text':'请逐字提取图片中的全部正文和表格，保留阅读顺序，表格输出 Markdown。不要解释，不要补充图片中不存在的内容。'}]}],'max_tokens':4096},kb_id=kb_id,config=config)
        if body.get('choices') and body['choices'][0].get('finish_reason') == 'length':
            raise HTTPException(502,'OCR 结果达到长度限制，请拆分图片后重试')
        try:text=body['choices'][0]['message']['content']
        except (KeyError,IndexError,TypeError):raise HTTPException(502,'OCR 响应缺少文字')
        if not isinstance(text,str) or not text.strip():raise HTTPException(502,'OCR 未返回文字')
        return text

    def embed(self,texts,kb_id=None,config=None):
        config=config or self.config('embedding')
        payload={'input':texts,'encoding_format':'float'}
        if config.get('dimension'):payload['dimensions']=config['dimension']
        body=self.post('embedding',payload,kb_id,config)
        try:
            data=sorted(body['data'],key=lambda item:item['index'])
            vectors=[item['embedding'] for item in data]
            if [item['index'] for item in data]!=list(range(len(texts))):raise ValueError()
            dimensions={len(v) for v in vectors}
            if len(dimensions)!=1 or not vectors or not vectors[0] or any(not isinstance(x,(int,float)) or not math.isfinite(x) for v in vectors for x in v):raise ValueError()
            if config.get('dimension') and dimensions!={config['dimension']}:raise ValueError()
            if any(sum(x*x for x in v)==0 for v in vectors):raise ValueError()
        except (KeyError,TypeError,ValueError):raise HTTPException(502,'Embedding 返回数量、维度或数值无效')
        return vectors

    def rerank(self,query,items,top_k,kb_id=None):
        config=self.config('rerank')
        body=self.post('rerank',{'input':{'query':query,'documents':[i['text'] for i in items]},'parameters':{'top_n':top_k,'return_documents':False}},kb_id,config)
        try:
            seen=set(); result=[]
            for score in body['output']['results']:
                index=score['index'];value=float(score['relevance_score'])
                if not isinstance(index,int) or not 0<=index<len(items) or index in seen or not math.isfinite(value):raise ValueError()
                seen.add(index);result.append({**items[index],'rerankScore':value})
            return result[:top_k]
        except (KeyError,TypeError,ValueError):raise HTTPException(502,'Rerank 响应无效')


def install_gateway(app,gateway):
    @app.get('/api/v1/providers')
    def providers():return {'items':gateway.providers()}

    @app.put('/api/v1/providers/{provider_id}')
    def save_provider(provider_id: str,body: ProviderCredentials):return gateway.save_provider(provider_id,body)

    @app.get('/api/v1/model-catalog')
    def model_catalog():
        items = [gateway.public(c) for c in ('ocr','embedding','rerank','llm')]
        return {'items':[{key:item.get(key) for key in ('capability','configured','model','enabled','revision')} for item in items]}

    @app.get('/api/v1/model-configs')
    def configs():return {'items':[gateway.public(c) for c in ('ocr','embedding','rerank','llm')]}

    @app.put('/api/v1/model-configs/{capability}')
    def save_config(capability: str,body: ProviderConfig):return gateway.save(capability,body)

    @app.post('/api/v1/model-configs/{capability}/test')
    def test_config(capability: str):
        if capability=='embedding':gateway.embed(['连通性测试'])
        elif capability=='rerank':gateway.rerank('测试',[{'text':'模型连通性测试'}],1)
        elif capability=='llm':
            result=gateway.post('llm',{'messages':[{'role':'user','content':'请回复 OK'}],'max_tokens':16})
            if not result.get('choices') or not result['choices'][0].get('message',{}).get('content'):
                raise HTTPException(502,'模型响应中没有回答文字')
        elif capability=='ocr':
            from PIL import Image,ImageDraw
            import io
            image=Image.new('RGB',(300,100),'white');ImageDraw.Draw(image).text((20,30),'OCR TEST 123',fill='black')
            output=io.BytesIO();image.save(output,format='PNG');gateway.ocr(output.getvalue(),'image/png')
        else:raise HTTPException(404,'模型能力不存在')
        return {'status':'ok','realRequest':True}
