// SSR 渲染用的 API 打桩。
//
// 为什么要打桩：`SpecialCollectionView` 的图谱区域有一段 `v-if / v-else` 分支，
// **只有「有数据」时才会走到 GraphCanvas**。不给数据的话那个分支根本不执行，
// 于是「有数据却一片空白」这类 bug 完全测不出来 —— 而它真的发生过：
// entry 那一块插进 v-if 和 v-else 之间，把 GraphCanvas 的 v-else 偷走了，
// 结果有数据时画布被隐藏、没数据时反而渲染。
//
// **导出面必须与 `src/api/specialCollection.js` 一致。** `verify_components_render.mjs`
// 把整个模块别名到这里，所以这里少一个导出，检查就覆盖不到「视图调用了不存在的接口」
// 这一类问题（曾经这里导出着真实模块没有的 `reindexVectors`，而真实的
// `reindexSpecial` 一个都没有 —— 检查全绿，测的却是一个假接口）。改动真实模块时同步这里。

export async function listTypes() {
  return [
    { value: 'hongshu', label: '红树学人档案' },
    { value: 'minnan', label: '闽南地方文献' },
    { value: 'language', label: '语言文化资料' },
  ]
}

export async function searchItems() {
  return {
    total: 2,
    items: [
      {
        id: 1,
        title: '厦门市',
        collection_type: 'minnan',
        collection_type_label: '闽南地方文献',
        creator: '福建省',
        era: null,
        carrier: '地方文献',
        description: '位于福建省。中國福建省的副省級市',
        content: '名称：厦门市',
        triple_count: 3,
        is_vectorized: false,
      },
      {
        id: 10417,
        title: 'Lin, Feifei',
        collection_type: 'hongshu',
        collection_type_label: '红树学人档案',
        creator: 'Lin, Feifei',
        era: '2020',
        carrier: '论文',
        description: '共 5 篇论文；发表年份 2020；主要单位：Xiamen Univ',
        content: 'A study | Plos One | 2020',
        triple_count: 20,
        is_vectorized: true,
      },
    ],
  }
}

export async function semanticSearch() {
  return { items: [] }
}

export async function getItem() {
  return { id: 1, title: '厦门市', content: '名称：厦门市' }
}

export async function createItem(body = {}) {
  return { id: 1, title: body.title || '新建条目' }
}

export async function updateItem(id, body = {}) {
  return { id, title: body.title || '厦门市' }
}

export async function deleteItem() {
  return null
}

// 这里必须返回**非空**的图数据，否则测不到 GraphCanvas 那一段分支
export async function getGraph() {
  return {
    triple_count: 3,
    nodes: [
      { id: 'place:厦门市', kind: 'place', label: '厦门市', degree: 2 },
      { id: 'place:福建省', kind: 'place', label: '福建省', degree: 1 },
      { id: 'place:鼓浪屿', kind: 'place', label: '鼓浪屿', degree: 1 },
    ],
    edges: [
      { source: 'place:厦门市', target: 'place:福建省', label: '位于', evidence: 'P131', item_id: 1 },
      { source: 'place:鼓浪屿', target: 'place:厦门市', label: '位于', evidence: 'P131', item_id: 1 },
    ],
  }
}

export async function getGraphStats() {
  return {
    items: 2,
    triples: 3,
    by_type: [],
    by_predicate: [{ predicate: '位于', count: 2 }],
    top_subjects: [{ name: '厦门市', count: 2 }],
  }
}

export async function getScholarProfile() {
  return {
    item_id: 1,
    title: 'Lin, Feifei',
    paper_count: 1,
    papers: [{ title: 'A study', venue: 'Plos One', year: '2020' }],
    venues: [{ name: 'Plos One', count: 1 }],
    orgs: [],
    peers: [],
    relations: [],
    year_distribution: [{ name: '2020', count: 1 }],
    year_min: '2020',
    year_max: '2020',
  }
}

export async function getItemTriples() {
  return []
}

export async function extractItem() {
  return { triples: 0 }
}

export async function rebuildGraph() {
  return null
}

export async function reindexSpecial() {
  return { indexed: 0, failed: 0 }
}

export async function listExhibitions() {
  return []
}

export async function getExhibition() {
  return null
}

export async function createExhibition() {
  return null
}
