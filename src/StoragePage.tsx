import LiveImport from './LiveImport'
import { FileTextOutlined, FilePdfOutlined, FileImageOutlined, FileExcelOutlined, CloudUploadOutlined, ScissorOutlined, CheckCircleOutlined, NodeIndexOutlined, SearchOutlined } from '@ant-design/icons'
import { request, jsonBody } from './api'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Alert, App, Button, Card, Empty, Form, Input, Modal, Popconfirm, Select, Space, Table, Tag, Upload, InputNumber, Switch } from 'antd'

type Knowledge = { id: string; name: string; description: string; department: string; published: boolean; chunkSize: number; overlap: number; strategy: string; embedding: string }
type Original = { state: string; chunks: number; id: string; name: string; sizeBytes: number; sha256: string; created: string; updated: string; kind: string; parser: string; downloadUrl: string }
const base = '/api/v1/knowledge'
export default function StoragePage({ readOnly = false, kbId, embedded = false, initialImport = false, onImportClosed, onChanged, onDeleted }: { readOnly?: boolean; kbId?: string; embedded?: boolean; initialImport?: boolean; onImportClosed?: () => void; onChanged?: () => void; onDeleted?: () => void }) {
  const { message, modal: dialogs } = App.useApp()
  const [knowledge, setKnowledge] = useState<Knowledge[]>([])
  const [selected, setSelected] = useState(kbId || '')
  const [documents, setDocuments] = useState<Original[]>([])
  const [error, setError] = useState('')
  const [importOpen,setImportOpen]=useState(initialImport)
  useEffect(()=>{if(initialImport)setImportOpen(true)},[initialImport])
  const [ocr, setOcr] = useState(false)
  const [chunks, setChunks] = useState<{id:string;text:string;location:string;page:number;indexed:boolean}[]>([])
  const [chunkDoc, setChunkDoc] = useState<Original | null>(null)
  const [chunkDraft, setChunkDraft] = useState<Record<string,string>>({})
  const [jobErrors, setJobErrors] = useState<string[]>([])
  const [jobs,setJobs]=useState<{id:string;status:string;documentId:string;kind:string;created:string;error?:string}[]>([])
  const [query,setQuery]=useState(''),[filter,setFilter]=useState('all')
  const [busy, setBusy] = useState(false)
  const [modal, setModal] = useState(false)
  const [editing, setEditing] = useState(false)
  const [form] = Form.useForm()
  const generation = useRef(0)
  const loadKnowledge = useCallback(async () => {
    try {
      const all: Knowledge[] = []
      let offset = 0
      while (true) {
        const data = await request<{ items: Knowledge[]; total: number }>(`${base}?limit=200&offset=${offset}`)
        all.push(...data.items); offset += data.items.length
        if (offset >= data.total || !data.items.length) break
      }
      setKnowledge(all); setError('')
      setSelected(current => kbId || (all.some(k => k.id === current) ? current : all[0]?.id || ''))
    } catch (e) { setError(`后端连接失败：${(e as Error).message}。请启动本地 API 服务。`) }
  }, [kbId])
  const loadDocuments = useCallback(async () => {
    const revision = ++generation.current
    if (!selected) { setDocuments([]); return }
    try {
      const all: Original[] = []
      let offset = 0
      while (true) {
        const data = await request<{ items: Original[]; total: number }>(`${base}/${selected}/documents?limit=200&offset=${offset}`)
        all.push(...data.items); offset += data.items.length
        if (offset >= data.total || !data.items.length) break
      }
      if (generation.current === revision) setDocuments(all)
    } catch (e) { if (generation.current === revision) message.error((e as Error).message) }
  }, [selected, message])
  useEffect(() => { void loadKnowledge() }, [loadKnowledge])
  useEffect(() => { setDocuments([]); void loadDocuments(); return () => { generation.current++ } }, [loadDocuments])
  useEffect(() => {
    if (!documents.some(d => d.state === 'parsing' || d.state === 'indexing')) return
    const timer = window.setInterval(() => { void loadDocuments() }, 2000)
    return () => clearInterval(timer)
  }, [documents, loadDocuments])
  useEffect(() => { if (!selected || readOnly) return; void request<{items:typeof jobs}>(`${base}/${selected}/jobs`).then(result => {setJobs(result.items);setJobErrors(result.items.filter(j => j.status === 'failed').slice(0,3).map(j => j.error || '处理失败'))}).catch(() => {}) }, [selected, documents, readOnly])
  async function showChunks(doc: Original) {
    const all: typeof chunks = []; let offset = 0
    while (true) {
      const data = await request<{items: typeof chunks;total:number}>(`${base}/${selected}/documents/${doc.id}/chunks?limit=200&offset=${offset}`)
      all.push(...data.items); offset += data.items.length
      if (offset >= data.total || !data.items.length) break
    }
    setChunks(all);setChunkDoc(doc);setChunkDraft({})
  }
  async function run(action: () => Promise<void>) {
    setBusy(true)
    try { await action() } catch (e) { message.error((e as Error).message) } finally { setBusy(false) }
  }
  function parseDocument(doc: Original) {
    const action = () => run(async () => {await request(`${base}/${selected}/documents/${doc.id}/parse`,jsonBody({ocr}));await loadDocuments()})
    if(doc.chunks) dialogs.confirm({title:'重新解析此文件？',content:'这会替换已有分块和人工修订，并使该文件的旧索引失效。完成后需要重新建立索引。',okText:'确认重新解析',cancelText:'取消',onOk:action})
    else void action()
  }
  const current = knowledge.find(k => k.id === selected)
  return <div className={embedded ? 'knowledge-files' : 'page'}>
    <div className="page-heading"><div><h1>{embedded ? '文件与构建任务' : '知识库'}</h1><p>上传资料、解析内容并建立索引。</p></div><Space><Button disabled={busy} onClick={() => { void loadKnowledge(); void loadDocuments() }}>刷新</Button>{!kbId && <Button type="primary" disabled={busy || readOnly} onClick={() => { setEditing(false); form.resetFields(); setModal(true) }}>新建知识库</Button>}</Space></div>
    <Alert showIcon type="info" title="真实知识接入" description="按上传 → 解析 → 检查分块 → 建立索引的顺序处理。图片和扫描件需启用云端 OCR；启用后资料将发送至配置的模型服务商。" style={{ marginBottom: 20 }} />
    {error && <Alert type="error" showIcon title={error} style={{ marginBottom: 20 }} />}
    <div className="workspace-summary"><span><FileTextOutlined/><b>{documents.length}</b> 份文档</span><span><ScissorOutlined/><b>{documents.reduce((n,d)=>n+d.chunks,0)}</b> 个分块</span><span><CheckCircleOutlined/><b>{documents.filter(d=>d.state==='ready').length}</b> 份已索引</span><span className="summary-right">Embedding：{current?.embedding||'尚未配置'}</span></div>
    <Card className="table-card" styles={{body:{padding:0}}}><div className="table-toolbar"><Space wrap>{!kbId && <Select aria-label="选择存储知识库" placeholder="选择知识库" value={selected || undefined} disabled={busy} style={{ minWidth: 260 }} options={knowledge.map(k => ({ value: k.id, label: k.name }))} onChange={setSelected} />}
      <Button disabled={!selected || busy || readOnly} onClick={() => { setEditing(true); form.setFieldsValue(current); setModal(true) }}>编辑知识库</Button>
      <Popconfirm title="删除当前知识库？" description="包含文件的知识库须先清空文件。" onConfirm={() => run(async () => { await request(`${base}/${selected}`, { method: 'DELETE' }); if (onDeleted) { onDeleted(); return }; await loadKnowledge(); message.success('知识库已删除') })}><Button danger disabled={!selected || busy || readOnly}>删除知识库</Button></Popconfirm>
      <Button type="primary" icon={<CloudUploadOutlined/>} disabled={!current||busy||readOnly} onClick={()=>setImportOpen(true)}>导入知识</Button>
    </Space></div>
    <div className="restored-file-filters"><Input prefix={<SearchOutlined/>} placeholder="搜索文件名称" value={query} onChange={e=>setQuery(e.target.value)} allowClear/><Select aria-label="文件状态筛选" value={filter} onChange={setFilter} options={[{value:'all',label:'全部状态'},{value:'uploaded',label:'待解析'},{value:'parsing',label:'解析中'},{value:'indexing',label:'索引中'},{value:'parsed',label:'待索引'},{value:'ready',label:'已索引'},{value:'failed',label:'处理失败'}]}/><label><input type="checkbox" checked={ocr} onChange={e => setOcr(e.target.checked)} disabled={readOnly} /> 启用云端 OCR（发送图片到所配置服务商）</label>
    </div>
    {jobErrors.map((text,i) => <Alert key={i} type="error" title={text} style={{marginTop:8}} />)}
    {current && <p>{current.description || '暂无描述'} · {current.department || '未设置部门'}</p>}
    <Table<Original> rowKey="id" loading={busy} dataSource={documents.filter(d=>d.name.includes(query)&&(filter==='all'||d.state===filter))} locale={{ emptyText: <Empty description={!selected ? '请先新建知识库' : documents.length ? '没有找到匹配的文件' : '尚未上传文件'} /> }} scroll={{ x: 900 }} columns={[
      { title:'文件名称',width:280,render:(_,d)=><button className="file-cell" onClick={()=>void run(()=>showChunks(d))}><span className={`file-icon kind-${d.kind==='PDF'?'pdf':d.kind==='表格'?'sheet':d.kind==='图片'?'image':'text'}`}>{d.kind==='PDF'?<FilePdfOutlined/>:d.kind==='表格'?<FileExcelOutlined/>:d.kind==='图片'?<FileImageOutlined/>:<FileTextOutlined/>}</span><span><b>{d.name}</b><small>{d.kind} · {(d.sizeBytes/1024).toFixed(1)} KB</small></span></button> },
      { title: '状态', render: (_,d) => <Tag color={d.state === 'ready' ? 'success' : d.state === 'failed' ? 'error' : 'gold'}>{{uploaded:'待解析',parsing:'解析中',parsed:'已解析 · 待索引',indexing:'索引中',ready:'可检索',failed:'处理失败'}[d.state] || d.state}</Tag> },
      { title:'解析方式',dataIndex:'parser' },
      { title: '更新时间', render: (_, d) => new Date(d.updated||d.created).toLocaleString('zh-CN') },
      { title: '分块', dataIndex:'chunks' },
      { title: '操作', render: (_, d) => <Space wrap>
      <Button type="link" disabled={readOnly || busy || ['parsing','indexing'].includes(d.state)} onClick={() => parseDocument(d)}>{d.chunks?'重新解析':'解析'}</Button>
      <Button type="link" disabled={readOnly || busy || !['parsed','ready'].includes(d.state)} onClick={() => void run(async () => { await request(`${base}/${selected}/documents/${d.id}/index`,{method:'POST'}); await loadDocuments() })}>建立索引</Button>
      <Button type="link" disabled={!d.chunks || busy} onClick={() => void run(() => showChunks(d))}>分块</Button><a href={d.downloadUrl} download>下载原文件</a><Popconfirm title="删除文件及其数据库记录？" onConfirm={() => run(async () => { await request(`${base}/${selected}/documents/${d.id}`, { method: 'DELETE' }); await loadDocuments(); message.success('文件已删除') })}><Button danger type="link" disabled={busy || readOnly || ['parsing','indexing'].includes(d.state)}>删除</Button></Popconfirm></Space> },
    ]} />
    </Card><div className="section-title"><h3>构建任务</h3><span>文件解析 → 分块 → 向量化 → 索引</span></div><div className="task-list">{jobs.length?jobs.map(job=><div className="task-row" key={job.id}><span className="task-symbol"><NodeIndexOutlined/></span><div><b>{documents.find(d=>d.id===job.documentId)?.name||'文档任务'} · {job.kind==='parse'?'解析与分块':'向量索引'}</b><small>{new Date(job.created).toLocaleString('zh-CN')}</small>{job.error&&<span className="error-text">{job.error}</span>}</div><Tag color={job.status==='completed'?'success':job.status==='failed'?'error':'processing'}>{({completed:'处理完成',failed:'处理失败',running:'处理中'} as Record<string,string>)[job.status]||job.status}</Tag></div>):<div className="muted-empty">暂无构建任务，导入文件后将在此处追踪进度。</div>}</div>
    {current&&<LiveImport knowledge={current as unknown as import('./serviceTypes').Knowledge} open={importOpen} onClose={()=>{setImportOpen(false);onImportClosed?.()}} onChanged={()=>{void loadKnowledge();void loadDocuments();onChanged?.()}}/>}
    <Modal title={`分块 · ${chunkDoc?.name || ''}`} open={Boolean(chunkDoc)} onCancel={() => setChunkDoc(null)} footer={null} width={850}>
      <p>Word 显示段落位置，Excel 显示工作表与行号；PDF 显示实际页码。修改文字后须重新索引。</p>
      {chunks.map(c => <Card key={c.id} size="small" title={`${c.location} · ${c.indexed ? '已索引' : '待索引'}`} style={{marginBottom:12}}>
        <Input.TextArea aria-label={`分块 ${c.id}`} rows={4} value={chunkDraft[c.id] ?? c.text} readOnly={readOnly} onChange={e => setChunkDraft(v => ({...v,[c.id]:e.target.value}))} />
        {!readOnly && <Button disabled={busy || !chunkDraft[c.id]} onClick={() => void run(async () => {await request(`${base}/${selected}/chunks/${c.id}`,jsonBody({text:chunkDraft[c.id]},'PATCH')); await showChunks(chunkDoc!);await loadDocuments()})}>保存修订</Button>}
      </Card>)}
      {!readOnly && <Popconfirm title="按当前分块参数从原始解析结果重新切分？" description="会覆盖手工修订。" onConfirm={() => run(async () => {await request(`${base}/${selected}/documents/${chunkDoc!.id}/rechunk`,{method:'POST'});await showChunks(chunkDoc!);await loadDocuments()})}><Button disabled={busy}>重新分块</Button></Popconfirm>}
    </Modal>
    <Modal title={editing ? '编辑知识库' : '新建知识库'} open={modal} confirmLoading={busy} onCancel={() => setModal(false)} onOk={() => void run(async () => {
      const values = await form.validateFields()
      // Send only editable fields: server rejects unknown metadata fields.
      const body = JSON.stringify({ name: values.name, description: values.description || '', department: values.department || '', published: Boolean(values.published), chunkSize: values.chunkSize, overlap: values.overlap, strategy: values.strategy })
      const saved = await request<Knowledge>(editing ? `${base}/${selected}` : base, { method: editing ? 'PATCH' : 'POST', headers: { 'Content-Type': 'application/json' }, body })
      await loadKnowledge(); setSelected(saved.id); setModal(false); onChanged?.(); message.success('已保存到数据库')
    })}>
      <Form form={form} layout="vertical" initialValues={{published:false,chunkSize:800,overlap:120,strategy:'structure'}}><Form.Item name="name" label="名称" rules={[{ required: true, whitespace: true }, { max: 150 }]}><Input /></Form.Item><Form.Item name="description" label="描述" rules={[{ max: 4000 }]}><Input.TextArea /></Form.Item><Form.Item name="department" label="部门" rules={[{ max: 150 }]}><Input /></Form.Item>
      <Form.Item name="published" label="向已授权使用者开放" valuePropName="checked"><Switch /></Form.Item>
      <Form.Item name="chunkSize" label="分块长度（字符）"><InputNumber min={100} max={4000} /></Form.Item>
      <Form.Item name="overlap" label="重叠长度（须小于分块长度）"><InputNumber min={0} max={3999} /></Form.Item>
      <Form.Item name="strategy" label="分块策略"><Select options={[{value:'structure',label:'按来源段落切分'},{value:'length',label:'按字符长度切分'},{value:'table',label:'表格行优先'}]} /></Form.Item>
      </Form>
    </Modal>
  </div>
}
