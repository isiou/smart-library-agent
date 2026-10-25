// 馆藏检索 URL 映射的纯函数守卫。
// 这些函数决定「进页面要不要查数据」，错了不报错，只是首页悄悄查一屏数据。
import assert from 'node:assert/strict'

import { buildSearchQuery, hasSearchQuery, readSearchQuery } from '../src/utils/bookSearchQuery.js'

assert.equal(hasSearchQuery({}), false)
assert.equal(hasSearchQuery({ login: '1' }), false, '非检索参数不能触发查询')
assert.equal(hasSearchQuery({ q: '三体' }), true)
assert.equal(hasSearchQuery({ category: 'I 文学' }), true)
assert.equal(hasSearchQuery({ page: '2' }), true)
assert.equal(hasSearchQuery({ field: 'title' }), false, '只切换检索字段不触发查询')

assert.deepEqual(buildSearchQuery({ q: '', category: '', page: 1 }), {})
assert.deepEqual(
  buildSearchQuery({ q: '', category: '', page: 1, browse: true }),
  { page: '1' },
  '浏览全部第 1 页也要留在结果层',
)
assert.deepEqual(buildSearchQuery({ q: '', category: '', page: 2 }), { page: '2' })
assert.deepEqual(buildSearchQuery({ q: '三体', page: 3 }), { q: '三体', page: '3' })
assert.deepEqual(buildSearchQuery({ q: ' 三体 ', category: '', page: 1 }), { q: '三体' })
assert.deepEqual(
  buildSearchQuery({ q: '三体', field: 'title', page: 1 }),
  { q: '三体', field: 'title' },
  '在线检索字段要进入 URL',
)
assert.deepEqual(buildSearchQuery({ q: '三体', field: 'any', page: 1 }), { q: '三体' }, '默认字段不写进 URL')

assert.deepEqual(readSearchQuery({ q: '三体', page: '2' }), {
  q: '三体',
  field: 'any',
  category: '',
  page: 2,
})
assert.deepEqual(readSearchQuery({ q: '三体', field: 'isbn' }), {
  q: '三体',
  field: 'isbn',
  category: '',
  page: 1,
})
assert.deepEqual(readSearchQuery({ page: '0' }), {
  q: '',
  field: 'any',
  category: '',
  page: 1,
})

console.log('[OK] 馆藏检索 URL 映射（首页 / 浏览 / 翻页 / 非检索参数）')
