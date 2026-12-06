import { useCallback, useEffect, useState } from 'react'
import { Alert, Button, Card, Empty, Space, Spin, Tag } from 'antd'
import { ArrowRightOutlined, CloudUploadOutlined, DatabaseOutlined, FileTextOutlined, MessageOutlined, RobotOutlined, ScissorOutlined, PlusOutlined } from '@ant-design/icons'
import { useNavigate } from 'react-router-dom'
import { request } from './api'
import type { Assistant, Principal } from './serviceTypes'

type Dashboard = { metrics: { knowledge: number; documents: number; indexedDocuments: number; applications: number; publishedApplications: number; queries: number }; applications: Assistant[]; jobs: { id: string; kbId: string; knowledgeName: string; documentName: string; status: string; kind: string; created: string; error?: string }[]; modelStatus: { capability: string; configured: boolean; enabled: boolean }[] }
export default function WorkbenchPage({ principal }: { principal: Principal }) {
  const navigate = useNavigate(); const [data, setData] = useState<Dashboard | null>(null), [error, setError] = useState(''), [loading, setLoading] = useState(true)
  const load = useCallback(async () => { setLoading(true); try { setData(await request<Dashboard>('/api/v1/workbench')); setError('') } catch (e) { setError((e as Error).message) } finally { setLoading(false) } }, [])
  useEffect(() => { void load() }, [load])
  return <div className="page workbench-page"><div className="page-heading"><div><h1>工作台</h1><p>从知识接入到可信问答，让企业经验持续产生价值。</p></div><Button onClick={() => void load()}>刷新</Button></div>
    {error && <Alert type="error" title={error} description="数据暂未加载，请检查后端连接后重试。" />}
    <Spin spinning={loading}>{data && <>
    <div className="welcome-panel"><div><span className="eyebrow">YOUR KNOWLEDGE, CONNECTED</span><h2>把分散的资料，变成随时可用的知识。</h2><p>导入企业文档，构建知识库，再为团队配置专属的问答助手。</p><Space><Button type="primary" icon={principal.role === 'user' ? <MessageOutlined /> : <PlusOutlined />} onClick={() => navigate(principal.role === 'user' ? '/chat' : '/knowledge')}>{principal.role === 'user' ? '开始在线对话' : '管理知识库'}</Button><Button onClick={() => navigate('/applications')}>查看问答应用 <ArrowRightOutlined /></Button></Space></div><div className="knowledge-art" aria-hidden="true"><span className="art-node art-document"><FileTextOutlined /></span><span className="art-line" /><span className="art-node art-core"><DatabaseOutlined /></span><span className="art-line" /><span className="art-node art-chat"><MessageOutlined /></span></div></div>
      <div className="metrics">{[
        { label: '知识库', value: data.metrics.knowledge, note: '当前权限内的知识库', icon: <DatabaseOutlined /> },
        { label: '知识文档', value: data.metrics.documents, note: `${data.metrics.indexedDocuments} 份已建立索引`, icon: <FileTextOutlined /> },
        { label: '问答应用', value: data.metrics.applications, note: `${data.metrics.publishedApplications} 个已发布`, icon: <RobotOutlined /> },
        { label: '问答调用', value: data.metrics.queries, note: '包含完成、失败与停止请求', icon: <MessageOutlined /> },
      ].map(m => <div className="metric" key={m.label}><span className="metric-icon">{m.icon}</span><div><small>{m.label}</small><strong>{m.value}</strong><span>{m.note}</span></div></div>)}</div>
      <div className="section-title"><h3>知识到答案，四步完成</h3></div><div className="flow-grid">{[
        { title: '接入知识', text: '上传 Word、PDF、图片与表格', icon: <CloudUploadOutlined />, path: '/knowledge' },
        { title: '加工与构建', text: '检查分块，建立可检索索引', icon: <ScissorOutlined />, path: '/knowledge' },
        { title: '配置问答应用', text: '关联知识库、模型和回答策略', icon: <RobotOutlined />, path: '/applications' },
        { title: '对话与追踪', text: '依据真实资料回答，查看引用', icon: <MessageOutlined />, path: '/chat' },
      ].map((item, i) => <button key={item.title} className="flow-step" onClick={() => navigate(principal.role === 'user' && i < 2 ? '/applications' : item.path)}><span className="flow-number">0{i + 1}</span><span className="flow-icon">{item.icon}</span><h4>{item.title}</h4><p>{item.text}</p><ArrowRightOutlined /></button>)}</div>
      <div className="workbench-columns"><Card title="常用问答应用" extra={<Button type="link" onClick={() => navigate('/applications')}>全部应用 <ArrowRightOutlined /></Button>}>
        {data.applications.length ? <div className="compact-apps">{data.applications.map(a => <button key={a.id} onClick={() => navigate(a.canChat ? `/chat?assistant=${a.id}` : '/applications')}><span className="app-avatar"><RobotOutlined /></span><span><b>{a.name}</b><small>{a.description || a.unavailableReasons.join('；')}</small></span><Tag color={a.canChat ? 'success' : a.published ? 'gold' : 'default'}>{a.published ? a.canChat ? '已发布' : '暂不可用' : '草稿'}</Tag><ArrowRightOutlined /></button>)}</div> : <Empty description="暂无问答应用" image={Empty.PRESENTED_IMAGE_SIMPLE} />}
      </Card><Card title="知识处理动态" extra={<Tag>{data.jobs.length} 项</Tag>}>
        {data.jobs.length ? data.jobs.map(j => <div className="activity" key={j.id}><span className={`activity-dot ${j.status === 'failed' ? 'failed' : j.status === 'completed' ? 'ready' : 'processing'}`} /><div><b>{j.knowledgeName}</b><p>{j.documentName} · {j.kind === 'parse' ? '解析' : '索引'} · {new Date(j.created).toLocaleString('zh-CN')}</p>{j.error && <small>{j.error}</small>}<Button type="link" size="small" onClick={() => navigate(`/knowledge/${j.kbId}`)}>查看文件</Button></div><Tag color={j.status === 'failed' ? 'error' : j.status === 'completed' ? 'success' : 'processing'}>{{ failed: '处理失败', completed: '处理完成', running: '处理中' }[j.status] || j.status}</Tag></div>) : <Empty description="暂无处理任务" image={Empty.PRESENTED_IMAGE_SIMPLE} />}
      </Card></div>
    </>}</Spin>
  </div>
}
