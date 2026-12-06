import { useCallback, useEffect, useRef, useState } from 'react'
import { Alert, App, Button, Card, Form, Input, InputNumber, Modal, Popconfirm, Select, Space, Spin, Switch, Table, Tabs, Tag, Drawer } from 'antd'
import { SearchOutlined, NodeIndexOutlined } from '@ant-design/icons'
import { useSearchParams } from 'react-router-dom'
import StoragePage from './StoragePage'
import ModelServicesPanel from './ModelServicesPanel'
import { request, jsonBody } from './api'
import { readSSE } from './sse'

type Principal = {id:string;role:'admin'|'manager'|'user';name?:string}
type Knowledge = {id:string;name:string}
type Hit = {id:string;text:string;name:string;page:number;location:string;score:number;rerankScore?:number;downloadUrl:string;citation?:number}
function useKnowledge() {
  const [items,setItems] = useState<Knowledge[]>([])
  const [selected,setSelected] = useState('')
  useEffect(() => { let live=true; void (async () => {
    const all:Knowledge[]=[]; let offset=0
    while(true) { const data=await request<{items:Knowledge[];total:number}>(`/api/v1/knowledge?limit=200&offset=${offset}`);all.push(...data.items);offset+=data.items.length;if(offset>=data.total||!data.items.length)break }
    if(live){setItems(all);setSelected(all[0]?.id||'')}
  })().catch(() => {});return()=>{live=false} },[])
  return {items,selected,setSelected}
}
function KnowledgeSelect({items,selected,setSelected,disabled=false}:ReturnType<typeof useKnowledge>&{disabled?:boolean}) {
  return <Select aria-label="知识库范围" style={{minWidth:240}} placeholder="选择知识库" value={selected||undefined} disabled={disabled} options={items.map(k=>({value:k.id,label:k.name}))} onChange={setSelected} />
}
export default function RealWorkspace() {
  const [principal,setPrincipal]=useState<Principal|null>(null)
  const [checking,setChecking]=useState(true)
  const [code,setCode]=useState('')
  const [error,setError]=useState('')
  const [params,setParams]=useSearchParams()
  const {message}=App.useApp()
  useEffect(()=>{void request<Principal>('/api/v1/access/me').then(setPrincipal).catch(()=>{}).finally(()=>setChecking(false))},[])
  if(checking)return <Spin />
  if(!principal)return <div className="page"><Card title="连接真实知识工作区" style={{maxWidth:700}}>
    <p>使用服务访问码连接后端。初始化管理员访问码保存在本机项目的 <code>backend/data/admin-access-token</code>，由管理员保管。其他使用者应使用管理员分配的访问码。</p>
    <Input.Password aria-label="服务访问码" placeholder="输入服务访问码" value={code} onChange={e=>setCode(e.target.value)} onPressEnter={()=>void authenticate()} />
    {error&&<Alert type="error" title={error} style={{marginTop:12}} />}
    <Button type="primary" style={{marginTop:16}} onClick={()=>void authenticate()}>连接服务</Button>
  </Card></div>
  async function authenticate(){try{const p=await request<Principal>('/api/v1/access/session',jsonBody({token:code}));setPrincipal(p);setCode('');setError('')}catch(e){setError((e as Error).message)}}
  const admin=principal.role==='admin'
  const panels=[
    {key:'files',label:'资料与解析',children:<StoragePage readOnly={principal.role==='user'} />},
    ...(admin?[{key:'models',label:'模型配置',children:<Models />}]:[]),
    {key:'search',label:'真实检索',children:<Search />},
    {key:'chat',label:'在线问答',children:<Chat />},
    ...(principal.role!=='user'?[{key:'logs',label:'用量与请求日志',children:<Logs admin={admin} />}]:[]),
    ...(admin?[{key:'access',label:'访问权限',children:<Access />}]:[]),
  ]
  return <div className="page"><Space wrap style={{marginBottom:12}}><Tag color="green">真实后端</Tag><span>服务权限：{{admin:'管理员',manager:'知识库管理人员',user:'使用者'}[principal.role]}</span><Button size="small" onClick={()=>void request('/api/v1/access/session',{method:'DELETE'}).then(()=>setPrincipal(null)).catch(e=>message.error(e.message))}>断开访问</Button></Space>
    <Tabs activeKey={panels.some(p=>p.key===params.get('view'))?params.get('view')!:'files'} onChange={view=>setParams({view})} destroyOnHidden items={panels} />
  </div>
}
export function Models(){ return <ModelServicesPanel /> }
export function HitCards({hits}:{hits:Hit[]}){return <>{hits.map((h,i)=><Card key={h.id} size="small" style={{marginTop:12}} title={`${h.citation||i+1}. ${h.name} · ${h.location}`} extra={<a href={h.downloadUrl} download>下载原件</a>}><p style={{whiteSpace:'pre-wrap'}}>{h.text}</p><small>向量相似度 {h.score.toFixed(4)}{h.rerankScore!==undefined?` · 重排 ${h.rerankScore.toFixed(4)}`:''}</small></Card>)}</>}
export function Search({ kbId }: { kbId?: string }){
  const scope=useKnowledge();
  useEffect(() => { if (kbId) scope.setSelected(kbId) }, [kbId, scope.items]);
  const {message}=App.useApp();const [query,setQuery]=useState('');const [topK,setTopK]=useState(5);const [threshold,setThreshold]=useState(0.25);const [rerank,setRerank]=useState(false);const [busy,setBusy]=useState(false);const [hits,setHits]=useState<Hit[]>([]);const [tested,setTested]=useState(false)
  const search=async()=>{setBusy(true);try{const result=await request<{items:Hit[]}>(`/api/v1/knowledge/${scope.selected}/search`,jsonBody({query,topK,threshold,rerank}));setHits(result.items);setTested(true)}catch(e){message.error((e as Error).message)}finally{setBusy(false)}}
  return <div className="retrieval-layout"><Card title={<><SearchOutlined/> 检索参数</>}>
    {!kbId&&<KnowledgeSelect {...scope}/>}<label className="field-label">测试问题</label><Input.TextArea aria-label="检索问题" value={query} onChange={e=>setQuery(e.target.value)} rows={4} placeholder="输入一个真实业务问题"/>
    <Button className="space-top" block type="primary" icon={<SearchOutlined/>} loading={busy} disabled={!scope.selected||!query.trim()} onClick={()=>void search()}>测试检索</Button>
    <div className="retrieval-parameter-fields"><label className="setting-row">召回数量 Top K<InputNumber aria-label="召回数量" min={1} max={20} value={topK} onChange={v=>setTopK(v||5)}/></label><label className="setting-row">最低相似度<InputNumber aria-label="相似度阈值" min={-1} max={1} step={0.05} value={threshold} onChange={v=>setThreshold(v??0.25)}/></label><label className="setting-row">启用 Rerank<Switch checked={rerank} onChange={setRerank}/></label></div><div className="model-footnote"><NodeIndexOutlined/> 使用已配置的 Embedding 与 Rerank</div>
  </Card><div><div className="section-title no-top"><h3>检索结果</h3><span>{tested?`${hits.length} 个命中`:'等待测试'}</span></div>{busy?<div className="loading-state"><Spin/><p>正在召回并整理相关片段…</p></div>:!tested?<div className="retrieval-empty"><span><SearchOutlined/></span><h3>验证知识是否能被准确找到</h3><p>输入问题，检查命中文本、原文位置和检索评分。</p></div>:!hits.length?<Alert type="info" title="没有找到足够依据，请调整问题或相似度阈值"/>:<HitCards hits={hits}/>}</div></div>
}
function Chat(){
  const scope=useKnowledge();const {message}=App.useApp();const [question,setQuestion]=useState('');const [answer,setAnswer]=useState('');const [hits,setHits]=useState<Hit[]>([]);const [session,setSession]=useState('');const [sessions,setSessions]=useState<{id:string;title:string}[]>([]);const [busy,setBusy]=useState(false);const [stage,setStage]=useState('');const [rerank,setRerank]=useState(false);const [history,setHistory]=useState<{id:string;role:string;text:string;status:string}[]>([]);const [usage,setUsage]=useState('');const controller=useRef<AbortController|null>(null);const runId=useRef('')
  const reload=useCallback(()=>request<{items:typeof sessions}>('/api/v1/chat/sessions').then(r=>setSessions(r.items)),[])
  useEffect(()=>{void reload().catch(()=>{});return()=>controller.current?.abort()},[reload])
  const reset=()=>{setSession('');setHistory([]);setAnswer('');setHits([]);setUsage('')}
  async function send(){
    setBusy(true);setAnswer('');setHits([]);setUsage('');runId.current='';const abort=new AbortController();controller.current=abort
    try{
      let id=session
      if(!id){id=(await request<{id:string}>('/api/v1/chat/sessions',jsonBody({kbIds:[scope.selected],rerank}))).id;setSession(id)}
      const response=await fetch(`/api/v1/chat/sessions/${id}/stream`,{...jsonBody({question}),signal:abort.signal,credentials:'same-origin'})
      if(!response.ok){const body=await response.json();throw new Error(body.detail||'请求失败')}
      await readSSE(response,(name,data)=>{
        if(name==='start')runId.current=String(data.runId)
        if(name==='stage')setStage(data.stage==='retrieval'?'检索中':'生成中')
        if(name==='token')setAnswer(v=>v+String(data.text))
        if(name==='citations')setHits(data.items as Hit[])
        if(name==='error')throw new Error(String(data.message))
        if(name==='done'){setStage(String(data.status));setUsage(data.usage?JSON.stringify(data.usage):'服务商未返回 Token 用量')}
      })
      setHistory((await request<{messages:typeof history}>(`/api/v1/chat/sessions/${id}`)).messages);await reload();setQuestion('')
    }catch(e){if((e as Error).name!=='AbortError')message.error((e as Error).message);else setStage('已停止')}finally{setBusy(false);controller.current=null}
  }
  return <Card title="LangChain 知识问答"><Space wrap><KnowledgeSelect {...scope} disabled={busy||Boolean(session)}/><span>重排 <Switch checked={rerank} onChange={setRerank} disabled={busy||Boolean(session)}/></span><Button disabled={busy} onClick={reset}>新建会话</Button><Select aria-label="历史会话" placeholder="历史会话" style={{minWidth:220}} value={session||undefined} disabled={busy} options={sessions.map(s=>({value:s.id,label:s.title}))} onChange={id=>void request<{messages:typeof history}>(`/api/v1/chat/sessions/${id}`).then(r=>{setSession(id);setHistory(r.messages);setAnswer('');setHits([])}).catch(e=>message.error(e.message))}/></Space>
    <div style={{maxHeight:400,overflowY:'auto',margin:'16px 0'}}>{history.map(m=><Card key={m.id} size="small" style={{marginBottom:8}} title={`${m.role==='user'?'我':'助手'}${m.status==='completed'?'':` · ${m.status}`}`}><p style={{whiteSpace:'pre-wrap'}}>{m.text}</p></Card>)}</div>
    <Input.TextArea aria-label="问答问题" rows={3} value={question} onChange={e=>setQuestion(e.target.value)} disabled={busy} placeholder="仅依据真实知识库资料回答"/>
    <Space style={{marginTop:12}}><Button type="primary" loading={busy} disabled={!scope.selected||!question.trim()} onClick={()=>void send()}>发送问题</Button><Button disabled={!busy} onClick={()=>{if(runId.current)void request(`/api/v1/chat/runs/${runId.current}/stop`,{method:'POST'}).catch(()=>{});controller.current?.abort()}}>停止</Button><span>{stage}</span></Space>
    {answer&&<Card size="small" title="本次回答" style={{marginTop:16}}><p style={{whiteSpace:'pre-wrap'}}>{answer}</p><small>{usage}</small></Card>}<HitCards hits={hits}/>
  </Card>
}
export function Logs({admin}:{admin:boolean}){
  const [kind,setKind]=useState('usage-logs'), [items,setItems]=useState<Record<string,unknown>[]>([])
  const [page,setPage]=useState(1), [size,setSize]=useState(10), [total,setTotal]=useState(0), [loading,setLoading]=useState(false), [error,setError]=useState(''), [refresh,setRefresh]=useState(0)
  const [selected,setSelected]=useState<Record<string,unknown>|null>(null)
  useEffect(()=>{
    let live=true;setLoading(true)
    void request<{items:Record<string,unknown>[];total:number}>(`/api/v1/${kind}?limit=${size}&offset=${(page-1)*size}`).then(r=>{if(live){setItems(r.items);setTotal(r.total);setError('')}}).catch(e=>{if(live)setError(e.message)}).finally(()=>{if(live)setLoading(false)})
    return()=>{live=false}
  },[kind,page,size,refresh])
  const keys=kind==='usage-logs'?['created','capability','model','status','inputTokens','outputTokens','totalTokens','durationMs']:kind==='chat-runs'?['created','question','status','firstTokenMs','totalMs']:['created','actor','method','path','status']
  const labels:Record<string,string>={created:'时间',capability:'能力',model:'模型',status:'状态',inputTokens:'输入 Tokens',outputTokens:'输出 Tokens',totalTokens:'总 Tokens',durationMs:'耗时 ms',error:'错误',question:'问题',firstTokenMs:'首字 ms',totalMs:'总耗时 ms',usage:'服务商返回用量',actor:'访问主体',method:'方法',path:'接口',answer:'回答',providerRequestId:'服务商请求 ID',sessionId:'会话 ID',assistantId:'问答应用 ID'}
  function display(value:unknown){return value===null||value===undefined?'—':typeof value==='number'?Math.round(value*100)/100:typeof value==='object'?JSON.stringify(value):String(value)}
  const tokenValues=items.map(i=>i.totalTokens).filter((v):v is number=>typeof v==='number')
  const durations=items.map(i=>kind==='chat-runs'?i.totalMs:i.durationMs).filter((v):v is number=>typeof v==='number')
  const metrics=[{label:'记录总数',value:total},{label:'本页 Tokens',value:tokenValues.length?tokenValues.reduce((a,b)=>a+b,0):'—'},{label:'本页平均耗时',value:durations.length?`${Math.round(durations.reduce((a,b)=>a+b,0)/durations.length)} ms`:'—'},{label:'本页失败记录',value:items.filter(i=>i.status==='failed'||typeof i.status==='number'&&i.status>=400).length}]
  return <><div className="metrics">{metrics.map(m=><div className="metric" key={m.label}><span className="metric-icon"><NodeIndexOutlined/></span><div><small>{m.label}</small><strong>{m.value}</strong></div></div>)}</div><Card className="table-card" styles={{body:{padding:0}}}><Alert type="info" title="Token 仅记录服务商返回值；未返回时显示 —。请求、耗时和状态均来自后端。"/>
    <div className="table-toolbar"><Space><Select aria-label="日志类型" value={kind} onChange={value=>{setKind(value);setPage(1);setItems([])}} options={[{value:'usage-logs',label:'模型调用'},{value:'chat-runs',label:'问答请求'},...(admin?[{value:'audit-logs',label:'操作审计'}]:[])]}/><Button onClick={()=>setRefresh(v=>v+1)}>刷新</Button><span>共 {total} 条</span></Space></div>
    {error&&<Alert type="error" title={error}/>}
    <Table rowKey="id" dataSource={items} loading={loading} scroll={{x:1200}} pagination={{current:page,pageSize:size,total,showSizeChanger:true,pageSizeOptions:[10,20,50],onChange:(next,nextSize)=>{setPage(next);setSize(nextSize)}}} columns={[...keys.map(key=>({title:labels[key],dataIndex:key,render:(value:unknown)=>key==='created'&&typeof value==='string'?new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'}):display(value)})),{title:'详情',render:(_:unknown,row:Record<string,unknown>)=><Button type="link" onClick={()=>setSelected(row)}>查看详情</Button>}]}/>
    <Drawer open={Boolean(selected)} title="请求链路详情" onClose={()=>setSelected(null)} size={600}>{selected&&<>
      {Object.entries(selected).filter(([key])=>!['citations','kbIds'].includes(key)).map(([key,value])=><div key={key} style={{marginBottom:12}}><b>{labels[key]||key}</b><p style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{display(value)}</p></div>)}
      {Array.isArray(selected.citations)&&<HitCards hits={selected.citations as Hit[]}/>}
    </>}</Drawer>
  </Card></>
}
export function Access(){
  const scope=useKnowledge();const {message}=App.useApp();const [items,setItems]=useState<Record<string,unknown>[]>([]);const [token,setToken]=useState('');const [form]=Form.useForm()
  const load=useCallback(()=>request<{items:Record<string,unknown>[]}>(`/api/v1/access/keys`).then(r=>setItems(r.items)),[])
  useEffect(()=>{void load().catch(e=>message.error(e.message))},[load,message])
  return <Card title="服务端访问权限"><p>访问码决定真实 API 权限，使用者只能访问分配给自己且已开放的知识库；管理人员只能管理所分配知识库。访问码仅在创建时显示一次。</p>
    <Form form={form} layout="vertical" initialValues={{role:'user',days:30,kbIds:[]}} style={{maxWidth:600}}>
      <Form.Item name="name" label="名称" rules={[{required:true}]}><Input/></Form.Item><Form.Item name="role" label="角色"><Select options={[{value:'admin',label:'管理员'},{value:'manager',label:'知识库管理人员'},{value:'user',label:'使用者'}]}/></Form.Item>
      <Form.Item name="kbIds" label="允许的知识库"><Select mode="multiple" options={scope.items.map(k=>({value:k.id,label:k.name}))}/></Form.Item><Form.Item name="days" label="有效期（天）"><InputNumber min={1} max={365}/></Form.Item>
      <Button type="primary" onClick={()=>void(async()=>{try{const values=await form.validateFields();const result=await request<{token:string}>('/api/v1/access/keys',jsonBody(values));setToken(result.token);await load()}catch(e){message.error((e as Error).message)}})()}>创建访问码</Button>
    </Form>
    <Table rowKey="id" dataSource={items} scroll={{x:700}} style={{marginTop:20}} columns={[{title:'名称',dataIndex:'name'},{title:'角色',dataIndex:'role'},{title:'过期时间',dataIndex:'expires'},{title:'状态',render:(_,r)=>r.revoked?'已撤销':'有效'},{title:'操作',render:(_,r)=><Popconfirm title="撤销此访问码？" onConfirm={async()=>{try{await request(`/api/v1/access/keys/${r.id}`,{method:'DELETE'});await load()}catch(e){message.error((e as Error).message)}}}><Button danger disabled={Boolean(r.revoked)}>撤销</Button></Popconfirm>}]}/>
    <Modal title="请保存访问码" open={Boolean(token)} onCancel={()=>setToken('')} onOk={()=>setToken('')}><p>关闭后无法再次查看。不要将访问码提交到代码仓库。</p><Input.TextArea readOnly value={token} rows={3}/></Modal>
  </Card>
}
