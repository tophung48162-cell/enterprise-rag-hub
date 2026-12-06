// @vitest-environment jsdom
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { App as AntApp, ConfigProvider } from 'antd'
import { MemoryRouter } from 'react-router-dom'
import HubApp from './HubApp'

beforeAll(() => {
  window.matchMedia = vi.fn().mockImplementation(() => ({ matches: false, media: '', onchange: null, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {}, dispatchEvent() { return false } }))
  const computed = window.getComputedStyle.bind(window)
  window.getComputedStyle = (element: Element) => computed(element)
})
beforeEach(() => { vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} }) })
afterEach(() => { cleanup(); localStorage.clear(); vi.unstubAllGlobals() })
function show(route: string) {
  return render(<ConfigProvider theme={{ token: { motion: false } }}><AntApp><MemoryRouter initialEntries={[route]}><HubApp initialMode="live" /></MemoryRouter></AntApp></ConfigProvider>)
}
const admin = { id: 'admin', role: 'admin', name: '管理员', kbIds: [] }
const dashboard = { metrics: { knowledge: 2, documents: 3, indexedDocuments: 1, applications: 0, publishedApplications: 0, queries: 0 }, applications: [], jobs: [], modelStatus: [] }
function mockApi(overrides: Record<string, unknown> = {}) {
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (url in overrides) return new Response(JSON.stringify(overrides[url]))
    if (url === '/api/v1/access/me') return new Response(JSON.stringify(admin))
    if (url === '/api/v1/workbench') return new Response(JSON.stringify(dashboard))
    if (url.startsWith('/api/v1/applications')) return new Response(JSON.stringify({ items: [], total: 0 }))
    if (url.startsWith('/api/v1/knowledge')) return new Response(JSON.stringify({ items: [], total: 0 }))
    if (url === '/api/v1/model-catalog') return new Response(JSON.stringify({ items: [] }))
    return new Response(JSON.stringify({ detail: 'unexpected request' }), { status: 404 })
  }))
}
describe('six modules use the real API', () => {
  it('renders persisted dashboard results and ignores old local demo records', async () => {
    localStorage.setItem('knowledge-hub-workspace-v3', JSON.stringify({ version: 3, tasks: [{ error: '云端 OCR 请求超时' }], assistants: [{ name: '地方饮食知识助手' }] }))
    mockApi(); show('/workbench')
    expect(await screen.findByText('1 份已建立索引')).toBeTruthy()
    expect(screen.queryByText('地方饮食知识助手')).toBeNull()
    expect(screen.queryByText('云端 OCR 请求超时')).toBeNull()
    expect(screen.getByRole('navigation', { name: '主导航' }).querySelectorAll('button')).toHaveLength(6)
    expect(screen.queryByRole('combobox', { name: '切换体验角色' })).toBeNull()
    expect(screen.getByText('暂无处理任务')).toBeTruthy()
  })
  it('navigates applications to the API-backed application page', async () => {
    mockApi(); show('/workbench')
    await screen.findByText('1 份已建立索引')
    fireEvent.click(screen.getByRole('button', { name: /全部应用/ }))
    expect(await screen.findByText('暂无问答应用，先创建一个草稿')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /新建应用/ }))
    expect(await screen.findByText('保存草稿')).toBeTruthy()
    expect(screen.getByLabelText('关联知识库')).toBeTruthy()
  })
  it('does not fall back to sample counts when the API fails', async () => {
    mockApi(); vi.mocked(fetch).mockImplementation(async (url) => String(url) === '/api/v1/access/me' ? new Response(JSON.stringify(admin)) : new Response(JSON.stringify({ detail: '数据库暂时不可用' }), { status: 503 }))
    show('/workbench')
    expect(await screen.findByText('数据库暂时不可用')).toBeTruthy()
    expect(screen.queryByText('地方饮食知识助手')).toBeNull()
  })
  it('gates routes using the service principal, not a locally selected role', async () => {
    localStorage.setItem('knowledge-hub-role-v3', 'admin')
    mockApi({ '/api/v1/access/me': { id: 'reader', role: 'user', kbIds: [] } }); show('/models')
    expect(await screen.findByText('当前访问码无权访问此模块')).toBeTruthy()
  })
})


it('keeps original demo records available through the explicit archive switch', async () => {
  mockApi(); show('/workbench')
  await screen.findByText('1 份已建立索引')
  fireEvent.click(screen.getByRole('radio', {name:'原型资料'}))
  expect(await screen.findByText('地方饮食知识助手')).toBeTruthy()
  expect(screen.getByRole('combobox', {name:'切换体验角色'})).toBeTruthy()
  fireEvent.click(screen.getByRole('radio', {name:'真实服务'}))
  expect(await screen.findByText('1 份已建立索引')).toBeTruthy()
  expect(screen.queryByText('地方饮食知识助手')).toBeNull()
})

it('connects using the token API field and keeps the access code out of browser storage', async () => {
  let connected=false
  const token='test-local-access-code-123456789'
  vi.stubGlobal('fetch',vi.fn(async(url:string,init?:RequestInit)=>{
    if(url==='/api/v1/access/session'){
      connected=JSON.parse(String(init?.body)).token===token
      return new Response(JSON.stringify(connected?admin:{detail:'invalid'}),{status:connected?200:401})
    }
    if(url==='/api/v1/access/me')return new Response(JSON.stringify(connected?admin:{detail:'未连接'}),{status:connected?200:401})
    if(url==='/api/v1/workbench')return new Response(JSON.stringify(dashboard))
    return new Response(JSON.stringify({items:[],total:0}))
  }))
  show('/workbench')
  fireEvent.change(await screen.findByLabelText('服务访问码'),{target:{value:'  '+token+'  '}})
  fireEvent.click(screen.getByRole('button',{name:'连接服务'}))
  expect(await screen.findByText('1 份已建立索引')).toBeTruthy()
  expect(JSON.stringify(localStorage)).not.toContain(token)
})

it('keeps application streaming and citation actions in the restored chat layout', async () => {
  const assistant={id:'travel',name:'差旅助手',published:true,canChat:true,model:'qwen-plus',kbIds:['kb1'],publishedVersion:1,description:'差旅资料问答',unavailableReasons:[]}
  const citation={id:'chunk1',text:'住宿标准为600元',name:'差旅制度.docx',location:'段落 2',score:0.9,downloadUrl:'/api/v1/knowledge/kb1/documents/doc1/original'}
  let sent=false
  vi.stubGlobal('fetch',vi.fn(async(url:string,init?:RequestInit)=>{
    if(url==='/api/v1/access/me')return new Response(JSON.stringify(admin))
    if(url.startsWith('/api/v1/applications'))return new Response(JSON.stringify({items:[assistant],total:1}))
    if(url.startsWith('/api/v1/chat/sessions?'))return new Response(JSON.stringify({items:sent?[{id:'s1',title:'住宿标准是什么',assistantId:'travel'}]:[]}))
    if(url==='/api/v1/chat/sessions'&&init?.method==='POST')return new Response(JSON.stringify({id:'s1'}))
    if(url==='/api/v1/chat/sessions/s1/stream'){
      sent=true
      expect(JSON.parse(String(init?.body)).question).toBe('住宿标准是什么')
      return new Response('event: start\ndata: {"runId":"run1"}\n\nevent: token\ndata: {"text":"住宿标准为600元 [1]"}\n\nevent: done\ndata: {"status":"completed"}\n\n')
    }
    if(url==='/api/v1/chat/sessions/s1')return new Response(JSON.stringify({messages:[{id:'u1',role:'user',text:'住宿标准是什么',status:'completed',citations:[]},{id:'a1',role:'assistant',text:'住宿标准为600元 [1]',status:'completed',citations:[citation]}]}))
    return new Response('{}')
  }))
  show('/chat?assistant=travel')
  await screen.findByText('你好，我是差旅助手')
  fireEvent.change(screen.getByLabelText('问答问题'),{target:{value:'住宿标准是什么'}})
  fireEvent.click(screen.getByRole('button',{name:/发送问题/}))
  expect(await screen.findByText('住宿标准为600元 [1]')).toBeTruthy()
  const source=await screen.findByRole('button',{name:/差旅制度.docx/})
  fireEvent.click(source)
  expect(await screen.findByText('引用来源')).toBeTruthy()
  expect(screen.getByRole('link',{name:'下载原文件'})).toBeTruthy()
})

it('explains why a draft cannot chat and provides working setup links', async () => {
  mockApi({
    '/api/v1/applications?limit=200&offset=0':{items:[{id:'draft1',name:'差旅资料助手',published:false,canChat:false,model:'',kbIds:['kb1'],unavailableReasons:['应用尚未发布']}],total:1},
    '/api/v1/chat/sessions?limit=200':{items:[]},
    '/api/v1/model-catalog':{items:[{capability:'llm',configured:false,enabled:null},{capability:'embedding',configured:false,enabled:null}]},
    '/api/v1/model-configs':{items:[]},
  })
  show('/chat')
  expect(await screen.findByText('问答尚未就绪')).toBeTruthy()
  expect(screen.getByText('「差旅资料助手」尚未发布')).toBeTruthy()
  expect(screen.getByText('问答模型（LLM）尚未配置或启用')).toBeTruthy()
  expect(screen.getByLabelText('问答问题').hasAttribute('disabled')).toBe(true)
  expect(screen.getByRole('button',{name:/发送问题/}).hasAttribute('disabled')).toBe(true)
  expect(vi.mocked(fetch).mock.calls.some(([url,init])=>String(url)==='/api/v1/chat/sessions'&&init?.method==='POST')).toBe(false)
  fireEvent.click(screen.getByRole('button',{name:'去配置模型'}))
  expect(await screen.findByRole('heading',{name:'模型服务'})).toBeTruthy()
  expect(screen.getByText('模型配置')).toBeTruthy()
})

it('shows the original business cards from the API and keeps acceptance libraries in a separate view', async () => {
  const names=['特色菜知识库','企业制度与员工服务','产品与技术文档','客户服务与支持','合同与合规资料','项目交付经验库']
  const libraries=[...names.map((name,i)=>({id:`business-${i}`,name,description:'原业务分类',department:'企业通用',color:'blue',documents:0,chunks:0,indexedDocuments:0,embedding:'text-embedding-v4',published:false,updated:'2026-12-06T00:00:00Z'})),{id:'acceptance',name:'百炼全链路验收 1206-165801',description:'合成验收资料',department:'开发验收',color:'blue',documents:2,chunks:2,indexedDocuments:2,embedding:'text-embedding-v4',published:true,updated:'2026-12-06T00:00:00Z'}]
  mockApi({'/api/v1/knowledge?limit=200&offset=0':{items:libraries,total:libraries.length}})
  show('/knowledge')
  await screen.findByRole('heading',{name:names[0]},{timeout:5000})
  expect(screen.getAllByRole('heading',{level:3}).map(h=>h.textContent)).toEqual(names)
  expect(screen.queryByRole('button',{name:'百炼全链路验收 1206-165801'})).toBeNull()
  expect(screen.getAllByText('待导入')).toHaveLength(6)
  fireEvent.click(screen.getByRole('button',{name:'验收资料（1）'}))
  expect(await screen.findByRole('button',{name:'百炼全链路验收 1206-165801'})).toBeTruthy()
  expect(screen.queryByRole('button',{name:'特色菜知识库'})).toBeNull()
  fireEvent.click(screen.getByRole('button',{name:'返回业务知识库'}))
  expect(await screen.findByRole('button',{name:'特色菜知识库'})).toBeTruthy()
}, 15000)


it('starts a usable business conversation after viewing history from a removed acceptance app', async () => {
  const assistant={id:'food',name:'地方饮食知识助手',published:true,canChat:true,model:'qwen-plus',kbIds:['kb1'],description:'饮食资料问答',unavailableReasons:[]}
  mockApi({
    '/api/v1/applications?limit=200&offset=0':{items:[assistant],total:1},
    '/api/v1/chat/sessions?limit=200':{items:[{id:'old-session',title:'旧的验收对话',assistantId:'removed-app'}]},
    '/api/v1/chat/sessions/old-session':{assistantId:'removed-app',messages:[]},
  })
  show('/chat')
  await screen.findByText('你好，我是地方饮食知识助手')
  fireEvent.click(screen.getByRole('button',{name:/旧的验收对话/}))
  expect(await screen.findByText('此历史会话关联的应用已移除，仍可查看记录。请点击「新建对话」使用当前业务助手。')).toBeTruthy()
  fireEvent.click(screen.getAllByRole('button',{name:/新建对话/})[0])
  expect(await screen.findByText('你好，我是地方饮食知识助手')).toBeTruthy()
  expect((screen.getByLabelText('问答问题') as HTMLTextAreaElement).disabled).toBe(false)
})

it('opens the upload wizard when using the direct knowledge import route', async()=>{
  const kb={id:'kb-import',name:'演示资料',description:'上传入口',department:'项目交付',color:'blue',documents:0,chunks:0,indexedDocuments:0,embedding:'text-embedding-v4',chunkSize:800,overlap:120,strategy:'structure',updated:'2026-12-06T00:00:00Z'}
  mockApi({'/api/v1/knowledge/kb-import':kb,'/api/v1/knowledge?limit=200&offset=0':{items:[kb],total:1}})
  show('/knowledge/kb-import/import')
  expect(await screen.findByRole('dialog',{}, {timeout:5000})).toBeTruthy()
  expect(screen.getByText('选择要导入的企业资料')).toBeTruthy()
  expect(screen.getByRole('button',{name:/拖拽文件到此处/})).toBeTruthy()
},15000)
