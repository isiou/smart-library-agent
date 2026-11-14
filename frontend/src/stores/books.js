/**
 * 图书检索页的状态：结果、分页、分类与数据源。
 *
 * db 模式走 `GET /books`，online 模式走 `GET /catalog`（均为主入口，`/search` 是兼容别名）。
 * 单册详情由视图按需直取（本地 `/books/{id}` 或在线 `/catalog/books/{marc_no}`），
 * 不在 store 里长期保存 —— 详情抽屉一次一取，没有跨页复用的需求。
 */
import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import * as booksApi from '../api/books'
import * as catalogApi from '../api/catalog'
import { extractErrorMessage } from '../api/client'

export const useBookStore = defineStore('books', () => {
  const results = ref([])
  const total = ref(0)
  const loading = ref(false)
  const error = ref(null)
  // 数据源由后端 BOOK_DATA_SOURCE 决定；db 走本地接口，online 走 /catalog。
  const config = ref(null)
  const source = ref('db')
  const configLoaded = ref(false)
  const configError = ref('')
  const isOnline = computed(() => source.value === 'online')
  // 真实馆藏分类，由 GET /books/categories 提供。空数组 = 尚未加载。
  const categories = ref([])
  // 分类失败与检索失败分开：分类只影响下拉框，不该把已成功的搜索结果顶掉。
  const categoriesError = ref('')

  async function loadConfig() {
    if (configLoaded.value) return config.value
    try {
      config.value = await catalogApi.getCatalogConfig()
      // 能力协商以后端的 `online` 布尔为准（/catalog/config 在 db 模式同样返回）；
      // `source` 仍保留，供需要显示「在线/本地馆藏目录」文案的场景使用。
      source.value = config.value.online ? 'online' : 'db'
      configError.value = ''
      // 只有成功才记住：一次瞬时失败若也置真，整个会话都会错误地走 db 分支。
      configLoaded.value = true
    } catch (e) {
      // 配置不可用时退回本地接口；页面仍要能检索，错误只影响模式提示。
      source.value = 'db'
      configError.value = extractErrorMessage(e, '读取馆藏数据源失败')
    }
    return config.value
  }

  async function loadCategories() {
    if (isOnline.value || categories.value.length) return
    try {
      categories.value = await booksApi.listCategories()
      categoriesError.value = ''
    } catch (e) {
      categoriesError.value = extractErrorMessage(e)
    }
  }

  // 请求序号：只有最后一次发出的搜索允许写结果。连续改关键词或翻页时，
  // 先发的那次可能后到，慢响应会把新结果覆盖成旧条件的列表 —— 页面看着
  // 「搜索结果就这几个」，而它对应的是上一次已经改掉的输入框。
  let searchSeq = 0

  async function search(params = {}) {
    const ticket = ++searchSeq
    loading.value = true
    error.value = null
    try {
      // db 模式后端不收 field，显式剔除避免字段选择器放开后静默失效
      const { field, ...dbParams } = params
      const data = isOnline.value
        ? await catalogApi.searchCatalog({
            q: params.q || '',
            field: params.field || 'any',
            page: params.page || 1,
            size: params.size || 20,
            sort: params.sort || 'relevance',
            order: params.order || 'desc',
          })
        : await booksApi.searchBooks(dbParams)
      if (ticket !== searchSeq) return
      results.value = data.items
      total.value = data.total
    } catch (e) {
      if (ticket !== searchSeq) return
      error.value = extractErrorMessage(e)
    } finally {
      if (ticket === searchSeq) loading.value = false
    }
  }

  return {
    results,
    total,
    loading,
    error,
    config,
    configError,
    isOnline,
    categories,
    categoriesError,
    search,
    loadConfig,
    loadCategories,
  }
})
