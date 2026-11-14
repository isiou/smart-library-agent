/**
 * 自定义记忆的类型元数据：值是后端 `MemoryKind` 的枚举值，标签只在展示层使用。
 */
export const MEMORY_KINDS = [
  { value: 'fact', label: '事实', hint: '关于你的稳定信息，例如专业方向、在做的项目' },
  { value: 'preference', label: '偏好', hint: '阅读主题、作者、体裁或风格上的偏好' },
  { value: 'goal', label: '目标', hint: '近期想完成的学习或阅读目标' },
  { value: 'dislike', label: '不喜欢', hint: '不希望被推荐的内容或表达方式' },
]

export const MEMORY_KIND_MAP = Object.fromEntries(MEMORY_KINDS.map((item) => [item.value, item]))

/** 记忆类型的中文标签；未知类型原样返回。 */
export function memoryKindLabel(kind) {
  return MEMORY_KIND_MAP[kind]?.label || kind || '记忆'
}
