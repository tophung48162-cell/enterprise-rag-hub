import { describe, expect, it } from 'vitest'
import { makeRecoveryDocuments } from './prototypeRecovery'
import { seed } from './workspace'

describe('recover original prototype text without claiming original files',()=>{
  it('retains source names, available text and manual edits while marking unavailable originals',()=>{
    const state=structuredClone(seed)
    state.edits[state.chunks[0].id]='原型中保留的人工修订'
    const plans=makeRecoveryDocuments(state,'浏览器缓存')
    expect(plans).toHaveLength(10)
    expect(plans.filter(plan=>plan.text)).toHaveLength(9)
    const word=plans.find(plan=>plan.originalName==='福建饮食文化志.docx')!
    expect(word.name).toBe('福建饮食文化志.docx（原型恢复文本）.md')
    expect(word.text).toContain('不是原始 PDF、Word、Excel 或图片文件')
    expect(plans.find(plan=>plan.originalName==='云南传统名菜百科.pdf')!.text).toContain('原型中保留的人工修订')
    expect(plans.find(plan=>plan.originalName==='采购审批流程图.png')!.text).toBeNull()
    expect(plans.some(plan=>plan.library==='项目交付经验库')).toBe(false)
  })
})
