import { useCallback, useEffect, useRef, useState } from 'react'
import { Alert, App, Button, Card, Collapse, Empty, Input, Select, Space, Tag, Avatar, Badge, Drawer, Spin } from 'antd'
import { PlusOutlined, MessageOutlined, RobotOutlined, UserOutlined, DatabaseOutlined, SendOutlined, StopOutlined, LinkOutlined, CopyOutlined, InfoCircleOutlined, ArrowRightOutlined } from '@ant-design/icons'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { request, jsonBody } from './api'
import { readSSE } from './sse'
import { HitCards } from './RealWorkspace'
import { getAll } from './serviceTypes'
import type { Assistant, ModelOption } from './serviceTypes'

type Citation = { id: string; text: string; name: string; page: number; location: string; score: number; rerankScore?: number; downloadUrl: string; citation?: number }
type Message = { id: string; role: string; text: string; status: string; citations: Citation[] }
type Session = { id: string; title: string; assistantId: string | null; assistantVersion: number | null }
type Usage = { input_tokens?: number; output_tokens?: number; total_tokens?: number }
const statuses: Record<string, string> = { completed: '已完成', no_context: '未找到依据', failed: '生成失败', stopped: '已停止' }
export default function ChatPage({canManage=false,canConfigure=false}:{canManage?:boolean;canConfigure?:boolean}) {
  const { message } = App.useApp(); const [params, setParams] = useSearchParams()
  const navigate=useNavigate()
  const [modelStatus,setModelStatus]=useState<ModelOption[]|null>(null)
  const requestedApp = params.get('assistant') || ''
  const [apps, setApps] = useState<Assistant[]>([]), [selectedApp, setSelectedApp] = useState(requestedApp), [sessions, setSessions] = useState<Session[]>([]), [session, setSession] = useState('')
  const [history, setHistory] = useState<Message[]>([]), [question, setQuestion] = useState(''), [answer, setAnswer] = useState(''), [pendingQuestion, setPendingQuestion] = useState(''), [hits, setHits] = useState<Citation[]>([])
  const [busy, setBusy] = useState(false), [loading, setLoading] = useState(true), [error, setError] = useState(''), [stage, setStage] = useState(''), [usage, setUsage] = useState<Usage | null>(null)
  const [source,setSource]=useState<Citation|null>(null)
  const bottom=useRef<HTMLDivElement>(null)
  useEffect(()=>{bottom.current?.scrollIntoView?.({block:'end',behavior:'smooth'})},[history.length,answer,stage])
  const controller = useRef<AbortController | null>(null), runId = useRef(''), activeSession = useRef('')
  const loadSessions = useCallback(async () => { const result = await request<{ items: Session[] }>('/api/v1/chat/sessions?limit=200'); setSessions(result.items) }, [])
  useEffect(() => {
    let live = true; setLoading(true)
    void Promise.all([getAll<Assistant>('/api/v1/applications'), loadSessions(), request<{items:ModelOption[]}>('/api/v1/model-catalog').catch(()=>({items:[]}))]).then(([items,,catalog]) => {
      if (!live) return
      setApps(items);setModelStatus(catalog.items||[])
      setSelectedApp(current => requestedApp || current || items.find(a => a.canChat)?.id || items[0]?.id || '')
      if (requestedApp && !items.some(a => a.id === requestedApp)) setError('该应用不存在或当前访问码无权使用')
    }).catch(e => { if (live) setError(e.message) }).finally(() => { if (live) setLoading(false) })
    return () => { live = false; controller.current?.abort() }
  }, [requestedApp, loadSessions])
  const application = apps.find(a => a.id === selectedApp)
  const missingModels=['llm','embedding'].filter(cap=>modelStatus?.some(m=>m.capability===cap&&(!m.configured||!m.enabled)))
  const blockers=application?.canChat?[]:[...missingModels.map(cap=>cap==='llm'?'问答模型（LLM）尚未配置或启用':'向量模型（Embedding）尚未配置或启用'),...(application?application.published?application.unavailableReasons:[`「${application.name}」尚未发布`]:[apps.some(a=>a.canChat)?'请选择一个已发布的问答应用':'暂无可用的已发布问答应用'])]
  const blockedReason=loading?'正在加载应用…':blockers.join('；')
  function newConversation(){const next=application?.canChat?application:apps.find(a=>a.canChat);reset(next?.id||'');if(next)setParams({assistant:next.id});else message.info(blockedReason)}
  function reset(id = selectedApp) { setSession(''); activeSession.current = ''; setHistory([]); setAnswer(''); setPendingQuestion(''); setHits([]); setUsage(null); setStage(''); setError(''); setSelectedApp(id) }
  async function openSession(id: string) {
    try {
      const result = await request<{ messages: Message[]; assistantId: string | null }>(`/api/v1/chat/sessions/${id}`)
      setSession(id); activeSession.current = id; setHistory(result.messages); setSelectedApp(result.assistantId || ''); setAnswer(''); setPendingQuestion(''); setHits([]); setError(!result.assistantId ? '这是升级前的知识库会话，可查看历史。继续提问请从已发布应用新建会话。' : !apps.some(a=>a.id===result.assistantId) ? '此历史会话关联的应用已移除，仍可查看记录。请点击「新建对话」使用当前业务助手。' : '')
    } catch (e) { setError((e as Error).message) }
  }
  async function send(input = question) {
    if (!selectedApp || !application?.canChat || !input.trim() || busy) return
    setBusy(true); setError(''); setAnswer(''); setPendingQuestion(input); setHits([]); setUsage(null); setStage('正在连接'); runId.current = ''
    const abort = new AbortController(); controller.current = abort
    let id = session
    try {
      if (!id) { id = (await request<{ id: string }>('/api/v1/chat/sessions', jsonBody({ assistantId: selectedApp }))).id; setSession(id); activeSession.current = id }
      const response = await fetch(`/api/v1/chat/sessions/${id}/stream`, { ...jsonBody({ question: input }), credentials: 'same-origin', signal: abort.signal })
      if (!response.ok) {
        if (response.status === 401) window.dispatchEvent(new Event('rag-session-expired'))
        const body = await response.json().catch(() => ({})); throw new Error(body.detail || `请求失败（${response.status}）`)
      }
      await readSSE(response, (name, data) => {
        if (name === 'start') runId.current = String(data.runId)
        if (name === 'stage') setStage(data.stage === 'retrieval' ? '正在检索知识库' : '正在生成回答')
        if (name === 'token') setAnswer(value => value + String(data.text))
        if (name === 'citations') setHits(data.items as Citation[])
        if (name === 'error') throw new Error(String(data.message))
        if (name === 'done') { setStage(statuses[String(data.status)] || String(data.status)); setUsage((data.usage as Usage) || null) }
      })
      const saved = await request<{ messages: Message[] }>(`/api/v1/chat/sessions/${id}`)
      setHistory(saved.messages); setAnswer(''); setPendingQuestion(''); setHits([]); setQuestion(''); await loadSessions()
    } catch (e) {
      if ((e as Error).name === 'AbortError') setStage('已停止')
      else { setError((e as Error).message); setStage('请求未完成') }
      if (id) await loadSessions().catch(() => {})
    } finally { setBusy(false); controller.current = null }
  }
  const stop=()=>{if(runId.current)void request(`/api/v1/chat/runs/${runId.current}/stop`,{method:'POST'}).catch(e=>message.error(e.message));controller.current?.abort()}
  const messageView=(m:Message)=><div className={`message ${m.role}`} key={m.id}><Avatar icon={m.role==='user'?<UserOutlined />:<RobotOutlined />}/><div className="message-content"><span className="message-author">{m.role==='user'?'你':application?.name||'助手'}{m.status!=='completed'&&<Tag>{statuses[m.status]||m.status}</Tag>}</span><div className="message-text">{m.text||(m.status==='stopped'?'生成已停止':'未生成回答')}</div>{m.role==='assistant'&&<><div className="citation-buttons">{m.citations.map((c,i)=><Button key={c.id} size="small" icon={<LinkOutlined />} onClick={()=>setSource(c)}>[{c.citation||i+1}] {c.name}</Button>)}</div><div className="message-usage"><Button type="text" size="small" icon={<CopyOutlined />} aria-label="复制回答" onClick={()=>void navigator.clipboard.writeText(m.text).then(()=>message.success('已复制')).catch(()=>message.info('请选中文字复制'))}/></div></>}</div></div>
  return <div className="chat-page restored-chat"><aside className="session-sidebar"><Button type="primary" block icon={<PlusOutlined />} disabled={busy} onClick={newConversation}>新建对话</Button><span className="session-label">历史会话</span>{sessions.length?sessions.map(s=><div key={s.id} className={`session-item ${session===s.id?'selected':''}`}><button disabled={busy} onClick={()=>void openSession(s.id)}><MessageOutlined/><span>{s.title}</span></button></div>):<p className="muted session-tip">开始提问后，会话会保存在这里。</p>}<div className="session-bottom"><InfoCircleOutlined /> 回答可回溯至知识原文</div></aside>
    <section className="chat-main"><div className="chat-toolbar"><div><b>{application?.name||'在线对话'}</b><small><Badge status={application?.canChat?'success':'default'}/> {application?.model||'选择问答应用'} · 知识问答</small></div><Select aria-label="选择问答应用" placeholder={loading?'正在加载应用…':'选择问答应用'} notFoundContent={loading?'正在加载…':'暂无问答应用，请先创建并发布'} value={selectedApp||undefined} disabled={busy} options={apps.map(a=>({value:a.id,disabled:!a.canChat,label:a.name+(a.canChat?'':a.published?'（暂不可用）':'（草稿，待发布）')}))} onChange={id=>{reset(id);setParams({assistant:id})}}/></div>
    <div className="mobile-history"><Select aria-label="历史会话" placeholder="查看历史会话" value={session||undefined} disabled={busy} options={sessions.map(s=>({value:s.id,label:s.title}))} onChange={id=>void openSession(id)}/><Button size="small" disabled={busy} onClick={newConversation}>新建对话</Button></div>
    <div className="chat-scroll">{error&&<Alert type="error" title={error} className="chat-notice"/>}{application?.published&&!application.canChat&&<Alert type="warning" title="应用暂不可用" description={blockedReason} className="chat-notice"/>}
      {loading?<div className="loading-state"><Spin/></div>:!history.length&&!pendingQuestion?<div className="chat-empty"><span className="chat-empty-icon"><RobotOutlined/></span><span className="eyebrow">GROUNDED IN YOUR KNOWLEDGE</span><h1>{application?.canChat?`你好，我是${application.name}`:'问答尚未就绪'}</h1>{application?.canChat?<p>{application.description}</p>:<div className="chat-setup"><p>完成配置后，即可在这里提问。</p><ul>{blockers.map(reason=><li key={reason}>{reason}</li>)}</ul>{canManage?<><p className="chat-setup-order">配置模型 → 建立知识库索引 → 发布问答应用</p><Space wrap>{canConfigure&&<Button type="primary" onClick={()=>navigate('/models')}>去配置模型</Button>}<Button onClick={()=>navigate('/knowledge')}>去建立索引</Button><Button onClick={()=>navigate('/applications')}>去配置并发布应用</Button></Space></>:<p>请联系管理员配置模型并发布你有权限使用的应用。</p>}</div>}<div className="chat-kbs">{application&&<Tag icon={<DatabaseOutlined/>}>{application.kbIds.length} 个知识库已关联</Tag>}</div>{application?.canChat&&<div className="suggestion-grid">{['这份资料主要讲了什么？','资料中有哪些适用条件？','有哪些需要注意的事项？'].map(q=><button key={q} onClick={()=>void send(q)}><MessageOutlined/><span>{q}</span><ArrowRightOutlined/></button>)}</div>}</div>:<div className="messages">{history.map(messageView)}{pendingQuestion&&messageView({id:'pending-user',role:'user',text:pendingQuestion,status:'completed',citations:[]})}{answer&&messageView({id:'streaming-answer',role:'assistant',text:answer,status:'completed',citations:hits})}{busy&&<div className="chat-stage" role="status"><Spin size="small"/><span>{stage}</span></div>}<div ref={bottom}/></div>}
    </div><div className="composer-area"><div className="composer"><Input.TextArea aria-label="问答问题" value={question} disabled={busy||loading||!application?.canChat} onChange={e=>setQuestion(e.target.value)} autoSize={{minRows:2,maxRows:5}} placeholder={application?.canChat?'输入问题，Enter 发送，Shift + Enter 换行':'请先完成上方配置，再开始提问'} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();void send()}}}/><div className="composer-bottom"><span><DatabaseOutlined/> {application?.kbIds.length||0} 个知识库已关联</span>{busy?<Button icon={<StopOutlined/>} onClick={stop}>停止生成</Button>:<Button type="primary" icon={<SendOutlined/>} disabled={!application?.canChat||!question.trim()} onClick={()=>void send()}>发送问题</Button>}</div></div><p role={!application?.canChat?'status':undefined}>{!application?.canChat?blockedReason:usage?`输入 ${usage.input_tokens??'—'} · 输出 ${usage.output_tokens??'—'} · 合计 ${usage.total_tokens??'—'} Tokens`:'回答基于关联知识库生成，请核对来源依据。'}{stage&&!busy?` · ${stage}`:''}</p></div>
    </section><Drawer title="引用来源" open={Boolean(source)} onClose={()=>setSource(null)} size={560}>{source&&<><div className="source-heading"><h3>{source.name}</h3></div><Tag>{source.location}</Tag><article className="source-block"><p>{source.text}</p></article><a href={source.downloadUrl} download>下载原文件</a></>}</Drawer>
  </div>
}
