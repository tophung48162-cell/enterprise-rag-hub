import { useCallback, useEffect, useState } from 'react'
import { Alert, App, Button, Card, Drawer, Form, Input, InputNumber, Select, Space, Switch, Table, Tag } from 'antd'
import { ApiOutlined, CheckCircleOutlined, EditOutlined, PlusOutlined } from '@ant-design/icons'
import { request, jsonBody } from './api'

type Capability = 'llm' | 'embedding' | 'rerank' | 'ocr'
type Model = { capability: Capability; configured: boolean; provider?: string; model?: string; baseUrl?: string; enabled?: boolean; dimension?: number }
const providers = [
  { name: 'OpenRouter', url: 'https://openrouter.ai/api/v1', letter: 'O', color: 'purple', text: '统一接入多种大语言模型与向量模型' },
  { name: 'AIHubmix', url: 'https://aihubmix.com/v1', letter: 'A', color: 'blue', text: '通过兼容接口配置云端模型服务' },
  { name: '通义百炼', url: 'https://dashscope.aliyuncs.com/compatible-mode/v1', letter: '通', color: 'orange', text: '接入通义 LLM、Embedding、Rerank 与 OCR' },
]
const names: Record<Capability, string> = { llm: 'LLM', embedding: 'Embedding', rerank: 'Rerank', ocr: '云端 OCR' }
const defaults: Record<Capability, string> = { llm: 'qwen-plus', embedding: 'text-embedding-v4', rerank: 'qwen3-rerank', ocr: 'qwen-vl-ocr' }
export default function ModelServicesPanel() {
  const { message } = App.useApp(); const [items, setItems] = useState<Model[]>([]), [error, setError] = useState(''), [filter, setFilter] = useState('all'), [open, setOpen] = useState(false), [capability, setCapability] = useState<Capability>('llm'), [providerHint, setProviderHint] = useState<string | null>(null), [busy, setBusy] = useState(false); const [form] = Form.useForm()
  const load = useCallback(async () => { try { setItems((await request<{ items: Model[] }>('/api/v1/model-configs')).items); setError('') } catch (e) { setError((e as Error).message) } }, [])
  useEffect(() => { void load() }, [load])
  useEffect(() => {
    if (!open) return
    const existing = items.find(item => item.capability === capability)
    const provider = providerHint || existing?.provider || '通义百炼'
    form.resetFields()
    form.setFieldsValue(existing?.configured && provider === existing.provider ? { ...existing, apiKey: '' } : { provider, baseUrl: providers.find(p => p.name === provider)?.url, model: provider === '通义百炼' ? defaults[capability] : '', enabled: true, dimension: capability === 'embedding' ? 1024 : undefined })
  }, [open, capability, providerHint, items, form])
  function configure(cap: Capability, provider?: string) { setCapability(cap); setProviderHint(provider || null); setOpen(true) }
  async function test(cap: Capability) { setBusy(true); try { await request(`/api/v1/model-configs/${cap}/test`, { method: 'POST' }); message.success('真实连接测试通过') } catch (e) { message.error((e as Error).message) } finally { setBusy(false) } }
  return <>
    {error && <Alert type="error" title={error} style={{ marginBottom: 16 }} />}
    <div className="provider-grid">{providers.map(provider => {
      const configured = items.filter(item => item.configured && item.provider === provider.name)
      return <Card key={provider.name} className="provider-card"><div className="provider-card-title"><span className={`provider-avatar color-${provider.color}`}>{provider.letter}</span><div><b>{provider.name}</b><p>{provider.text}</p></div><Tag color={configured.length ? 'success' : 'default'}>{configured.length ? '已配置' : '未配置'}</Tag></div><div className="provider-url"><ApiOutlined /> {configured[0]?.baseUrl || provider.url}</div><div className="provider-card-footer"><span>{configured.length ? `${configured.length} 项模型能力` : '等待配置模型与密钥'}</span><Button type="link" disabled={busy} onClick={() => configure(configured[0]?.capability || 'llm', provider.name)}>配置服务商</Button></div></Card>
    })}</div>
    <div className="section-title"><h3>模型管理</h3><span>区分 LLM、Embedding、Rerank 与 OCR 能力</span></div>
    <Card className="table-card" styles={{ body: { padding: 0 } }}><div className="table-toolbar"><Space><Select aria-label="模型类型筛选" style={{ minWidth: 180 }} value={filter} onChange={setFilter} options={[{ value: 'all', label: '全部模型类型' }, ...Object.entries(names).map(([value, label]) => ({ value, label }))]} /><Button onClick={() => void load()}>刷新</Button></Space><Button type="primary" icon={<PlusOutlined />} disabled={busy} onClick={() => configure('llm')}>配置模型</Button></div>
      <Table<Model> rowKey="capability" dataSource={items.filter(item => filter === 'all' || item.capability === filter)} pagination={false} scroll={{ x: 850 }} columns={[
        { title: '模型名称', render: (_, item) => <Space><ApiOutlined /><b>{item.model || '尚未配置'}</b></Space> }, { title: '模型类型', render: (_, item) => <Tag color="blue">{names[item.capability]}</Tag> }, { title: '服务商', render: (_, item) => item.provider || '—' }, { title: '状态', render: (_, item) => <Tag color={item.configured && item.enabled ? 'success' : 'default'}>{item.configured ? item.enabled ? '已启用' : '已停用' : '未配置'}</Tag> },
        { title: '操作', render: (_, item) => <Space><Button type="link" icon={<EditOutlined />} disabled={busy} onClick={() => configure(item.capability)}>配置</Button><Button type="link" icon={<CheckCircleOutlined />} disabled={!item.configured || !item.enabled || busy} onClick={() => void test(item.capability)}>连接测试</Button></Space> },
      ]} />
    </Card>
    <Drawer title="配置模型服务" open={open} onClose={() => setOpen(false)} size={560} extra={<Button type="primary" loading={busy} onClick={() => void (async () => { try { const values = await form.validateFields(); setBusy(true); await request(`/api/v1/model-configs/${capability}`, jsonBody({ ...values, apiKey: values.apiKey || null }, 'PUT')); await load(); setOpen(false); message.success('模型配置已加密保存') } catch (e) { if (e instanceof Error) message.error(e.message) } finally { setBusy(false) } })()}>保存模型</Button>}>
      <Alert type="info" showIcon title="密钥仅在服务端加密保存，已配置密钥不回显。" description="每项能力使用一份配置，更换服务商会更新该能力的配置。连接测试会发送真实请求并可能产生用量。" style={{ marginBottom: 20 }} />
      <Form form={form} layout="vertical"><Form.Item label="模型类型"><Select value={capability} onChange={setCapability} options={Object.entries(names).map(([value, label]) => ({ value, label }))} /></Form.Item><Form.Item name="provider" label="服务商"><Select options={providers.map(p => ({ value: p.name, label: p.name }))} onChange={value => form.setFieldValue('baseUrl', providers.find(p => p.name === value)?.url)} /></Form.Item><Form.Item name="baseUrl" label="官方 API 地址" rules={[{ required: true }]}><Input /></Form.Item><Form.Item name="model" label="模型 ID" rules={[{ required: true, whitespace: true }]}><Input /></Form.Item>{capability === 'embedding' && <Form.Item name="dimension" label="向量维度"><InputNumber min={1} max={8192} /></Form.Item>}<Form.Item name="apiKey" label="API Key（留空保留已保存的密钥）"><Input.Password autoComplete="new-password" /></Form.Item><Form.Item name="enabled" label="启用模型" valuePropName="checked"><Switch /></Form.Item></Form>
      <Alert type="warning" showIcon title="更换 Embedding 配置后需重建索引；应用可能需要重新发布。" />
    </Drawer>
  </>
}
