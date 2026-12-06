import { useCallback, useEffect, useState } from 'react'
import { Alert, App, Button, Card, Drawer, Empty, Form, Input, InputNumber, Popconfirm, Select, Space, Spin, Switch, Tag } from 'antd'
import { PlusOutlined, RobotOutlined, DatabaseOutlined, ApiOutlined, SettingOutlined, MessageOutlined } from '@ant-design/icons'
import { useNavigate } from 'react-router-dom'
import { request, jsonBody } from './api'
import { getAll } from './serviceTypes'
import type { Assistant, Knowledge, ModelOption, Principal } from './serviceTypes'

export default function ApplicationsPage({ principal }: { principal: Principal }) {
  const { message } = App.useApp(); const navigate = useNavigate()
  const [items, setItems] = useState<Assistant[]>([]), [knowledge, setKnowledge] = useState<Knowledge[]>([]), [models, setModels] = useState<ModelOption[]>([])
  const [loading, setLoading] = useState(true), [error, setError] = useState(''), [busy, setBusy] = useState(false)
  const [open, setOpen] = useState(false), [editing, setEditing] = useState<Assistant | null>(null), [query, setQuery] = useState('')
  const [form] = Form.useForm(); const canManage = principal.role !== 'user'
  const load = useCallback(async () => {
    setLoading(true)
    try {
      const [apps, libraries, catalog] = await Promise.all([getAll<Assistant>('/api/v1/applications'), getAll<Knowledge>('/api/v1/knowledge'), request<{ items: ModelOption[] }>('/api/v1/model-catalog')])
      setItems(apps); setKnowledge(libraries); setModels(catalog.items); setError('')
    } catch (e) { setError((e as Error).message) } finally { setLoading(false) }
  }, [])
  useEffect(() => { void load() }, [load])
  const llm = models.find(m => m.capability === 'llm' && m.configured && m.enabled)
  function edit(item: Assistant | null) {
    setEditing(item); form.resetFields()
    form.setFieldsValue(item || { name: '', description: '', kbIds: [], model: llm?.model || '', prompt: '请清楚、简洁地回答问题。', topK: 5, threshold: 0.25, rerank: false })
    setOpen(true)
  }
  async function mutate(action: () => Promise<unknown>, success: string) {
    setBusy(true)
    try { await action(); message.success(success); await load() } catch (e) { message.error((e as Error).message) } finally { setBusy(false) }
  }
  async function save() {
    try {
      const values = await form.validateFields(); setBusy(true)
      const body = { ...values, description: values.description || '', model: values.model || '', ...(editing ? { version: editing.version } : {}) }
      await request(editing ? `/api/v1/applications/${editing.id}` : '/api/v1/applications', jsonBody(body, editing ? 'PUT' : 'POST'))
      setOpen(false); await load(); message.success('应用草稿已保存')
    } catch (e) { if (e instanceof Error) message.error(e.message) } finally { setBusy(false) }
  }
  const filtered=items.filter(a=>a.name.includes(query))
  return <div className="page">
    <div className="page-heading"><div><h1>问答应用</h1><p>关联知识库、设置回答策略，发布后供已授权人员使用。</p></div><Space><Button onClick={() => void load()}>刷新</Button>{canManage && <Button type="primary" icon={<PlusOutlined />} onClick={() => edit(null)}>新建应用</Button>}</Space></div>
    <Input.Search aria-label="搜索问答应用" placeholder="搜索应用名称" value={query} onChange={e => setQuery(e.target.value)} style={{ maxWidth: 350, marginBottom: 20 }} allowClear />
    {error && <Alert type="error" title={error} />}
    <Spin spinning={loading}><div className="application-grid">
      {filtered.map(a => <article key={a.id} className="assistant-card"><div className="assistant-card-top"><span className="app-avatar large"><RobotOutlined /></span><Tag color={a.published ? 'success' : 'default'}>{a.published ? '已发布' : '草稿'}</Tag></div><h3>{a.name}</h3>
        <p>{a.description || '暂无描述'}</p><div className="assistant-kbs">{a.kbIds.map(id => <Tag key={id} icon={<DatabaseOutlined />}>{knowledge.find(k => k.id === id)?.name || '知识库不可见'}</Tag>)}</div>
        <div className="assistant-model"><ApiOutlined /> {a.model || '尚未选择模型'}<span>{a.rerank ? 'Rerank 已启用' : '未启用重排'}</span></div>
        {a.hasUnpublishedChanges && <Tag color="gold">草稿有修改 · 已发布版本仍生效</Tag>}
        {a.published && !a.canChat && <Alert type="warning" title="暂不可对话" description={a.unavailableReasons.join('；')} style={{ marginBottom: 12 }} />}
        <div className="assistant-actions"><Space wrap>
          <Button icon={<MessageOutlined />} type="primary" disabled={!a.canChat || busy} onClick={() => navigate(`/chat?assistant=${a.id}`)}>开始对话</Button>
          {a.canManage && <><Button icon={<SettingOutlined />} disabled={busy} onClick={() => edit(a)}>配置应用</Button><Button disabled={busy} onClick={() => void mutate(() => request(`/api/v1/applications/${a.id}/publish`, jsonBody({ version: a.version })), '应用已发布')}>{a.published ? '发布当前草稿' : '发布'}</Button>
            {a.published ? <Popconfirm title="撤回发布？现有会话将不能继续生成。" onConfirm={() => mutate(() => request(`/api/v1/applications/${a.id}/unpublish`, { method: 'POST' }), '应用已撤回')}><Button disabled={busy}>撤回</Button></Popconfirm> : <Popconfirm title="删除此草稿应用？" onConfirm={() => mutate(() => request(`/api/v1/applications/${a.id}`, { method: 'DELETE' }), '应用已删除')}><Button danger disabled={busy}>删除</Button></Popconfirm>}</>}
        </Space></div>
      </article>)}
    </div>{!loading && !error && !filtered.length && <Empty description={query ? '没有找到匹配的问答应用' : canManage ? '暂无问答应用，先创建一个草稿' : '暂无可使用的已发布应用'} />}</Spin>
    <Drawer title={editing ? '编辑应用草稿' : '新建问答应用'} open={open} onClose={() => setOpen(false)} size={620} footer={<Space><Button onClick={() => setOpen(false)}>取消</Button><Button type="primary" loading={busy} onClick={() => void save()}>保存草稿</Button></Space>}>
      {editing?.published && <Alert type="info" title="保存只更新草稿，发布后才会影响使用者。重新发布后，旧会话需新建。" style={{ marginBottom: 16 }} />}
      {!llm && <Alert type="warning" title={canManage && principal.role === 'admin' ? '请在模型服务配置 LLM；当前仍可保存草稿。' : '管理员尚未配置可用 LLM；当前仍可保存草稿。'} style={{ marginBottom: 16 }} />}
      <Form form={form} layout="vertical">
        <Form.Item name="name" label="应用名称" rules={[{ required: true, whitespace: true }, { max: 100 }]}><Input /></Form.Item>
        <Form.Item name="description" label="描述" rules={[{ max: 2000 }]}><Input.TextArea rows={2} /></Form.Item>
        <Form.Item name="kbIds" label="关联知识库"><Select mode="multiple" options={knowledge.map(k => ({ value: k.id, label: k.name }))} /></Form.Item>
        <Form.Item name="model" label="回答模型"><Select allowClear placeholder="选择已配置的 LLM" options={llm?.model ? [{ value: llm.model, label: llm.model }] : []} /></Form.Item>
        <Form.Item name="prompt" label="回答提示词" rules={[{ required: true, whitespace: true }, { max: 4000 }]}><Input.TextArea rows={5} /></Form.Item>
        <Space align="start"><Form.Item name="topK" label="召回数量 Top K"><InputNumber min={1} max={20} /></Form.Item><Form.Item name="threshold" label="相似度阈值"><InputNumber min={-1} max={1} step={0.05} /></Form.Item><Form.Item name="rerank" label="启用 Rerank" valuePropName="checked"><Switch /></Form.Item></Space>
      </Form>
    </Drawer>
  </div>
}
