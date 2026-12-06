import { useCallback, useEffect, useState } from 'react'
import { Alert, App, Button, Card, Empty, Form, Input, InputNumber, Modal, Drawer, Switch, Popconfirm, Select, Space, Spin, Tabs, Tag, Tooltip } from 'antd'
import { ArrowLeftOutlined, ArrowRightOutlined, DatabaseOutlined, FileTextOutlined, PlusOutlined, ScissorOutlined, SearchOutlined, SettingOutlined, EditOutlined, CheckCircleOutlined, HistoryOutlined, NodeIndexOutlined, InfoCircleOutlined } from '@ant-design/icons'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import StoragePage from './StoragePage'
import { Search } from './RealWorkspace'
import { request, jsonBody } from './api'
import { getAll } from './serviceTypes'
import { businessOrder, isAcceptanceKnowledge } from './knowledgePresentation'
import { recoverPrototypeDocuments } from './prototypeRecovery'
import type { RecoveryReport } from './prototypeRecovery'
import { readWorkspace, STORE_KEY } from './workspace'
import type { Knowledge, Principal } from './serviceTypes'

export function KnowledgeListPage() {
  const navigate = useNavigate(); const { message } = App.useApp(); const [items, setItems] = useState<Knowledge[]>([]), [loading, setLoading] = useState(true), [error, setError] = useState('')
  const [scope,setScope] = useState<'business'|'acceptance'>('business'); const [query, setQuery] = useState(''), [department, setDepartment] = useState(''), [open, setOpen] = useState(false), [busy, setBusy] = useState(false); const [form] = Form.useForm()
  const load = useCallback(async () => { setLoading(true); try { setItems(await getAll<Knowledge>('/api/v1/knowledge')); setError('') } catch (e) { setError((e as Error).message) } finally { setLoading(false) } }, [])
  useEffect(() => { void load() }, [load])
  const [recovering,setRecovering]=useState(false),[recoveryProgress,setRecoveryProgress]=useState(''),[recoveryReport,setRecoveryReport]=useState<RecoveryReport|null>(null)
  const restore = async () => { setRecovering(true);setRecoveryReport(null);try{const source=localStorage.getItem(STORE_KEY)?'本浏览器保留的原型资料':'原版源码中保留的示例资料';const report=await recoverPrototypeDocuments(readWorkspace(),source,setRecoveryProgress);setRecoveryReport(report);await load()}catch(e){message.error((e as Error).message)}finally{setRecovering(false);setRecoveryProgress('')} }
  const acceptanceCount = items.filter(isAcceptanceKnowledge).length
  const scoped = items.filter(k => isAcceptanceKnowledge(k) === (scope === 'acceptance')).sort((a,b) => businessOrder(a.name)-businessOrder(b.name))
  const filtered = scoped.filter(k => k.name.includes(query) && (!department || k.department === department))
  return <div className="page"><div className="page-heading"><div><h1>知识库</h1><p>集中管理企业知识，完成文件接入、解析分块与索引构建。</p></div><Space><Button loading={recovering} disabled={recovering} onClick={()=>void restore()}>找回原有资料</Button>{acceptanceCount > 0 && <Button type="link" onClick={()=>{setScope(scope === 'business' ? 'acceptance' : 'business');setDepartment('');setQuery('')}}>{scope === 'business' ? `验收资料（${acceptanceCount}）` : '返回业务知识库'}</Button>}<Button onClick={() => void load()}>刷新</Button><Button type="primary" icon={<PlusOutlined />} onClick={() => { form.resetFields(); setOpen(true) }}>新建知识库</Button></Space></div>
    {recovering&&<Alert className="space-bottom" type="info" title={recoveryProgress||'正在核对原有资料…'}/>}
    {recoveryReport&&<Alert className="space-bottom" type={recoveryReport.failed.length?'warning':'info'} title={`已恢复 ${recoveryReport.restored.length} 份缓存正文，已存在 ${recoveryReport.alreadyPresent.length} 份，缺少原件/正文 ${recoveryReport.missing.length} 份`} description={<><p>恢复文本保留原型正文与修订，作为 Markdown 保存并建立真实索引；原始 PDF、Word、Excel 文件未找到的，不冒充原件。</p>{[...recoveryReport.missing,...recoveryReport.failed].map(item=><p key={item}>{item}</p>)}{recoveryReport.emptyLibraries.length>0&&<p>原型中原本没有文件：{recoveryReport.emptyLibraries.join('、')}</p>}</>}/>}
    {error && <Alert type="error" title={error} />}
    <div className="knowledge-toolbar"><Space wrap><Input prefix={<SearchOutlined />} aria-label="搜索知识库" placeholder="搜索知识库名称" allowClear value={query} onChange={e => setQuery(e.target.value)} /><Select aria-label="所属部门筛选" style={{ minWidth: 150 }} value={department} onChange={setDepartment} options={[{ value: '', label: '全部部门' }, ...Array.from(new Set(scoped.map(k => k.department))).filter(Boolean).map(value => ({ value, label: value }))]} /></Space><span>{scope === 'business' ? '全部知识库' : '验收资料'} <b>{filtered.length}</b></span></div>
    <Spin spinning={loading}><div className="knowledge-grid">{filtered.map(k => <article className="knowledge-card" key={k.id}>
      <div className="knowledge-card-head"><span className={`kb-avatar color-${k.color || 'blue'}`}><DatabaseOutlined /></span><Tag color={k.indexedDocuments ? 'success' : 'default'}>{k.indexedDocuments ? '可检索' : k.documents ? '待构建索引' : '待导入'}</Tag></div>
      <h3><button onClick={() => navigate(`/knowledge/${k.id}`)}>{k.name}</button></h3><p>{k.description || '暂无描述'}</p><div className="kb-labels"><Tag variant="filled">{k.department || '未设置部门'}</Tag><span>{k.published ? '已开放问答' : '未发布'}</span></div>
      <div className="kb-counts"><span><FileTextOutlined /> <b>{k.documents}</b> 份文档</span><span><ScissorOutlined /> <b>{k.chunks}</b> 个分块</span></div><div className="kb-model"><NodeIndexOutlined /><span>{k.embedding || '尚未配置'}</span><Tooltip title="知识库级索引模型"><InfoCircleOutlined /></Tooltip></div>
      <div className="knowledge-card-footer"><span>{new Date(k.updated).toLocaleString('zh-CN')}</span><Button type="link" onClick={() => navigate(`/knowledge/${k.id}`)}>进入知识库 <ArrowRightOutlined /></Button></div>
    </article>)}<button className="create-kb-card" onClick={() => {form.resetFields();setOpen(true)}}><span><PlusOutlined /></span><b>创建新的知识库</b><p>为一个业务领域建立知识空间</p></button></div>{!loading && !error && !filtered.length && <Empty description={query || department ? "没有找到匹配的知识库" : scope === "acceptance" ? "暂无验收资料" : "暂无知识库，请先新建"} />}</Spin>
    <Modal title="新建知识库" open={open} confirmLoading={busy} onCancel={() => setOpen(false)} onOk={() => void (async () => {
      try { const values = await form.validateFields(); setBusy(true); const result = await request<Knowledge>('/api/v1/knowledge', jsonBody({ ...values, description: values.description || '', department: values.department || '' })); setOpen(false); navigate(`/knowledge/${result.id}`) } catch (e) { if (e instanceof Error) message.error(e.message) } finally { setBusy(false) }
    })()} okText="创建知识库"><Form form={form} layout="vertical"><Form.Item name="name" label="知识库名称" rules={[{ required: true, whitespace: true }, { max: 150 }]}><Input /></Form.Item><Form.Item name="description" label="描述" rules={[{ max: 4000 }]}><Input.TextArea /></Form.Item><Form.Item name="department" label="所属部门" rules={[{ max: 150 }]}><Input /></Form.Item></Form></Modal>
  </div>
}
export function KnowledgeDetailPage({ principal, initialImport = false }: { principal: Principal; initialImport?: boolean }) {
  const { id = '' } = useParams(); const [params, setParams] = useSearchParams(); const navigate = useNavigate(); const [settingsOpen, setSettingsOpen] = useState(false); const [settingsForm] = Form.useForm(); const { message } = App.useApp(); const [savingSettings,setSavingSettings] = useState(false); const [knowledge, setKnowledge] = useState<Knowledge | null>(null), [error, setError] = useState('')
  useEffect(() => { let live = true; setKnowledge(null); setError(''); void request<Knowledge>(`/api/v1/knowledge/${id}`).then(k => { if (live) setKnowledge(k) }).catch(e => { if (live) setError(e.message) }); return () => { live = false } }, [id])
  if (error) return <div className="page"><Button onClick={() => navigate('/knowledge')}>返回知识库</Button><Alert type="error" title={error} /></div>
  if (!knowledge) return <div className="page"><Spin /></div>
  const tab = ['files','chunks','search'].includes(params.get('tab') || '') ? params.get('tab')! : 'files'
  return <div className="knowledge-workspace"><aside className="knowledge-subnav">
    <button className="back-link" onClick={()=>navigate('/knowledge')}><ArrowLeftOutlined /> 全部知识库</button>
    <div className="subnav-identity"><span className="kb-avatar small color-blue"><DatabaseOutlined /></span><div><b>{knowledge.name}</b><small>知识库工作区</small></div></div><div className="subnav-divider" />
    {[{key:'files',text:'文件与任务',icon:<FileTextOutlined />,count:knowledge.documents},{key:'chunks',text:'分块预览',icon:<ScissorOutlined />,count:knowledge.chunks},{key:'search',text:'检索测试',icon:<SearchOutlined />,count:undefined}].map(item=><button key={item.key} className={`subnav-item ${tab===item.key?'selected':''}`} onClick={()=>setParams({tab:item.key})}>{item.icon}<span>{item.text}</span>{item.count!==undefined&&<small>{item.count}</small>}</button>)}
    <div className="subnav-foot"><div><span>索引模型</span><b>{knowledge.embedding||'尚未配置'}</b></div><Button type="text" icon={<SettingOutlined />} onClick={()=>{settingsForm.setFieldsValue(knowledge);setSettingsOpen(true)}}>知识库设置</Button></div>
  </aside><section className="knowledge-content">
    {tab!=='files'&&<div className="page-heading"><div><span className="eyebrow">知识库 / {tab==='chunks'?'分块预览':'检索测试'}</span><h1>{tab==='chunks'?'分块预览与编辑':'检索测试'}</h1><p>{tab==='chunks'?'检查文档结构、上下文边界和索引状态；人工修改后需重新生成向量。':'用真实问题验证召回片段，检查重排效果和原文依据。'}</p></div></div>}
    {tab==='files'?<StoragePage key={id} kbId={id} initialImport={initialImport} onImportClosed={()=>{if(initialImport)navigate(`/knowledge/${id}`,{replace:true})}} embedded readOnly={principal.role==='user'} onChanged={()=>void request<Knowledge>(`/api/v1/knowledge/${id}`).then(setKnowledge).catch(e=>setError(e.message))} onDeleted={()=>navigate('/knowledge')}/>:tab==='chunks'?<ChunkWorkspace key={id} knowledge={knowledge} onChange={setKnowledge}/>:<Search kbId={id}/>}
  </section><Drawer title="知识库设置" open={settingsOpen} onClose={()=>setSettingsOpen(false)} size={480} extra={<Button type="primary" loading={savingSettings} onClick={()=>void (async()=>{try{const values=await settingsForm.validateFields();setSavingSettings(true);setKnowledge(await request<Knowledge>(`/api/v1/knowledge/${id}`,jsonBody(values,'PATCH')));setSettingsOpen(false);message.success('知识库设置已保存')}catch(e){if(e instanceof Error)message.error(e.message)}finally{setSavingSettings(false)}})()}>保存</Button>}><Form form={settingsForm} layout="vertical"><Form.Item name="name" label="知识库名称" rules={[{required:true,whitespace:true}]}><Input /></Form.Item><Form.Item name="description" label="描述"><Input.TextArea rows={3}/></Form.Item><Form.Item name="department" label="所属部门"><Input/></Form.Item><Form.Item name="published" label="向已授权使用者开放" valuePropName="checked"><Switch/></Form.Item><Alert type="info" title="分块参数在分块预览中维护；向量模型在模型服务中统一配置。"/></Form></Drawer></div>
}
type SourceDocument = { id: string; name: string; chunks: number; state: string }
type Chunk = { id: string; text: string; page: number | null; location: string; indexed: boolean }
function ChunkWorkspace({ knowledge, onChange }: { knowledge: Knowledge; onChange: (k: Knowledge) => void }) {
  const { message } = App.useApp(); const [docs, setDocs] = useState<SourceDocument[]>([]), [selected, setSelected] = useState(''), [chunks, setChunks] = useState<Chunk[]>([]), [edits, setEdits] = useState<Record<string, string>>({}), [error, setError] = useState(''), [busy, setBusy] = useState(false); const [form] = Form.useForm()
  const [editing,setEditing]=useState<Chunk|null>(null), [draft,setDraft]=useState('')
  const base = `/api/v1/knowledge/${knowledge.id}`
  useEffect(() => { void getAll<SourceDocument>(`${base}/documents`).then(items => { setDocs(items); setSelected(items[0]?.id || '') }).catch(e => setError(e.message)) }, [base])
  const load = useCallback(async () => { if (!selected) { setChunks([]); return } try { setChunks(await getAll<Chunk>(`${base}/documents/${selected}/chunks`)); setEdits({}); setError('') } catch (e) { setError((e as Error).message) } }, [base, selected])
  useEffect(() => { void load() }, [load])
  async function run(action: () => Promise<void>) { setBusy(true); try { await action() } catch (e) { message.error((e as Error).message) } finally { setBusy(false) } }
  async function indexDocument() {
    const target=selected
    await request(`${base}/documents/${target}/index`, {method:'POST'})
    for(let attempt=0;attempt<90;attempt++){
      const doc=await request<{state:string}>(`${base}/documents/${target}`)
      if(doc.state==='ready'){await load();onChange(await request<Knowledge>(base));message.success('索引已重建');return}
      const jobs=await request<{items:{documentId:string;kind:string;status:string;error?:string}[]}>(`${base}/jobs`)
      const latest=jobs.items.find(job=>job.documentId===target&&job.kind==='index')
      if(latest?.status==='failed')throw new Error(latest.error||'索引失败，请检查模型配置')
      await new Promise(resolve=>setTimeout(resolve,1000))
    }
    throw new Error('索引任务仍在后台执行，可在文件与任务查看进度')
  }
  return <><Alert type="info" title="来源位置随分块保存；编辑后须重建索引。重新切分会覆盖手工修订。" style={{ marginBottom: 16 }} />{error && <Alert type="error" title={error} />}
    <div className="chunk-workbench real-chunk-workbench"><div className="document-picker"><div className="panel-title">文档列表</div>{docs.map(d => <button key={d.id} className={selected === d.id ? 'selected' : ''} disabled={busy} onClick={() => setSelected(d.id)}><FileTextOutlined /><span><b>{d.name}</b><small>{d.chunks} 个分块</small></span></button>)}{!docs.length && <Empty description="请先上传文件" image={Empty.PRESENTED_IMAGE_SIMPLE} />}</div>
      <div className="chunk-list"><div className="panel-title"><b>{docs.find(d=>d.id===selected)?.name||'请选择文档'}</b><span>{chunks.length} 个分块</span></div><div className="chunk-scroll">{chunks.map((c,i)=><article className="chunk-item" key={c.id}><div className="chunk-item-top"><Space size={8}><Tag color={c.indexed?'cyan':'warning'}>{c.indexed?<CheckCircleOutlined />:<HistoryOutlined />} 分块 {i+1}</Tag><code>{c.id.slice(-8)}</code></Space><Button type="text" size="small" icon={<EditOutlined />} disabled={busy} onClick={()=>{setEditing(c);setDraft(c.text)}}>编辑</Button></div><h4>{c.location}</h4><p>{c.text}</p><div className="chunk-meta">{c.location} · {c.text.length} 字符<span>{c.indexed?'已索引':'待重新索引'}</span></div></article>)}{!chunks.length&&<Empty description="暂无分块，请先在文件与任务中解析文档"/>}</div></div>
      <Card className="chunk-parameters restored-parameters" size="small" title={<><SettingOutlined /> 分块参数</>}><Form form={form} layout="vertical" initialValues={knowledge}><Form.Item name="chunkSize" label="目标长度"><InputNumber min={100} max={4000} /></Form.Item><Form.Item name="overlap" label="重叠长度"><InputNumber min={0} max={3999} /></Form.Item><Form.Item name="strategy" label="策略"><Select options={[{ value: 'structure', label: '段落优先' }, { value: 'length', label: '按字符长度' }, { value: 'table', label: '表格行优先' }]} /></Form.Item><Button disabled={busy} onClick={() => void run(async () => { const values = await form.validateFields(); const k = await request<Knowledge>(base, jsonBody(values, 'PATCH')); onChange(k); message.success('参数已保存，请重新切分并索引') })}>保存参数</Button></Form>
        <Space direction="vertical" style={{ marginTop: 16 }}><Popconfirm title="从原始解析结果重新切分？手工修订会被覆盖。" onConfirm={() => run(async () => { await request(`${base}/documents/${selected}/rechunk`, { method: 'POST' }); await load() })}><Button disabled={!selected || busy}>重新切分当前文档</Button></Popconfirm><Button type="primary" disabled={!chunks.length || busy} onClick={() => void run(indexDocument)}>重建当前文档索引</Button></Space>
      </Card></div><Modal title="编辑分块" open={Boolean(editing)} onCancel={()=>setEditing(null)} okText="保存修改" confirmLoading={busy} onOk={()=>void run(async()=>{await request(`${base}/chunks/${editing!.id}`,jsonBody({text:draft},'PATCH'));setEditing(null);await load();message.success('修订已保存，请重新索引')})}><Alert type="warning" title="修改后，该分块会标记为待重新索引。" style={{marginBottom:16}}/><Input.TextArea aria-label="分块正文" rows={9} value={draft} onChange={e=>setDraft(e.target.value)} showCount/></Modal></>
}
