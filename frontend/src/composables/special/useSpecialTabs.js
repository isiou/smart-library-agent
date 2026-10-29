/**
 * 特藏页的展区状态与 URL 同步：`?tab=` 深链、图谱聚焦参数与抽展条目参数。
 *
 * 展区内容的加载由调用方的 `enterTab` 负责，本模块只管「当前在哪一区」以及
 * 地址栏与状态的一致性。
 */
import { ref, watch } from 'vue'

const TAB_NAMES = ['items', 'manage', 'graph', 'curation']

/**
 * 展区状态与地址栏同步。
 *
 * `enterTab` 在切换展区后触发数据加载；`onItemChange` 接收 URL 里的抽展 id。
 * 两者在 setup 期间不会被调用，因此可以在调用本模块之后再定义。
 */
export function useSpecialTabs({ route, router, auth, enterTab, onItemChange }) {
  /** 展厅可以深链：/special?tab=graph、?tab=curation，刷新与分享都回到同一展区。 */
  function tabFromQuery() {
    const value = String(route?.query?.tab || '')
    if (value === 'manage' && !auth.isAdmin) return 'items'
    return TAB_NAMES.includes(value) ? value : 'items'
  }

  const tab = ref(tabFromQuery())

  /** 切展区时同步 URL；深链与刷新都回到同一个展区。 */
  function syncTab(name, { dropItem = false } = {}) {
    tab.value = name
    if (!router || !route) return
    const query = { ...(route.query || {}), tab: name }
    if (dropItem) delete query.item
    const sameTab = route?.query?.tab === name
    const itemDropped = !dropItem || !route?.query?.item
    if (sameTab && itemDropped) return
    router.replace({ query })
  }

  /** 图谱聚焦也进 URL：刷新、分享与浏览器后退才能复原同一个实体/关键词。 */
  function syncGraphScope({ subject = '', keyword = '' } = {}) {
    if (!router || !route) return
    const query = { ...(route.query || {}), tab: 'graph' }
    if (subject) query.subject = subject
    else delete query.subject
    if (keyword) query.keyword = keyword
    else delete query.keyword
    router.replace({ query })
  }

  /** 抽展与 URL 同步：链接可分享，刷新与浏览器前进后退都能回到同一条档案。 */
  function syncItemQuery(id, { push = false } = {}) {
    if (!router || !route) return
    const current = String(route.query?.item || '')
    const next = id ? String(id) : ''
    if (current === next) return
    const query = { ...(route.query || {}) }
    if (next) query.item = next
    else delete query.item
    if (push) router.push({ query })
    else router.replace({ query })
  }

  function openTab(name) {
    syncTab(name)
    enterTab(name)
  }

  watch(
    () => route?.query?.tab,
    (value) => {
      // 离开 /special 时 query 会被清空；不能把“没有 tab”当成切回 items，
      // 否则组件已卸载但还会多打一次列表请求。
      if (!value) return
      const next = String(value)
      if (!TAB_NAMES.includes(next)) return
      if (next === 'manage' && !auth.isAdmin) return
      if (next === tab.value) return
      tab.value = next
      enterTab(next)
    },
  )

  // 浏览器前进/后退与分享链接都只改 URL，抽展必须跟着 URL 开合。
  watch(
    () => route?.query?.item,
    (value) => {
      const target = Number(value)
      const next = Number.isFinite(target) && target > 0 ? target : null
      onItemChange(next)
    },
  )

  return { tab, syncTab, openTab, syncGraphScope, syncItemQuery }
}
