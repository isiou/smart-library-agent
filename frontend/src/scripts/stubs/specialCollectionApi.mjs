// SSR 渲染用的 API 打桩

/** 列出Types信息 */
export async function listTypes() {
  return [
    { value: 'hongshu', label: '红树学人档案' },
    { value: 'minnan', label: '闽南地方文献' },
    { value: 'language', label: '语言文化资料' },
  ]
}

/**
 * 检索条目信息
 *
 * @returns 处理结果
 */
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

/** semantic检索信息 */
export async function semanticSearch() {
  return { items: [] }
}

/** 获取条目信息 */
export async function getItem() {
  return { id: 1, title: '厦门市', content: '名称：厦门市' }
}

/** 创建条目信息 */
export async function createItem(body = {}) {
  return { id: 1, title: body.title || '新建条目' }
}

/** 更新条目信息 */
export async function updateItem(id, body = {}) {
  return { id, title: body.title || '厦门市' }
}

/** 更新条目状态 */
export async function updateItemStatus(id, status = 'active') {
  return { id, status }
}

/** 获取EntitySuggestions信息 */
export async function getEntitySuggestions() {
  return []
}

/** 列出EntityAliases信息 */
export async function listEntityAliases() {
  return []
}

/** 创建EntityAlias信息 */
export async function createEntityAlias(body = {}) {
  return {
    id: 1,
    alias: body.alias || '别名',
    canonical: body.canonical || '规范名',
    kind: null,
    note: null,
  }
}

/** 删除EntityAlias信息 */
export async function deleteEntityAlias() {
  return { deleted: true }
}

/** 删除条目信息 */
export async function deleteItem() {
  return null
}

// 这里必须返回非空的图数据，否则测不到 GraphCanvas 那一段分支
/**
 * 获取图谱信息
 *
 * @returns 处理结果
 */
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

/** 获取图谱Stats信息 */
export async function getGraphStats() {
  return {
    items: 2,
    triples: 3,
    by_type: [],
    by_predicate: [{ predicate: '位于', count: 2 }],
    top_subjects: [{ name: '厦门市', count: 2 }],
  }
}

/**
 * 获取ScholarProfile信息
 *
 * @returns 处理结果
 */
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

/** 获取条目Triples信息 */
export async function getItemTriples() {
  return []
}

/** 提取条目信息 */
export async function extractItem() {
  return { triples: 0 }
}

/** rebuild图谱信息 */
export async function rebuildGraph() {
  return null
}

/** reindexSpecial信息 */
export async function reindexSpecial() {
  return { indexed: 0, failed: 0 }
}

/** 列出Exhibitions信息 */
export async function listExhibitions() {
  return []
}

/** 获取Exhibition信息 */
export async function getExhibition() {
  return null
}

/** 创建Exhibition信息 */
export async function createExhibition() {
  return null
}

/** 更新Exhibition信息 */
export async function updateExhibition(id, body = {}) {
  return { id, ...body }
}

/** 更新Exhibition状态 */
export async function updateExhibitionStatus(id, status = 'draft') {
  return { id, status }
}

/** 删除Exhibition信息 */
export async function deleteExhibition() {
  return null
}
