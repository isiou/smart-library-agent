// SSR 渲染用的管理端 API 打桩

/** 获取管理员Stats信息 */
export async function getAdminStats() {
  return {
    total_books: 2,
    total_regulations: 1,
    total_knowledge: 3,
    active_borrowing: 1,
    total_sessions: 1,
    total_users: 2,
  }
}

/**
 * 列出管理员图书信息
 *
 * @returns 处理结果
 */
export async function listAdminBooks({ page = 1 } = {}) {
  return {
    total: 1,
    page,
    items: [
      {
        id: 1,
        title: '三体',
        author: '刘慈欣',
        category: '科幻',
        status: 'available',
        isbn: null,
        marc_no: 'M000000001',
        call_no: 'I247.5/1',
        publisher: '重庆出版社',
        location_id: null,
      },
    ],
  }
}

/** 创建图书信息 */
export async function createBook(payload = {}) {
  return { id: 1, title: payload.title || '新书' }
}

/** 更新图书信息 */
export async function updateBook(id, payload = {}) {
  return { id, title: payload.title || '更新书' }
}

/** 删除图书信息 */
export async function deleteBook() {
  return { deleted: true }
}

/**
 * 列出管理员用户信息
 *
 * @returns 处理结果
 */
export async function listAdminUsers({ page = 1 } = {}) {
  return {
    total: 1,
    page,
    items: [
      {
        id: 1,
        username: 'admin',
        full_name: '管理员',
        role: 'admin',
        department: null,
        major: null,
        grade: null,
      },
    ],
  }
}

/** 创建用户信息 */
export async function createUser(payload = {}) {
  return { id: 1, username: payload.username || 'newuser' }
}

/** 更新用户信息 */
export async function updateUser(id, payload = {}) {
  return { id, full_name: payload.full_name || null }
}

/** 重置用户Password信息 */
export async function resetUserPassword(id) {
  return { id }
}

// 索引任务快照的字段与后端 `_job_view` 一致（含 started_at，供耗时展示换算）
/**
 * 获取索引状态
 *
 * @returns 处理结果
 */
export async function getIndexStatus() {
  return {
    collections: [
      {
        key: 'knowledge_entries',
        label: '知识库',
        description: '知识条目向量索引',
        total: 3,
        indexed: 3,
        unindexed: 0,
        indexable: 3,
        empty_entries: 0,
        public: 3,
        public_indexed: 3,
        archived: 0,
        vector_count: 3,
        vector_entries: 3,
        orphan_vectors: 0,
        orphan_entry_sample: [],
        missing_entries: 0,
        missing_entry_sample: [],
        public_vectors: 3,
        archived_vectors: 0,
        health: 'healthy',
        health_label: '健康',
        note: '',
        error: null,
      },
      {
        key: 'regulations',
        label: '规章制度',
        description: '规章制度向量索引',
        total: 1,
        indexed: 1,
        unindexed: 0,
        indexable: 1,
        empty_entries: 0,
        public: 1,
        public_indexed: 1,
        archived: 0,
        vector_count: 1,
        vector_entries: 1,
        orphan_vectors: 0,
        orphan_entry_sample: [],
        missing_entries: 0,
        missing_entry_sample: [],
        public_vectors: 1,
        archived_vectors: 0,
        health: 'healthy',
        health_label: '健康',
        note: '',
        error: null,
      },
      {
        key: 'special_collections',
        label: '特藏数字人文',
        description: '特藏条目向量索引（含归档）',
        total: 3,
        indexed: 2,
        unindexed: 1,
        indexable: 2,
        empty_entries: 0,
        public: 2,
        public_indexed: 2,
        archived: 1,
        vector_count: 2,
        vector_entries: 2,
        orphan_vectors: 0,
        orphan_entry_sample: [],
        missing_entries: 0,
        missing_entry_sample: [],
        public_vectors: 2,
        archived_vectors: 1,
        health: 'incomplete',
        health_label: '未全部索引',
        note: '',
        error: null,
      },
    ],
    summary: {
      total: 7,
      indexed: 6,
      unindexed: 1,
      vectors: 6,
      orphan_vectors: 0,
      missing_entries: 0,
    },
    active_job: null,
    last_job: null,
    generated_at: '2026-11-07T09:00:00+08:00',
  }
}

/** rebuild索引信息 */
export async function rebuildIndex() {
  return indexJobSnapshot()
}

/** rebuildIndexes信息 */
export async function rebuildAllIndexes() {
  return indexJobSnapshot()
}

/** 获取索引Job信息 */
export async function getIndexJob(jobId) {
  return { ...indexJobSnapshot(), id: jobId }
}

/**
 * 索引JobSnapshot信息
 *
 * @returns 处理结果
 */
function indexJobSnapshot() {
  return {
    id: 'job-1',
    status: 'running',
    action: 'rebuild',
    collections: ['knowledge_entries'],
    purge: false,
    total: 3,
    done: 1,
    current: '知识条目 1/3',
    phase: '重建索引',
    started_at: '2026-11-07T09:00:00+08:00',
    finished_at: null,
    results: [],
    error: null,
    purged_vectors: 0,
  }
}

/** 清理OrphanVectors信息 */
export async function cleanOrphanVectors() {
  return { deleted: 0, collections: [], generated_at: '2026-11-07T09:00:00+08:00' }
}

/**
 * 列出管理员Borrowing信息
 *
 * @returns 处理结果
 */
export async function listAdminBorrowing({ page = 1 } = {}) {
  return {
    total: 1,
    page,
    items: [
      {
        id: 1,
        user_name: '读者甲',
        book_title: '三体',
        borrowed_at: '2026-11-01T10:00:00+08:00',
        due_date: '2026-11-15',
        status: 'borrowed',
      },
    ],
  }
}

/** returnBorrowing信息 */
export async function returnBorrowing(id) {
  return { id, status: 'returned' }
}
