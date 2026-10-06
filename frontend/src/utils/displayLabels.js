const CATEGORY_LABELS = {
  announcement: '图书馆公告',
  art: '艺术',
  borrowing: '借阅规则',
  conduct: '行为规范',
  faq: '常见问题',
  fiction: '小说',
  general: '通用资料',
  history: '历史',
  hours: '开放时间',
  language: '语言文化资料',
  latest: '最新资讯',
  notice: '通知公告',
  lecture: '讲座信息',
  literature: '文学',
  membership: '会员制度',
  minnan: '闽南地方文献',
  hongshu: '红树学人档案',
  other: '其他特藏',
  philosophy: '哲学',
  regulation: '规章制度',
  science: '科学',
  service: '服务指南',
  technology: '技术',
}

const SOURCE_LABELS = {
  chat: '对话记录',
  feedback: '推荐反馈',
  manual: '手动录入',
  library_official: '图书馆官网',
  pdf: 'PDF 文档导入',
  special_collection: '特藏资料',
  unknown: '来源未标注',
  wechat: '公众号文章导入',
}

function containsChinese(value) {
  return /[\u3400-\u9fff]/.test(value)
}

export function categoryLabel(value) {
  const key = String(value || '').trim()
  if (!key) return ''
  return CATEGORY_LABELS[key.toLowerCase()] || (containsChinese(key) ? key : '其他分类')
}

export function sourceLabel(value) {
  const key = String(value || '').trim()
  if (!key) return ''
  return SOURCE_LABELS[key.toLowerCase()] || (containsChinese(key) ? key : '其他来源')
}
