/**
 * 工具调用的展示元数据（唯一来源）。
 *
 * key 必须与 `backend/app/tools/registry.py` 里的工具名一致。
 * 文案描述任务本身，不暴露实现与函数名。
 *
 * 为什么单独一个模块：`ChatProcess.vue`（过程时间线里的工具步骤）要用这套图标与说法。
 * 各存一份的话，新增工具时只有一处会更新，另一处静默显示原始函数名。
 */

export const TOOL_META = {
  get_current_datetime: { icon: 'clock', label: '查询当前时间', progress: '正在确认北京时间' },
  search_books: { icon: 'search', label: '检索馆藏图书', progress: '正在图书馆目录中查找' },
  get_book_detail: { icon: 'file-text', label: '查询图书详情', progress: '正在核对书目信息' },
  get_book_location: { icon: 'map-pin', label: '查询馆藏位置', progress: '正在查找书架与馆藏状态' },
  recommend_books: { icon: 'book-open', label: '筛选推荐图书', progress: '正在按需求筛选馆藏' },
  get_popular_books: { icon: 'bar-chart', label: '查询热门与推荐', progress: '正在读取热门榜单与馆员推荐' },
  search_knowledge_base: {
    icon: 'clipboard-list',
    label: '查询服务与规章',
    progress: '正在查找相关服务说明',
  },
  search_latest_news: { icon: 'calendar', label: '查询图书馆最新消息', progress: '正在查找最新消息与通知' },
  search_books_online: { icon: 'external-link', label: '补充网络书目', progress: '正在查询公开网络信息' },
  fetch_web_page: { icon: 'file-text', label: '读取网页正文', progress: '正在读取网页内容' },
  remember_user_preference: { icon: 'plus', label: '更新阅读偏好', progress: '正在保存你的阅读偏好' },
  log_recommendation_feedback: {
    icon: 'check-circle',
    label: '记录推荐反馈',
    progress: '正在记录本次反馈',
  },
  generate_reading_promotion: { icon: 'send', label: '生成阅读推广内容', progress: '正在整理推广内容' },
  special_collection_search: { icon: 'building', label: '检索图书馆特藏', progress: '正在查找特藏资料' },
  collection_insights: { icon: 'bar-chart', label: '分析馆藏数据', progress: '正在汇总馆藏情况' },
  space_utilization: { icon: 'map-pin', label: '分析空间使用', progress: '正在汇总空间使用数据' },
  list_activities: { icon: 'calendar', label: '查询图书馆活动', progress: '正在查找近期活动' },
  list_reading_activities: {
    icon: 'newspaper',
    label: '检索阅读活动档案',
    progress: '正在查找阅读活动文章',
  },
}

/** 取某个工具的展示元数据；未登记的工具有兜底，不会渲染成空白。 */
export function toolMeta(toolName) {
  return (
    TOOL_META[toolName] || {
      icon: 'loader',
      label: '查询相关资料',
      progress: '正在查询相关资料',
    }
  )
}
