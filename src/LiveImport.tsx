import { useState } from 'react'
import { Alert, App, Button, Descriptions, Drawer, Form, InputNumber, Space, Steps, Switch, Tag, Upload } from 'antd'
import { CheckCircleOutlined, DeleteOutlined, FileTextOutlined, InboxOutlined } from '@ant-design/icons'
import { request, jsonBody } from './api'
import { getAll } from './serviceTypes'
import type { Knowledge } from './serviceTypes'

type SavedDocument = {id:string;name:string;state:string;error?:string}
type PreviewChunk = {id:string;documentId:string;text:string;location:string}
export default function LiveImport({ knowledge, open, onClose, onChanged }: {knowledge:Knowledge;open:boolean;onClose:()=>void;onChanged:()=>void}) {
  const { modal, message }=App.useApp()
  const [step,setStep]=useState(0),[files,setFiles]=useState<File[]>([]),[saved,setSaved]=useState<SavedDocument[]>([]),[chunks,setChunks]=useState<PreviewChunk[]>([])
  const [size,setSize]=useState(knowledge.chunkSize||800),[overlap,setOverlap]=useState(knowledge.overlap||120),[ocr,setOcr]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('')
  const base=`/api/v1/knowledge/${knowledge.id}`
  function reset(){setStep(0);setFiles([]);setSaved([]);setChunks([]);setError('')}
  function close(){if(busy)return;if(files.length&&!saved.length)modal.confirm({title:'退出本次导入？',content:'已选择的文件会被清空。',okText:'退出导入',cancelText:'继续编辑',onOk:()=>{reset();onClose()}});else{reset();onClose()}}
  async function parse(){
    if(overlap>=size){setError('重叠长度必须小于目标长度');return}
    setBusy(true);setError('')
    try{
      await request(base,jsonBody({chunkSize:size,overlap},'PATCH'))
      let docs=saved
      if(!docs.length){const body=new FormData();files.forEach(file=>body.append('files',file));docs=(await request<{items:SavedDocument[]}>(base+'/documents',{method:'POST',body})).items;setSaved(docs);onChanged()}
      for(const doc of docs){
        await request(`${base}/documents/${doc.id}/parse`,jsonBody({ocr}))
        let ready=false
        for(let attempt=0;attempt<180;attempt++){
          const current=await request<SavedDocument>(`${base}/documents/${doc.id}`)
          if(current.state==='parsed'||current.state==='ready'){ready=true;break}
          if(current.state==='failed')throw new Error(`${doc.name} 解析失败，请关闭面板后在文件与任务中查看原因并重试`)
          await new Promise(resolve=>setTimeout(resolve,1000))
        }
        if(!ready)throw new Error('解析任务仍在后台执行，可关闭面板后在文件与任务查看进度')
      }
      const previews=await Promise.all(docs.map(doc=>getAll<PreviewChunk>(`${base}/documents/${doc.id}/chunks`)))
      setChunks(previews.flat());setStep(2);onChanged()
    }catch(e){setError((e as Error).message);onChanged()}finally{setBusy(false)}
  }
  async function build(){setBusy(true);setError('');try{for(const doc of saved)await request(`${base}/documents/${doc.id}/index`,{method:'POST'});message.success('索引任务已提交，请在文件与任务查看结果');onChanged();reset();onClose()}catch(e){setError((e as Error).message);onChanged()}finally{setBusy(false)}}
  return <Drawer title={<span>导入知识 <small className="muted">/ {knowledge.name}</small></span>} open={open} onClose={close} size={920} maskClosable={!busy} keyboard={!busy} footer={<div className="import-footer"><span>{files.length} 个文件{busy?' · 正在处理，请稍候':''}</span><Space><Button disabled={busy||step===0||saved.length>0} onClick={()=>setStep(step-1)}>上一步</Button><Button type="primary" loading={busy} disabled={!files.length||(step===1&&overlap>=size)||(step===2&&!chunks.length)} onClick={()=>step===1?void parse():step===3?void build():setStep(step+1)}>{step===3?'确认并构建索引':step===1?'生成分块预览':'下一步'}</Button></Space></div>}>
    <Steps current={step} items={['上传文件','解析设置','分块预览','开始构建'].map(title=>({title}))}/>{error&&<Alert className="space-top" type="error" title={error}/>}
    <div className="import-step">{step===0?<><h2>选择要导入的企业资料</h2><p className="muted">支持 Word、PDF、Markdown、图片和表格，每批最多 20 份、总计 100 MB、单文件最大 50 MB。</p><Upload.Dragger accept=".doc,.docx,.pdf,.md,.png,.jpg,.jpeg,.webp,.xls,.xlsx,.csv" multiple showUploadList={false} beforeUpload={(file,batch)=>{if(file===batch[0])setFiles(current=>{const next=[...current,...batch];if(next.length>20||next.reduce((n,f)=>n+f.size,0)>100*1024*1024||next.some(f=>!f.size||f.size>50*1024*1024)){setError('文件数量或大小超限');return current}if(new Set(next.map(f=>f.name.toLowerCase())).size!==next.length){setError('存在同名文件，请移除重复文件');return current}setError('');return next});return false}}><p className="upload-symbol"><InboxOutlined/></p><h3>拖拽文件到此处，或点击选择</h3><p>PDF · DOCX · MD · PNG/JPG · XLSX/CSV</p></Upload.Dragger><div className="import-file-list">{files.map(file=><div key={file.name}><FileTextOutlined/><span><b>{file.name}</b><small>{(file.size/1024).toFixed(1)} KB</small></span><Button type="text" icon={<DeleteOutlined/>} aria-label={`移除${file.name}`} onClick={()=>setFiles(current=>current.filter(f=>f!==file))}/></div>)}</div><Alert type="info" title="原文件将保存到本机数据库和文件目录；下一步确认设置后执行真实解析。"/></>:step===1?<><h2>解析与分块设置</h2><Form layout="vertical"><div className="toggle-setting"><span><b>图片与扫描件执行云端 OCR</b><small>启用后，相关图片将发送至配置的模型服务商。</small></span><Switch checked={ocr} disabled={busy} onChange={setOcr}/></div><div className="two-fields"><Form.Item label="目标分块长度（字符）"><InputNumber min={100} max={4000} value={size} onChange={v=>setSize(v||800)}/></Form.Item><Form.Item label="重叠长度（字符）" validateStatus={overlap>=size?'error':''} help={overlap>=size?'重叠必须小于目标长度':undefined}><InputNumber min={0} max={3999} value={overlap} onChange={v=>setOverlap(v||0)}/></Form.Item></div><Descriptions bordered column={1} items={[{key:'embedding',label:'Embedding',children:knowledge.embedding||'尚未配置'}]}/><Alert className="space-top" type="info" title="生成预览只执行上传、解析与分块；确认构建后才调用向量模型。"/></Form></>:step===2?<><h2>检查分块和来源</h2><p className="muted">以下内容来自真实文件。Word 显示段落，Excel 显示工作表与行，PDF 显示页码。</p>{chunks.map((chunk,i)=><article className="chunk-item" key={chunk.id}><div className="chunk-item-top"><Tag color="blue">分块 {i+1}</Tag><span>{saved.find(doc=>doc.id===chunk.documentId)?.name}</span></div><p>{chunk.text}</p><div className="chunk-meta">来源：{chunk.location}</div></article>)}</>:<div className="build-confirm"><span className="confirm-check"><CheckCircleOutlined/></span><h2>准备构建知识库索引</h2><p>将调用配置的 Embedding 模型，可能产生用量。</p><Descriptions bordered column={1} items={[{key:'kb',label:'目标知识库',children:knowledge.name},{key:'files',label:'文件数量',children:`${saved.length} 份`},{key:'chunks',label:'实际分块',children:chunks.length},{key:'model',label:'Embedding',children:knowledge.embedding||'尚未配置'}]}/></div>}</div>
  </Drawer>
}
