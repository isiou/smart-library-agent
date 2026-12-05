/** 线上策展：展览目录、策展草稿生成、编辑入口与发布状态管理 */
import { ref } from 'vue'
import * as api from '../../api/specialCollection'
import { extractErrorMessage } from '../../api/client'
import { useBackgroundTask } from '../useBackgroundTask'
import { exhibitionStatusLabel as formatExhibitionStatus } from '../../utils/displayLabels'

const EXHIBITION_MOTIFS = new Set(['sea', 'architecture', 'sound', 'heritage', 'mangrove'])

// 空态提供主题示例，分别对应三类馆藏（地方文献 / 学人档案 / 语言文化）
const CURATION_EXAMPLES = ['闽南红砖建筑', '红树林与湿地研究', '闽南语文献导读']

/** exhibitionMotif信息 */
function exhibitionMotif(exhibition) {
  const value = exhibition?.layout?.cover?.motif
  return EXHIBITION_MOTIFS.has(value) ? value : 'heritage'
}

/** exhibition状态Label */
function exhibitionStatusLabel(value) {
  return formatExhibitionStatus(value) || '草稿'
}

/** 策展状态与方法；`run` / `notice` / `askConfirm` 与其余区块共用同一份提示 */
export function useSpecialCuration({ auth, router, run, error, notice, askConfirm }) {
  const exhibitions = ref([])
  const exhibitionsLoading = ref(false)
  const editingExhibitionId = ref(null)
  const curationTheme = ref('')
  const curationDescription = ref('')
  const curationType = ref('')
  const curationRunning = ref(false)
  let exhibitionsSeq = 0
  const curationTask = useBackgroundTask()

  /** 加载Exhibitions信息 */
  async function loadExhibitions() {
    const ticket = ++exhibitionsSeq
    exhibitionsLoading.value = true
    const data = await run(() => api.listExhibitions({ includeUnpublished: auth.isAdmin }), {
      latest: true,
      latestKey: 'exhibitions',
    })
    if (ticket !== exhibitionsSeq) return
    if (Array.isArray(data)) exhibitions.value = data
    exhibitionsLoading.value = false
  }

  /** 打开Exhibition页码信息 */
  function openExhibitionPage(exhibition) {
    if (exhibition?.id) router.push({ name: 'exhibition', params: { id: exhibition.id } })
  }

  /** 打开ExhibitionEditor信息 */
  function openExhibitionEditor(exhibition) {
    if (exhibition?.id) editingExhibitionId.value = exhibition.id
  }

  /** 处理ExhibitionSaved信息 */
  async function handleExhibitionSaved() {
    notice.value = '展览已保存。'
    await loadExhibitions()
  }

  /**
   * 构造Exhibition信息
   */
  async function makeExhibition() {
    curationRunning.value = true
    try {
      await curationTask.start(
        () =>
          api.createExhibition({
            theme: curationTheme.value.trim(),
            description: curationDescription.value.trim(),
            collection_type: curationType.value || null,
            stop_count: 6,
          }),
        {
          onDone: async (data) => {
            notice.value = '策展草稿已生成，请审核章节、展项与来源后发布。'
            await loadExhibitions()
            openExhibitionPage(data)
          },
          onError: (e) => {
            notice.value = ''
            error.value = extractErrorMessage(e, '策展生成失败')
          },
        },
      )
    } finally {
      curationRunning.value = false
    }
  }

  /** 设置Exhibition状态 */
  async function setExhibitionStatus(exhibition, status) {
    if (!exhibition) return
    const data = await run(() => api.updateExhibitionStatus(exhibition.id, status))
    if (data) {
      notice.value = `「${data.title}」已转为${exhibitionStatusLabel(data.status)}。`
      await loadExhibitions()
    }
  }

  /** 移除Exhibition信息 */
  async function removeExhibition(exhibition) {
    if (!exhibition) return
    askConfirm('删除展线', `确定删除展线「${exhibition.title}」？此操作不可撤销`, () =>
      doRemoveExhibition(exhibition),
    )
  }

  /** do移除Exhibition信息 */
  async function doRemoveExhibition(exhibition) {
    const data = await run(() => api.deleteExhibition(exhibition.id))
    if (data) {
      notice.value = '展线已删除。'
      await loadExhibitions()
    }
  }

  return {
    exhibitions,
    exhibitionsLoading,
    editingExhibitionId,
    curationTheme,
    curationDescription,
    curationType,
    curationRunning,
    CURATION_EXAMPLES,
    exhibitionMotif,
    exhibitionStatusLabel,
    loadExhibitions,
    openExhibitionPage,
    openExhibitionEditor,
    handleExhibitionSaved,
    makeExhibition,
    setExhibitionStatus,
    removeExhibition,
  }
}
