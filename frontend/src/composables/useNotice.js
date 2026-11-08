/**
 * 全局轻提示的唯一状态源。
 *
 * 之前成功/失败反馈散在各页面：有 4s 自动消失的横幅、有只能点整条关闭的、
 * 也有完全没有提示的。`--z-toast` 早早定义了却没有实现，NMessageProvider
 * 挂上后也一直没被调用。这里不引入新依赖，用一个模块级队列统一收口，
 * 由 components/common/NoticeHost.vue 单点渲染。
 *
 * 用法：import { notify } from '../composables/useNotice'
 *       notify('已保存', 'success')
 *       notify('保存失败，请重试', 'error', { duration: 0 })  // 0 表示不自动消失
 *
 * 例外：SpecialCollectionView 的 `notice` 是图谱 tab 的持久行内状态
 * （由 useSpecialGraph / useSpecialCuration 写入、长期显示在页面上），
 * 不是一次性通知，不走本收口。
 */
import { ref } from 'vue'

const items = ref([])
let seq = 0

/**
 * @param {string} message 给用户看的一句话，不含技术细节
 * @param {'success'|'error'|'warning'|'info'} [type='success']
 * @param {{ duration?: number }} [options] duration 为 0 时保持显示直到手动关闭
 * @returns {number} 提示 id
 */
export function notify(message, type = 'success', { duration = 4000 } = {}) {
  if (!message) return 0
  const id = ++seq
  // 同一次操作重复提示时只保留最新一条，避免堆叠成一片。
  items.value = [...items.value.filter((item) => item.message !== message), { id, message, type }]
  if (duration > 0 && typeof window !== 'undefined') {
    window.setTimeout(() => dismiss(id), duration)
  }
  return id
}

export function dismiss(id) {
  items.value = items.value.filter((item) => item.id !== id)
}

export function useNotice() {
  return { items, notify, dismiss }
}
