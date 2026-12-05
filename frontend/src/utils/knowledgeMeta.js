/** 知识库分类与来源的唯一前端取值 */
export const KNOWLEDGE_CATEGORIES = ['通用资料', '常见问题', '图书馆公告', '规章制度']

export const KNOWLEDGE_SOURCES = ['手动录入', 'PDF 文档导入', '公众号文章导入', '图书馆官网']

/** 表单控件需要 `{ value, label }`；值与显示文字相同 */
export const KNOWLEDGE_CATEGORY_OPTIONS = KNOWLEDGE_CATEGORIES.map((value) => ({
  value,
  label: value,
}))
