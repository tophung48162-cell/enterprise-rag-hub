// Keep developer acceptance libraries separate from the user's business catalog.
export function isAcceptanceKnowledge(item: {name: string; department: string}) {
  return (item.department === '测试' && ['真实解析验收', '后端存储验收'].includes(item.name)) ||
    (item.department === '开发验收' && item.name.startsWith('百炼全链路验收 '))
}
export const businessKnowledgeOrder = ['特色菜知识库','企业制度与员工服务','产品与技术文档','客户服务与支持','合同与合规资料','项目交付经验库']
export function businessOrder(name: string) { const index = businessKnowledgeOrder.indexOf(name); return index < 0 ? businessKnowledgeOrder.length : index }
