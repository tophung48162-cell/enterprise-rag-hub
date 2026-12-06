import { request, jsonBody } from './api'
import { getAll } from './serviceTypes'
import type { Knowledge } from './serviceTypes'
import type { HubState } from './workspace'
import { businessKnowledgeOrder } from './knowledgePresentation'

type SourceDoc = {id:string;name:string;state:string;sha256?:string}
export type RecoveryReport = {source: string; restored: string[]; alreadyPresent: string[]; missing: string[]; emptyLibraries: string[]; failed: string[]}
export function makeRecoveryDocuments(state:HubState, source:string) {
  return state.documents.flatMap(doc=>{
    const kb=state.knowledge.find(k=>k.id===doc.kbId)
    if(!kb||!businessKnowledgeOrder.includes(kb.name))return []
    const chunks=state.chunks.filter(chunk=>chunk.documentId===doc.id)
    const usable=chunks.map(chunk=>({title:chunk.title,text:state.edits?.[chunk.id]??chunk.text})).filter(chunk=>chunk.text.trim())
    return [{library:kb.name,originalName:doc.name,name:doc.name+'（原型恢复文本）.md',text:usable.length?`# ${doc.name}（原型恢复文本）\n\n> 恢复来源：${source}。本文件保留原型中可找回的正文与人工修订，不是原始 PDF、Word、Excel 或图片文件；原型内容可能只是演示节选，不代表完整原件或真实企业制度。\n\n`+usable.map(chunk=>`## ${chunk.title}\n\n${chunk.text}`).join('\n\n'):null}]
  })
}
export async function recoverPrototypeDocuments(state:HubState, source:string, progress:(value:string)=>void):Promise<RecoveryReport> {
  const report:RecoveryReport={source,restored:[],alreadyPresent:[],missing:[],emptyLibraries:[],failed:[]}
  const libraries=await getAll<Knowledge>('/api/v1/knowledge')
  const plans=makeRecoveryDocuments(state,source)
  for(const name of businessKnowledgeOrder)if(!plans.some(doc=>doc.library===name))report.emptyLibraries.push(name)
  for(const library of libraries.filter(k=>businessKnowledgeOrder.includes(k.name))){
    const base=`/api/v1/knowledge/${library.id}`
    const existing=await getAll<SourceDoc>(base+'/documents')
    for(const plan of plans.filter(p=>p.library===library.name)){
      if(!plan.text){report.missing.push(`${library.name} / ${plan.originalName}：原型无可恢复正文，未找到原文件`);continue}
      progress(`正在恢复 ${library.name} / ${plan.originalName}`)
      try{
        const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(plan.text)))).map(b=>b.toString(16).padStart(2,'0')).join('')
        const sameName=existing.find(d=>d.name===plan.name)
        const name=sameName?.sha256&&sameName.sha256!==hash?plan.name.replace('（原型恢复文本）.md',`（原型恢复文本-${hash.slice(0,8)}）.md`):plan.name
        let doc=existing.find(d=>d.name===name)
        if(!doc){const body=new FormData();body.append('files',new File([plan.text],name,{type:'text/markdown'}));doc=(await request<{items:SourceDoc[]}>(base+'/documents',{method:'POST',body})).items[0];existing.push(doc)}
        else if(doc.state==='ready'){report.alreadyPresent.push(`${library.name} / ${plan.originalName}`);continue}
        if(doc.state==='uploaded'||doc.state==='failed')await request(`${base}/documents/${doc.id}/parse`,jsonBody({ocr:false}))
        const wait=async(target:string)=>{
          for(let attempt=0;attempt<120;attempt++){
            const current=await request<SourceDoc>(`${base}/documents/${doc!.id}`)
            if(current.state===target)return
            if(current.state==='failed')throw new Error('解析失败，请在文件与任务查看原因')
            if(target==='ready'&&current.state==='parsed'){
              const jobs=await request<{items:{documentId:string;status:string;error?:string}[]}>(base+'/jobs')
              const latest=jobs.items.find(job=>job.documentId===doc!.id)
              if(latest?.status==='failed')throw new Error(latest.error||'索引失败')
            }
            await new Promise(resolve=>setTimeout(resolve,1000))
          }
          throw new Error('后台任务仍在执行，请在文件与任务查看进度')
        }
        if(doc.state!=='ready'){
          if(doc.state!=='indexing'){await wait('parsed');await request(`${base}/documents/${doc.id}/index`,{method:'POST'})}
          await wait('ready')
        }
        report.restored.push(`${library.name} / ${plan.originalName}`)
      }catch(error){report.failed.push(`${library.name} / ${plan.originalName}：${(error as Error).message}`)}
    }
  }
  return report
}
