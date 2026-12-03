/**
 * 工具调用的展示元数据（唯一来源）。
 *
 * key 必须与 `backend/app/tools/registry.py` 里的工具名一致。
 * `LEGACY_TOOL_ALIASES` 仅用于历史消息，不参与当前工具集合校验。
 * `SERVER_TOOL_META` 是上游执行的联网工具，不在注册表里，单独一张表；
 * 放进 `TOOL_META` 会破坏“键与注册表一致”的守卫。
 * 文案描述任务本身，不暴露实现与函数名。
 *
 * 为什么单独一个模块：`ChatProcess.vue`（过程时间线里的工具步骤）要用这套图标与说法。
 * 各存一份的话，新增工具时只有一处会更新，另一处静默显示原始函数名。
 */

export const TOOL_META = {
  get_current_datetime: { icon: 'clock', label: '查询当前时间', progress: '正在确认北京时间' },
  ask_user: { icon: 'message-circle', label: '确认需求选项', progress: '正在整理需要确认的选项' },
  search_books: { icon: 'search', label: '检索馆藏图书', progress: '正在图书馆目录中查找' },
  get_book_detail: { icon: 'file-text', label: '查询图书详情', progress: '正在核对书目信息' },
  get_book_location: { icon: 'map-pin', label: '查询馆藏位置', progress: '正在查找书架与馆藏状态' },
  recommend_books: { icon: 'book-open', label: '筛选推荐图书', progress: '正在按需求筛选馆藏' },
  get_book_highlights: { icon: 'bar-chart', label: '查询热门与推荐', progress: '正在读取热门榜单与馆员推荐' },
  get_my_borrowing: { icon: 'book-open', label: '查询我的借阅', progress: '正在核对你的借阅记录' },
  get_my_reading_profile: { icon: 'user', label: '查看我的阅读画像', progress: '正在整理你的阅读偏好' },
  find_reading_peers: { icon: 'target', label: '寻找学习伙伴', progress: '正在匹配兴趣相近的读者' },
  list_reading_communities: { icon: 'message-circle', label: '查看阅读社群', progress: '正在整理阅读社群' },
  search_knowledge_base: {
    icon: 'clipboard-list',
    label: '查询服务与规章',
    progress: '正在查找相关服务说明',
  },
  search_latest_news: { icon: 'calendar', label: '查询图书馆最新消息', progress: '正在查找最新消息与通知' },
  get_latest_news_detail: { icon: 'newspaper', label: '读取消息详情', progress: '正在读取官网消息全文' },
  search_web: { icon: 'external-link', label: '联网搜索', progress: '正在搜索网络信息' },
  fetch_web_page: { icon: 'file-text', label: '读取网页与图片', progress: '正在读取网页和图片' },
  search_web_images: { icon: 'image', label: '搜索网页图片', progress: '正在搜索并整理图片' },
  get_library_workflow: { icon: 'layers', label: '展示找书流程', progress: '正在整理图书馆服务流程' },
  render_svg: { icon: 'image', label: '生成 SVG 图示', progress: '正在绘制图示' },
  remember_user_preference: { icon: 'plus', label: '更新阅读偏好', progress: '正在保存你的阅读偏好' },
  log_recommendation_feedback: {
    icon: 'check-circle',
    label: '记录推荐反馈',
    progress: '正在记录本次反馈',
  },
  generate_reading_promotion: { icon: 'send', label: '生成阅读推广内容', progress: '正在整理推广内容' },
  search_special_collections: { icon: 'building', label: '检索图书馆特藏', progress: '正在查找特藏资料' },
  get_special_collection_detail: {
    icon: 'file-text',
    label: '读取特藏详情',
    progress: '正在读取特藏著录与正文',
  },
  get_scholar_profile: { icon: 'clipboard-list', label: '查看学人档案', progress: '正在整理学人论文与机构' },
  list_special_exhibitions: { icon: 'building', label: '查看特藏展览', progress: '正在整理特藏展线' },
  get_special_exhibition_detail: {
    icon: 'file-text',
    label: '读取展览详情',
    progress: '正在读取展览叙事与展项',
  },
  get_collection_insights: { icon: 'bar-chart', label: '分析馆藏数据', progress: '正在汇总馆藏情况' },
  get_space_utilization: { icon: 'map-pin', label: '分析空间使用', progress: '正在汇总空间使用数据' },
  list_activities: { icon: 'calendar', label: '查询图书馆活动', progress: '正在查找近期活动' },
  get_activity_detail: { icon: 'calendar', label: '读取活动详情', progress: '正在读取活动安排与报名信息' },
  list_reading_activities: {
    icon: 'newspaper',
    label: '检索阅读活动档案',
    progress: '正在查找阅读活动文章',
  },
}

// 上游执行的联网工具（DEEPSEEK_WEB_SEARCH_MODE=server）：不在注册表里，单独一张表。
const SERVER_TOOL_META = new Map([
  ['deepseek_web_search', { icon: 'external-link', label: '联网搜索', progress: '正在搜索网络信息' }],
  ['deepseek_read_url', { icon: 'file-text', label: '阅读链接', progress: '正在阅读网页内容' }],
])

const LEGACY_TOOL_ALIASES = new Map([
  ['get_popular_books', 'get_book_highlights'],
  ['special_collection_search', 'search_special_collections'],
  ['collection_insights', 'get_collection_insights'],
  ['space_utilization', 'get_space_utilization'],
  ['search_books_online', 'search_web'],
  ['show_library_workflow', 'get_library_workflow'],
])

/** 取某个工具的展示元数据；历史消息里的旧工具名也映射到当前元数据。 */
export function toolMeta(toolName) {
  const current = LEGACY_TOOL_ALIASES.get(toolName) || toolName
  return (
    TOOL_META[current] ||
    SERVER_TOOL_META.get(current) || {
      icon: 'loader',
      label: '查询相关资料',
      progress: '正在查询相关资料',
    }
  )
}
