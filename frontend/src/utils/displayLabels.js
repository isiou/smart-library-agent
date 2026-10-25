/**
 * 后端枚举值 → 界面中文文案的唯一映射表。
 *
 * 取值由后端定义（`books.category` 是中图法类目、`special_collections.collection_type`
 * 是 minnan / hongshu / language / other、借阅状态是 borrowed / returned / overdue /
 * returned_late）。同一张表在 6 个文件里各抄一份时，改动只会落到其中一份上 —— 于是
 * 同一个状态在列表页是「逾期归还」、在仪表盘是「逾期」，而构建不会报错。
 *
 * 找不到映射时：含中文的取值原样返回（后端新增了中文类目不必等前端发版），
 * 纯英文的取值退化为「其他分类 / 其他来源」（不把内部枚举名暴露给读者）。
 */

const CATEGORY_LABELS = {
  announcement: '图书馆公告',
  art: '艺术',
  borrowing: '借阅规则',
  conduct: '行为规范',
  faq: '常见问题',
  fiction: '小说',
  general: '通用资料',
  history: '历史',
  language: '语言文化资料',
  latest: '最新资讯',
  notice: '通知公告',
  lecture: '讲座信息',
  literature: '文学',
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
  // 活动中心的两个来源（后端 `activity_service.SOURCE_WECHAT_*`）：
  // 一个是管理员粘贴链接逐条抓取，一个是走公众号 API 批量拉取，文案不能混。
  wechat_import: '公众号导入',
  wechat_sync: '公众号同步',
}

/**
 * 借阅状态：文案与徽章样式一次性定义。
 *
 * `returned_late` 取 `badge-warning` 而不是 `badge-error`：书已经还回架上，
 * 没有待处理的问题，只是「曾经晚还」—— 这正是 warning 的语义；`overdue`
 * 才表示书还在读者手上且已超期，需要动作。两者都标红会让「需要处理的记录」
 * 失去显著性。同一个状态在借阅页与仪表盘必须同一副面孔，所以徽章类名只在这里定义。
 */
export const BORROW_STATUS = {
  borrowed: { label: '借阅中', badge: 'badge-info' },
  returned: { label: '已归还', badge: 'badge-success' },
  returned_late: { label: '逾期归还', badge: 'badge-warning' },
  overdue: { label: '已逾期', badge: 'badge-error' },
}

/**
 * 活动状态。列表卡片与详情弹窗共用；未发布的内容对学生不可见，
 * 这些文案只出现在管理员视角。
 */
export const ACTIVITY_STATUS = {
  published: '已发布',
  draft: '草稿',
  cancelled: '已取消',
}

/** 活动 AI 整理状态（后端 `refine_status`）。 */
export const REFINE_STATUS = {
  pending: '待整理',
  running: '整理中',
  done: '已整理',
  failed: '整理失败',
  skipped: '无需整理',
}

/** 最新消息的审核状态。 */
export const NEWS_STATUS = {
  published: '已发布',
  pending: '待审核',
  withdrawn: '已撤下',
  rejected: '未通过',
}

function containsChinese(value) {
  return /[\u3400-\u9fff]/.test(value)
}

/** 分类标签；未知的英文取值统一显示「其他分类」，中文取值原样保留。 */
export function categoryLabel(value) {
  const key = String(value || '').trim()
  if (!key) return ''
  return CATEGORY_LABELS[key.toLowerCase()] || (containsChinese(key) ? key : '其他分类')
}

/**
 * 兴趣词展示：已知分类码转中文，其余原样保留。
 *
 * 与 `categoryLabel` 的区别是不能兜底成「其他分类」——兴趣词里还有作者名、
 * 编程语言等自由文本（刘慈欣、Python），那些必须原样显示。
 */
export function interestTermLabel(value) {
  const key = String(value || '').trim()
  if (!key) return ''
  return CATEGORY_LABELS[key.toLowerCase()] || key
}

/** 来源标签；未知的英文取值统一显示「其他来源」，中文取值原样保留。 */
export function sourceLabel(value) {
  const key = String(value || '').trim()
  if (!key) return ''
  return SOURCE_LABELS[key.toLowerCase()] || (containsChinese(key) ? key : '其他来源')
}

/** 借阅状态的文案与徽章类名；未知状态原样返回，徽章留空。 */
export function borrowStatusMeta(status) {
  const key = String(status || '').trim()
  return BORROW_STATUS[key] || { label: key, badge: '' }
}

/** 活动状态文案；未知取值原样返回。 */
export function activityStatusLabel(status) {
  const key = String(status || '').trim()
  return ACTIVITY_STATUS[key] || key
}

/** 活动 AI 整理状态文案；未知取值原样返回。 */
export function refineStatusLabel(status) {
  const key = String(status || '').trim()
  return REFINE_STATUS[key] || key
}

/**
 * 服务阶段的短名：`教师（教学科研期）` → `教师`。
 *
 * 后端给的是 `身份（阶段特征）`。页头那颗胶囊只放得下短名 —— 整串直接显示
 * 会让人看不懂它是什么（身份？筛选条件？服务模式？），而括号里的阶段特征
 * 放进 `lifecycleStageHint` 的 tooltip 里说明。
 */
export function lifecycleStageShort(label) {
  return String(label || '')
    .split('（')[0]
    .trim()
}

/** 服务阶段胶囊的说明文字：说清它从哪来、本阶段做什么。 */
export function lifecycleStageHint(stage) {
  const label = String(stage?.label || '').trim()
  if (!label) return ''
  const focus = (stage?.focus || []).filter(Boolean).join('；')
  return `按账号身份推导的服务阶段：${label}${focus ? `。本阶段服务重点：${focus}` : ''}`
}
