import { useCallback, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Alert, Button, Form, Input, Result, Spin } from 'antd'
import { Route, Routes, useLocation } from 'react-router-dom'
import { request, jsonBody, ApiError } from './api'
import WorkbenchPage from './WorkbenchPage'
import { KnowledgeListPage, KnowledgeDetailPage } from './KnowledgePages'
import ApplicationsPage from './ApplicationsPage'
import ChatPage from './ChatPage'
import ConnectedModelServices from './ConnectedModelServices'
import { Logs } from './RealWorkspace'
import { canAccessPath } from './permissions'
import { isAcceptanceKnowledge } from './knowledgePresentation'
import { getAll } from './serviceTypes'
import type { Principal, Knowledge } from './serviceTypes'

export function useServiceIdentity(active: boolean) {
  const [principal, setPrincipal] = useState<Principal | null>(null)
  const [error, setError] = useState(''), [loading, setLoading] = useState(false)
  const [needsAccess, setNeedsAccess] = useState(false), [count, setCount] = useState<number | null>(null)
  const refresh = useCallback(async () => {
    setLoading(true)
    try {
      const identity = await request<Principal>('/api/v1/access/me')
      setPrincipal(identity); setNeedsAccess(false); setError('')
      const libraries = await getAll<Knowledge>('/api/v1/knowledge')
      setCount(libraries.filter(k => !isAcceptanceKnowledge(k)).length)
    } catch (e) {
      setError((e as Error).message)
      if (e instanceof ApiError && e.status === 401) { setPrincipal(null); setCount(null); setNeedsAccess(true) }
    } finally { setLoading(false) }
  }, [])
  useEffect(() => {
    if (!active) return
    void refresh()
    const expired = () => { setPrincipal(null); setCount(null); setNeedsAccess(true) }
    window.addEventListener('rag-session-expired', expired)
    const changed = () => { void refresh() }
    window.addEventListener('rag-data-changed', changed)
    return () => { window.removeEventListener('rag-session-expired', expired); window.removeEventListener('rag-data-changed', changed) }
  }, [active, refresh])
  return { principal, error, loading, needsAccess, count, refresh }
}
export type ServiceIdentity = ReturnType<typeof useServiceIdentity>
export default function LivePages({ identity }: { identity: ServiceIdentity }) {
  const { pathname } = useLocation()
  const [code, setCode] = useState(''), [busy, setBusy] = useState(false), [error, setError] = useState('')
  const { principal } = identity
  if (!principal) return <div className="page"><div className="page-heading"><div><h1>连接本机服务</h1><p>使用管理员分配的服务访问码连接真实数据。</p></div></div>{identity.loading ? <Spin /> : <><Alert type={identity.needsAccess ? 'info' : 'error'} title={identity.needsAccess ? '请填写服务访问码' : identity.error || '尚未连接'} /><Form layout="vertical" style={{ maxWidth: 520, marginTop: 24 }} onFinish={() => void (async () => {setBusy(true);setError('');try {await request('/api/v1/access/session',jsonBody({token:code.trim()}));setCode('');await identity.refresh()}catch(e){setError((e as Error).message)}finally{setBusy(false)}})()}><Form.Item label="服务访问码"><Input.Password aria-label="服务访问码" value={code} onChange={e => setCode(e.target.value)} autoComplete="off" /></Form.Item>{error && <Alert type="error" title={error} />}<Button type="primary" htmlType="submit" loading={busy} disabled={!code.trim()}>连接服务</Button></Form><p className="muted">首次本机使用：访问码保存在项目的 backend/data/admin-access-token 文件中。</p></>}</div>
  function permitted(children: ReactNode) { return canAccessPath(principal!.role, pathname) ? children : <Result status="403" title="当前访问码无权访问此模块" /> }
  return <Routes>
    <Route path="/" element={<WorkbenchPage principal={principal} />} />
    <Route path="/workbench" element={<WorkbenchPage principal={principal} />} />
    <Route path="/models" element={permitted(<ConnectedModelServices />)} />
    <Route path="/knowledge" element={permitted(<KnowledgeListPage />)} />
    <Route path="/knowledge/:id" element={permitted(<KnowledgeDetailPage principal={principal} />)} />
    <Route path="/knowledge/:id/import" element={permitted(<KnowledgeDetailPage principal={principal} initialImport />)} />
    <Route path="/applications" element={<ApplicationsPage principal={principal} />} />
    <Route path="/chat" element={<ChatPage canManage={principal.role !== 'user'} canConfigure={principal.role === 'admin'} />} />
    <Route path="/logs" element={permitted(<div className="page"><div className="page-heading"><div><h1>运行日志</h1><p>追踪实际模型调用、问答请求与操作记录。</p></div></div><Logs admin={principal.role === 'admin'} /></div>)} />
    <Route path="*" element={<Result status="404" title="页面不存在" />} />
  </Routes>
}
