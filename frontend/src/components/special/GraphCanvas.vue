<script setup>
/**
 * 知识图谱画布（AntV G6 v5）。
 *
 * 数据整形在 `utils/graphModel.js`，布局与尺度在 `utils/graphLayout.js`。
 * 本组件只负责把数据交给 G6、绑定交互，并把选中的节点/边同步到侧栏。
 *
 * 交互约定不能变：
 * - 点节点不在本地做 1 跳过滤，而是 emit 给父组件回后端重查该实体的完整关系；
 * - 点连线展示原文摘录，这是「关系不是编出来的」的落点；
 * - 标签按关联度分级显示，悬停时补全全名；
 * - 聚焦节点固定在布局中心，关键词锚点不会被节点预算挤掉。
 */
import { CanvasEvent, EdgeEvent, Graph, NodeEvent } from '@antv/g6'
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'

import AppIcon from '../common/AppIcon.vue'
import {
  BUDGET_CHOICES,
  DEFAULT_BUDGET,
  TYPE_COLORS,
  TYPE_LABELS,
  colorOf,
  focusActionForNode,
  kindOf,
  labelBudget,
  labelOf,
  pickLabelled,
  relationsForNode,
  selectSubgraph,
  shortLabel,
  showEdgeLabels,
} from '../../utils/graphModel.js'
import {
  GRAPH_CANVAS,
  MAX_FIT_ZOOM,
  createEdgeOptions,
  createNodeOptions,
  nodeSizeOf,
  pickGraphLayout,
} from '../../utils/graphLayout.js'

const props = defineProps({
  nodes: { type: Array, default: () => [] },
  edges: { type: Array, default: () => [] },
  /** 外部请求聚焦某个节点（例如从详情里点「在图谱中聚焦」）。 */
  focusNodeId: { type: String, default: '' },
  /** 不参与 1 跳聚焦、但必须保留在预算内并显示标签的节点（关键词锚点）。 */
  pinNodeId: { type: String, default: '' },
  /** 后端已按关系边上限截断，界面必须说明当前不是全部关系。 */
  truncated: { type: Boolean, default: false },
})

const emit = defineEmits(['select-node', 'focus-entity', 'focus-keyword', 'reset-focus'])

const container = ref(null)
const graph = shallowRef(null)
const focusedId = ref('')
const selectedNodeId = ref('')
const selectedEdge = ref(null)
const nodeBudget = ref(DEFAULT_BUDGET)
const renderError = ref('')
/** 实体聚焦与关键词聚焦都是「有范围的视图」，都需要画布内的返回入口。 */
const hasFocusScope = computed(() => Boolean(focusedId.value || props.pinNodeId))

// 数据整形

/**
 * `focusedId` 指向具体节点 id，但它不会随数据一起更新。
 * 判据是「这个 id 还在不在数据里」，而不是「数据是否变了」——
 * 后者会在每次 props 引用变化时误清用户刚设的聚焦。
 */
watch([() => props.nodes, () => props.edges], ([nodes]) => {
  if (focusedId.value && !nodes.some((node) => node.id === focusedId.value)) {
    focusedId.value = ''
  }
  selectedEdge.value = null
  if (selectedNodeId.value && !nodes.some((node) => node.id === selectedNodeId.value)) {
    selectedNodeId.value = ''
  }
})

watch(
  () => [props.focusNodeId, props.pinNodeId],
  ([focusId, pinId]) => {
    focusedId.value = focusId || ''
    // 聚焦后画布上的名字可能很小；把锚点选中，右侧面板直接列出它的全部关系，
    // 读者不必靠画布猜每条线是什么。
    const anchor = focusId || pinId
    if (anchor) {
      selectedNodeId.value = anchor
      selectedEdge.value = null
    }
  },
  { immediate: true },
)

const subgraph = computed(() =>
  selectSubgraph(props.nodes, props.edges, {
    budget: nodeBudget.value,
    focusedId: focusedId.value,
    pinId: props.pinNodeId,
  }),
)

const focusMode = computed(() => Boolean(focusedId.value || props.pinNodeId))

const labelled = computed(() =>
  pickLabelled(subgraph.value.nodes, subgraph.value.edges, {
    degrees: subgraph.value.degrees,
    focusedId: focusedId.value,
    pinId: props.pinNodeId,
    // 聚焦视图与 12 个节点以内的小图全标；大图才收敛，避免标签叠成一团。
    maxLabels: labelBudget(subgraph.value.nodes.length, { focusMode: focusMode.value }),
  }),
)

/** 聚焦自我网络与小图直接标出关系名；大图只在悬停/选中时显示。 */
const edgeLabelsVisible = computed(() =>
  showEdgeLabels(subgraph.value.edges.length, { focusMode: focusMode.value }),
)

/** 外部要求聚焦的实体根本不在这份数据里 —— 界面要说明原因，不能给一片空白。 */
const focusMissing = computed(
  () => Boolean(props.focusNodeId) && !props.nodes.some((node) => node.id === props.focusNodeId),
)

const legendKinds = computed(() => {
  const present = new Set(subgraph.value.nodes.map((node) => kindOf(node.id)))
  return Object.keys(TYPE_COLORS)
    .filter((kind) => present.has(kind))
    .map((kind) => ({ kind, label: TYPE_LABELS[kind] || kind, color: TYPE_COLORS[kind] }))
})

// 渲染

let resizeObserver = null
let renderChain = Promise.resolve()
let renderSeq = 0
let themeQuery = null
let onThemeChange = null
let disposed = false
/** 当前通过 selected 状态高亮的元素，数据重绘后要能清掉。 */
let selectedStateIds = []

function readTheme(el) {
  if (typeof document === 'undefined') {
    return {
      label: '#1f2937',
      muted: '#6b6153',
      surface: '#ffffff',
      line: '#d8cbb4',
      accent: '#9b2c22',
    }
  }
  // 特藏展厅的暖纸变量定义在 `.special-view` 上；挂载后再从容器读，才能拿到继承值。
  const style = getComputedStyle(el || document.documentElement)
  const read = (name, fallback) => style.getPropertyValue(name).trim() || fallback
  return {
    label: read('--dh-ink', read('--color-text', '#1f2937')),
    muted: read('--dh-ink-soft', read('--color-text-muted', '#6b6153')),
    surface: read('--dh-surface', read('--color-surface', '#ffffff')),
    line: read('--dh-line', read('--color-border', '#d8cbb4')),
    accent: read('--dh-accent', read('--color-primary-text', '#9b2c22')),
  }
}

let theme = readTheme()

function buildData() {
  const { nodes, edges, degrees } = subgraph.value
  const fullLabel = new Map(nodes.map((node) => [node.id, node.label || labelOf(node.id)]))

  return {
    nodes: nodes.map((node) => {
      const degree = degrees[node.id] || 0
      const kind = kindOf(node.id)
      const full = node.label || labelOf(node.id)
      return {
        id: node.id,
        data: {
          label: shortLabel(full, 22),
          full,
          kind,
          degree,
          color: colorOf(kind),
          size: nodeSizeOf(degree),
          // 常驻标签只给一部分节点；其余悬停、选中或聚焦时才显示全名。
          showLabel: labelled.value.has(node.id) || node.id === focusedId.value,
        },
        states: node.id === focusedId.value ? ['focused'] : [],
      }
    }),
    edges: edges.map((edge, index) => ({
      id: `e${index + 1}`,
      source: edge.source,
      target: edge.target,
      data: {
        label: edge.label || '关联',
        // 画布上的边标签只留短名；完整谓词在侧栏与悬停/选中时显示。
        shortLabel: shortLabel(edge.label || '关联', 8),
        evidence: edge.source_span || edge.evidence || '',
        evidences: edge.evidences || [],
        count: edge.count || 1,
        itemIds: edge.item_ids || (edge.item_id != null ? [edge.item_id] : []),
        itemId: edge.item_id ?? null,
        sourceLabel: fullLabel.get(edge.source) || labelOf(edge.source),
        targetLabel: fullLabel.get(edge.target) || labelOf(edge.target),
        showLabel: edgeLabelsVisible.value,
        emphasis: focusMode.value,
      },
    })),
  }
}

function layoutOptions() {
  const width = container.value?.clientWidth || GRAPH_CANVAS.width
  const height = container.value?.clientHeight || GRAPH_CANVAS.height
  // 聚焦视图的尺寸自适应需要节点尺寸与度数（与 verify_graph_render 同一份推导）
  const focusNodes = subgraph.value.nodes.map((node) => ({
    id: node.id,
    data: {
      size: nodeSizeOf(subgraph.value.degrees[node.id] || 0),
      degree: subgraph.value.degrees[node.id] || 0,
    },
  }))
  return pickGraphLayout(subgraph.value.nodes.length, Boolean(focusedId.value), {
    focusedId: focusedId.value,
    width,
    height,
    focusNodes,
  })
}

/** 视图收进内容，但限制放大倍率；缩放后相机位置不变，内容仍然居中。 */
async function fitCapped() {
  const instance = graph.value
  if (!instance) return
  await instance.fitView({ when: 'always', direction: 'both' })
  if (instance.getZoom() > MAX_FIT_ZOOM) {
    await instance.zoomTo(MAX_FIT_ZOOM)
  }
}

async function renderOnce() {
  const instance = graph.value
  if (!instance) return
  const seq = ++renderSeq
  renderError.value = ''
  try {
    // 旧 id 在 setData 后就不存在了；先清记录，避免布局/渲染窗口内
    // 鼠标事件仍拿旧 id 去查 G6 状态并抛错。
    hoverStateIds = []
    selectedStateIds = []
    instance.setData(buildData())
    instance.setLayout(layoutOptions())
    await instance.render()
    if (seq !== renderSeq) return
    await fitCapped()
    // 数据重绘会重建元素，旧的 selected 状态随之消失；当前选中的节点若还在，重新标出。
    if (selectedNodeId.value && instance.hasNode(selectedNodeId.value)) {
      selectElements([selectedNodeId.value])
    }
  } catch (e) {
    if (seq !== renderSeq) return
    renderError.value = `图谱布局失败，已改用网格：${e?.message || e}`
    try {
      instance.setLayout({ type: 'grid', animate: false, preventOverlap: true })
      await instance.render()
      await fitCapped()
    } catch {
      /* 兜底也失败就只能保留报错信息 */
    }
  }
}

function scheduleRender() {
  renderChain = renderChain.then(renderOnce).catch((e) => {
    renderError.value = `图谱渲染失败：${e?.message || e}`
  })
}

function clearSelectedStates() {
  const instance = graph.value
  if (!instance || !selectedStateIds.length) return
  // 取消选中只移除 selected；聚焦节点的 focused 状态必须保留，否则全名与
  // halo 会一起消失，直到下一次重绘才回来。
  const updates = {}
  for (const id of selectedStateIds) {
    if (elementExists(instance, id)) updates[id] = id === focusedId.value ? ['focused'] : []
  }
  selectedStateIds = []
  if (Object.keys(updates).length) instance.setElementState(updates, false)
}

function elementExists(instance, id) {
  return instance.hasNode(id) || instance.hasEdge(id)
}

/** 去掉 hover 施加的 active，保留 focused / selected。 */
function statesWithoutHover(instance, id) {
  return elementExists(instance, id) ? instance.getElementState(id).filter((state) => state !== 'active') : []
}

let hoverStateIds = []

/**
 * 显式管理悬停高亮。
 *
 * 只给悬停节点、它的邻域和关联边加 `active`，不改其余元素的状态 ——
 * 回归绊线：这里曾用 G6 的 `hover-activate` 并把非邻域设为 `inactive`。
 * 聚焦会整图重绘，旧元素上的灰色状态在重绘后仍会作用到新元素；
 * 更直接的问题是鼠标经过任何节点，整张图都会变灰。悬停应当是强调，不是遮掉上下文。
 */
function applyHover({ nodeId = '', edgeId = '' } = {}) {
  const instance = graph.value
  if (!instance) return
  const activeNodes = new Set(nodeId ? [nodeId] : [])
  const activeEdges = new Set()
  for (const edge of instance.getEdgeData()) {
    if ((edgeId && edge.id === edgeId) || (nodeId && (edge.source === nodeId || edge.target === nodeId))) {
      activeEdges.add(edge.id)
      activeNodes.add(String(edge.source))
      activeNodes.add(String(edge.target))
    }
  }

  const updates = {}
  // 先清掉上一次的 active，再把新的 active 加上；其余元素完全不动。
  for (const id of hoverStateIds) {
    if (elementExists(instance, id)) updates[id] = statesWithoutHover(instance, id)
  }
  for (const id of activeNodes) {
    updates[id] = [...statesWithoutHover(instance, id), 'active']
  }
  for (const id of activeEdges) {
    updates[id] = [...statesWithoutHover(instance, id), 'active']
  }
  hoverStateIds = [...activeNodes, ...activeEdges]
  instance.setElementState(updates, false)
}

function clearHoverStates() {
  const instance = graph.value
  if (!instance || !hoverStateIds.length) return
  const updates = {}
  for (const id of hoverStateIds) {
    if (elementExists(instance, id)) updates[id] = statesWithoutHover(instance, id)
  }
  hoverStateIds = []
  if (Object.keys(updates).length) instance.setElementState(updates, false)
}

function selectElements(ids) {
  const instance = graph.value
  if (!instance) return
  const updates = {}
  for (const id of selectedStateIds) {
    if (elementExists(instance, id)) updates[id] = id === focusedId.value ? ['focused'] : []
  }
  const kept = []
  for (const id of ids) {
    if (!id) continue
    if (instance.hasNode(id) || instance.hasEdge(id)) {
      updates[id] = id === focusedId.value ? ['focused', 'selected'] : ['selected']
      kept.push(id)
    }
  }
  selectedStateIds = kept
  instance.setElementState(updates, false)
}

/** 节点与连线的选中逻辑同时服务画布鼠标事件和键盘列表，不能各写一份。 */
function activateNode(id) {
  clearHoverStates()
  selectedEdge.value = null
  selectedNodeId.value = id
  selectElements([id])
  // 不在本地做 1 跳过滤：把名字交给父组件重新查询完整跨资料关系。
  const action = focusActionForNode(id)
  if (action.type === 'keyword') emit('focus-keyword', action.name)
  else emit('focus-entity', action.name)
}

function activateEdge(id) {
  const edge = props.edges.find((row) => row.id === id) || graph.value?.getEdgeData(id)
  if (!edge) return
  const data = edge.data || edge
  clearHoverStates()
  selectedEdge.value = {
    source: data.sourceLabel || labelOf(edge.source),
    target: data.targetLabel || labelOf(edge.target),
    label: data.label || '关联',
    evidence: data.evidence || '',
    evidences: data.evidences || [],
    count: data.count || 1,
    itemIds: data.itemIds || [],
  }
  selectedNodeId.value = String(edge.source)
  selectElements([id, String(edge.source), String(edge.target)])
}

function clearSelection() {
  selectedNodeId.value = ''
  selectedEdge.value = null
  clearSelectedStates()
}

function bindEvents(instance) {
  instance.on(NodeEvent.CLICK, (event) => activateNode(String(event.target.id)))
  instance.on(EdgeEvent.CLICK, (event) => activateEdge(String(event.target.id)))

  instance.on(NodeEvent.POINTER_ENTER, (event) => {
    applyHover({ nodeId: String(event.target.id) })
  })
  instance.on(NodeEvent.POINTER_LEAVE, clearHoverStates)
  instance.on(EdgeEvent.POINTER_ENTER, (event) => {
    applyHover({ edgeId: String(event.target.id) })
  })
  instance.on(EdgeEvent.POINTER_LEAVE, clearHoverStates)
  instance.on(CanvasEvent.POINTER_LEAVE, clearHoverStates)

  instance.on(CanvasEvent.CLICK, () => {
    selectedNodeId.value = ''
    selectedEdge.value = null
    clearSelectedStates()
    clearHoverStates()
  })
}

async function initGraph() {
  if (disposed || !container.value) return
  theme = readTheme(container.value)
  try {
    if (!graph.value) {
      graph.value = new Graph({
        container: container.value,
        autoResize: true,
        data: buildData(),
        layout: layoutOptions(),
        node: createNodeOptions(theme),
        edge: createEdgeOptions(theme),
        behaviors: ['drag-canvas', 'zoom-canvas', 'drag-element'],
        transforms: [{ type: 'process-parallel-edges', mode: 'bundle', distance: 14 }],
        animation: false,
        padding: GRAPH_CANVAS.padding,
        zoomRange: [0.15, 4],
        background: 'transparent',
      })
      bindEvents(graph.value)
      if (typeof ResizeObserver !== 'undefined') {
        // 回归绊线：冷启动（首次进入图谱 tab）时初始化可能在容器量到尺寸之前
        // 完成，fit 按空视口缩放，内容挤在画布一角 —— 看起来就是「默认聚焦
        // 效果差」，手动再聚焦一次（容器已有尺寸）才正常。ResizeObserver 首次
        // 量到真实尺寸后必须补一次 `fit`；之后用户可能已手动缩放平移，只 `resize`
        // 不再动视口。
        let fittedToSize = false
        resizeObserver = new ResizeObserver(() => {
          graph.value?.resize()
          if (!fittedToSize && container.value?.clientWidth > 0) {
            fittedToSize = true
            fitCapped()
          }
        })
        resizeObserver.observe(container.value)
      }
    }
    await graph.value.render()
    hoverStateIds = []
    await fitCapped()
  } catch (e) {
    renderError.value = `图谱初始化失败：${e?.message || e}`
  }
}

/** 等容器量到真实尺寸（最多约 1 秒）：初始化与首次 fit 都依赖视口正确。 */
async function waitForContainer(frames = 60) {
  while (frames-- > 0) {
    if (container.value?.clientWidth > 0) return
    await new Promise((resolve) => requestAnimationFrame(resolve))
  }
}

watch([subgraph, labelled], scheduleRender)

async function rebuildForTheme() {
  if (disposed || !container.value) return
  const instance = graph.value
  graph.value = null
  resizeObserver?.disconnect()
  resizeObserver = null
  instance?.destroy()
  await initGraph()
}

function bindThemeWatcher() {
  if (disposed || typeof window === 'undefined' || !window.matchMedia) return
  themeQuery = window.matchMedia('(prefers-color-scheme: dark)')
  onThemeChange = () => {
    renderChain = renderChain.then(rebuildForTheme).catch((e) => {
      renderError.value = `图谱主题切换失败：${e?.message || e}`
    })
  }
  if (typeof themeQuery.addEventListener === 'function') {
    themeQuery.addEventListener('change', onThemeChange)
  } else if (typeof themeQuery.addListener === 'function') {
    themeQuery.addListener(onThemeChange)
  }
}

onMounted(() => {
  // 首次渲染也进同一条链：数据若在初始化途中变化，scheduleRender 不会与它并发跑布局。
  renderChain = renderChain
    .then(waitForContainer)
    .then(initGraph)
    .then(bindThemeWatcher)
    .catch((e) => {
      renderError.value = `图谱初始化失败：${e?.message || e}`
    })
})

onBeforeUnmount(() => {
  disposed = true
  resizeObserver?.disconnect()
  resizeObserver = null
  if (themeQuery && onThemeChange) {
    if (typeof themeQuery.removeEventListener === 'function') {
      themeQuery.removeEventListener('change', onThemeChange)
    } else if (typeof themeQuery.removeListener === 'function') {
      themeQuery.removeListener(onThemeChange)
    }
  }
  themeQuery = null
  onThemeChange = null
  graph.value?.destroy()
  graph.value = null
  selectedStateIds = []
  hoverStateIds = []
})

// 工具栏

async function zoomIn() {
  await graph.value?.zoomBy(1.25)
}

async function zoomOut() {
  await graph.value?.zoomBy(0.8)
}

async function fit() {
  await fitCapped()
}

function resetView() {
  focusedId.value = ''
  selectedNodeId.value = ''
  selectedEdge.value = null
  clearSelectedStates()
}

/** 本地复位还不够：父组件仍持有 subject/keyword 筛选，必须让它重新载图。 */
function requestReset() {
  resetView()
  emit('reset-focus')
}

function changeBudget(value) {
  nodeBudget.value = Number(value)
  // 只改预算，不擅自清掉当前聚焦；否则页面仍按 subject 查询，图却回到全图。
  selectedEdge.value = null
}

const selectedNode = computed(() => {
  if (!selectedNodeId.value) return null
  const node = props.nodes.find((row) => row.id === selectedNodeId.value)
  return {
    id: selectedNodeId.value,
    label: node?.label || labelOf(selectedNodeId.value),
    kind: node?.kind || kindOf(selectedNodeId.value),
    degree: subgraph.value.degrees[selectedNodeId.value] || 0,
    aliases: node?.aliases || [],
  }
})

const relationsOfSelected = computed(() => relationsForNode(props.edges, selectedNodeId.value))

// 画布本身是 canvas，无法 Tab 进入节点。键盘列表是同一份数据的可聚焦入口，
// 上限与当前图预算一致，避免一次渲染上千个按钮。
const keyboardNodes = computed(() => subgraph.value.nodes.slice(0, nodeBudget.value))
const keyboardEdges = computed(() =>
  // G6 的边 id 是 buildData 里按顺序生成的 `e1`、`e2`…，键盘列表必须用同一套 id。
  subgraph.value.edges.slice(0, nodeBudget.value).map((edge, index) => ({ ...edge, id: `e${index + 1}` })),
)
const hasSelection = computed(() => Boolean(selectedNodeId.value || selectedEdge.value))
</script>

<template>
  <div class="graph-shell">
    <div class="graph-toolbar">
      <div class="crumbs">
        <span v-if="focusedId" class="focused-name">
          聚焦：<strong>{{ labelOf(focusedId) }}</strong>
          <span class="muted">
            （{{ Math.max(subgraph.nodes.length - 1, 0) }} 个邻居<template v-if="subgraph.truncated">
              ，已按关联度取前 {{ nodeBudget }} 个</template
            ><template v-if="truncated">；关系已达边数上限</template>）
          </span>
        </span>
        <span v-else-if="pinNodeId" class="focused-name">
          关键词：<strong>#{{ labelOf(pinNodeId) }}</strong>
          <span class="muted">
            （{{ subgraph.nodes.length }} 个节点 / {{ subgraph.edges.length }} 条关系<template
              v-if="subgraph.truncated"
              >，已按关联度取前 {{ nodeBudget }} 个</template
            ><template v-if="truncated">；关系已达边数上限</template>）
          </span>
        </span>
        <span v-else class="muted small">
          显示 {{ subgraph.nodes.length }} 个节点 / {{ subgraph.edges.length }} 条关系
          <template v-if="subgraph.truncated">—— 已按关联度取前 {{ nodeBudget }} 个</template>
          <template v-if="truncated">；关系已达边数上限</template>
        </span>
      </div>

      <div class="tools">
        <label class="budget">
          显示
          <select :value="nodeBudget" @change="changeBudget($event.target.value)">
            <option v-for="n in BUDGET_CHOICES" :key="n" :value="n">{{ n }} 个节点</option>
          </select>
        </label>
        <button class="btn btn-secondary btn-sm" title="放大" aria-label="放大" @click="zoomIn">
          <AppIcon name="zoom-in" :size="13" />
        </button>
        <button class="btn btn-secondary btn-sm" title="缩小" aria-label="缩小" @click="zoomOut">
          <AppIcon name="zoom-out" :size="13" />
        </button>
        <button class="btn btn-secondary btn-sm" title="适应视图" aria-label="适应视图" @click="fit">
          <AppIcon name="maximize" :size="13" />
        </button>
      </div>
    </div>

    <details class="keyboard-nav">
      <summary>键盘浏览节点与关系</summary>
      <div class="keyboard-columns">
        <section>
          <h5>节点（{{ keyboardNodes.length }}）</h5>
          <ul>
            <li v-for="node in keyboardNodes" :key="node.id">
              <button type="button" :aria-pressed="selectedNodeId === node.id" @click="activateNode(node.id)">
                {{ node.label || labelOf(node.id) }}
                <span class="muted">{{ TYPE_LABELS[node.kind] || node.kind }}</span>
              </button>
            </li>
          </ul>
        </section>
        <section>
          <h5>关系（{{ keyboardEdges.length }}）</h5>
          <ul>
            <li v-for="edge in keyboardEdges" :key="edge.id">
              <button type="button" @click="activateEdge(edge.id)">
                {{ labelOf(edge.source) }} · {{ edge.data?.label || edge.label || '关联' }} ·
                {{ labelOf(edge.target) }}
              </button>
            </li>
          </ul>
        </section>
      </div>
    </details>

    <div class="graph-body">
      <div class="canvas-wrap">
        <div
          ref="container"
          class="canvas"
          role="img"
          :aria-label="`知识图谱，显示 ${subgraph.nodes.length} 个节点、${subgraph.edges.length} 条关系`"
        ></div>

        <!-- 返回入口必须贴在画布上：聚焦摘要会把上方工具栏推出视口，
             只看画布的读者因此找不到回全图的按钮。 -->
        <button
          v-if="hasFocusScope && subgraph.nodes.length"
          class="canvas-back"
          type="button"
          @click="requestReset"
        >
          <AppIcon name="arrow-left" :size="13" /> 返回全图
        </button>

        <!-- 空白时必须给出原因；只留一个空容器，用户只能看到一片白。 -->
        <div v-if="!subgraph.nodes.length" class="canvas-empty">
          <AppIcon name="info" :size="26" />
          <p v-if="focusMissing">
            当前数据中没有「{{ labelOf(props.focusNodeId) }}」。请取消聚焦或放宽筛选条件后重试。
          </p>
          <p v-else-if="nodes.length">当前筛选下没有可画的节点，请放宽筛选条件</p>
          <p v-else>暂无关系数据</p>
          <button v-if="hasFocusScope" class="btn btn-secondary btn-sm" @click="requestReset">
            <AppIcon name="arrow-left" :size="13" /> 返回全图
          </button>
        </div>

        <div class="graph-overlay">
          <div v-if="legendKinds.length" class="legend">
            <span v-for="item in legendKinds" :key="item.kind" class="legend-item">
              <i :style="{ background: item.color }"></i>{{ item.label }}
            </span>
          </div>
          <p class="hint">滚轮缩放 · 拖动平移 · 拖拽节点调整 · 点击节点查看全部关联 · 点击连线查看原文摘录</p>
        </div>
      </div>

      <aside class="side" :class="{ 'side--active': hasSelection }" aria-live="polite">
        <button
          v-if="hasSelection"
          class="side-close"
          type="button"
          aria-label="关闭详情"
          @click="clearSelection"
        >
          ×
        </button>
        <template v-if="selectedEdge">
          <h4><AppIcon name="target" :size="14" /> 关系详情</h4>
          <p class="rel">
            <b>{{ selectedEdge.source }}</b>
            <span class="rel-arrow" aria-hidden="true">→</span>
            <em>{{ selectedEdge.label }}</em>
            <span class="rel-arrow" aria-hidden="true">→</span>
            <b>{{ selectedEdge.target }}</b>
          </p>
          <p v-if="selectedEdge.count > 1" class="muted small">
            同一关系在 {{ selectedEdge.count }} 条三元组中出现，融合自
            {{ selectedEdge.itemIds.length }} 条资料。
          </p>
          <p class="muted small">原文摘录：</p>
          <blockquote
            v-for="(evidence, index) in selectedEdge.evidences.length
              ? selectedEdge.evidences
              : [selectedEdge.evidence]"
            :key="index"
          >
            {{ evidence || '（未记录原文片段）' }}
          </blockquote>
        </template>

        <template v-else-if="selectedNode">
          <h4>{{ selectedNode.label }}</h4>
          <p class="muted small">
            {{ TYPE_LABELS[selectedNode.kind] || selectedNode.kind }} · {{ selectedNode.degree }} 条关系
          </p>
          <p class="muted small">箭头：→ 该实体为起点 · ← 该实体为终点</p>
          <p v-if="selectedNode.aliases.length" class="muted small">
            别名：{{ selectedNode.aliases.join('、') }}
          </p>
          <button
            v-if="selectedNode.kind === 'person'"
            class="btn btn-secondary btn-sm full"
            @click="emit('select-node', selectedNode.id)"
          >
            <AppIcon name="info" :size="13" /> 查看人物档案
          </button>
          <ul class="rels">
            <li v-for="(edge, i) in relationsOfSelected.slice(0, 40)" :key="i" :title="edge.fullLabel">
              <span class="rel-dir" aria-hidden="true">{{ edge.outbound ? '→' : '←' }}</span>
              <b>{{ edge.label }}</b>
              {{ edge.otherLabel }}
            </li>
          </ul>
          <p v-if="relationsOfSelected.length > 40" class="muted small">
            仅显示前 40 条，共 {{ relationsOfSelected.length }} 条
          </p>
        </template>

        <template v-else>
          <h4><AppIcon name="info" :size="14" /> 操作说明</h4>
          <ol class="howto">
            <li><b>点击节点</b>：查看该实体在全部资料中的关系</li>
            <li><b>返回全图</b>：取消实体或关键词聚焦</li>
            <li><b>点击连线</b>：查看原文摘录</li>
            <li><b>滚轮拖动</b>：缩放、平移与调整节点</li>
          </ol>
        </template>

        <p v-if="renderError" class="render-error">{{ renderError }}</p>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.graph-shell {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.graph-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.crumbs {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-height: 28px;
}

.focused-name {
  font-size: var(--text-sm);
}

.tools {
  display: flex;
  align-items: center;
  gap: 4px;
}

.budget {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  color: var(--color-text-secondary);
  margin-right: 4px;
}

.budget select {
  padding: 4px 6px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-sm);
  background: var(--color-surface);
  color: var(--color-text);
  font-size: 12px;
}

.graph-body {
  display: grid;
  grid-template-columns: 1fr 300px;
  gap: var(--space-3);
}

.canvas-wrap {
  position: relative;
  background: var(--dh-surface);
  border: 1px solid var(--dh-line);
  border-radius: var(--dh-radius);
  overflow: hidden;
}

.canvas {
  width: 100%;
  /* 力导向布局天然是近似圆形的，而画布是宽的 —— 高度给足可以少浪费横向空间。 */
  height: 760px;
  touch-action: none;
}

.canvas-back {
  position: absolute;
  top: 10px;
  left: 10px;
  z-index: 6;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 5px 10px;
  border: 1px solid var(--dh-line);
  border-radius: var(--dh-radius);
  background: var(--dh-surface);
  color: var(--dh-ink);
  font-size: 12px;
  box-shadow: var(--shadow-sm);
  cursor: pointer;
}

.canvas-back:hover {
  border-color: var(--color-primary);
  color: var(--color-primary-text);
}

.canvas-back:focus-visible {
  outline: 2px solid var(--color-primary);
  outline-offset: 2px;
}

.canvas-empty {
  position: absolute;
  inset: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--space-3);
  padding: var(--space-5);
  text-align: center;
  color: var(--color-text-muted);
  background: var(--dh-surface);
}

.canvas-empty p {
  margin: 0;
  font-size: var(--text-sm);
  line-height: 1.7;
  max-width: 420px;
}

.graph-overlay {
  position: absolute;
  left: 10px;
  bottom: 8px;
  right: 10px;
  pointer-events: none;
}

.legend {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  font-size: 11px;
  color: var(--color-text-secondary);
  margin-bottom: 4px;
}

.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.legend i {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  display: inline-block;
}

.hint {
  font-size: 11px;
  color: var(--color-text-muted);
  margin: 0;
}

.side {
  position: relative;
  background: var(--dh-surface);
  border: 1px solid var(--dh-line);
  border-radius: var(--dh-radius);
  padding: var(--space-3);
  max-height: 740px;
  overflow-y: auto;
  font-size: var(--text-sm);
}

.side h4 {
  display: flex;
  align-items: center;
  gap: 6px;
  padding-right: 24px;
  margin: 0 0 4px;
  font-size: 14px;
}

.side-close {
  position: absolute;
  top: 6px;
  right: 6px;
  z-index: 1;
  width: 26px;
  height: 26px;
  border: 1px solid var(--dh-line);
  border-radius: var(--radius-full);
  background: var(--dh-surface);
  color: var(--dh-ink-soft);
  font-size: 16px;
  line-height: 1;
  cursor: pointer;
}

.keyboard-nav {
  border: 1px solid var(--dh-line);
  border-radius: var(--dh-radius);
  background: var(--dh-surface);
  padding: 8px 12px;
  font-size: 12px;
}

.keyboard-nav summary {
  cursor: pointer;
  color: var(--dh-ink-soft);
}

.keyboard-columns {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-3);
  margin-top: 8px;
}

.keyboard-columns h5 {
  margin: 0 0 4px;
  font-size: 12px;
  color: var(--dh-ink-soft);
}

.keyboard-columns ul {
  list-style: none;
  margin: 0;
  padding: 0;
  max-height: 180px;
  overflow-y: auto;
}

.keyboard-columns button {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  padding: 5px 6px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--dh-ink);
  text-align: left;
  font-size: 12px;
  cursor: pointer;
}

.keyboard-columns button:hover,
.keyboard-columns button[aria-pressed='true'] {
  background: var(--color-bg);
  color: var(--color-primary-text);
}

.btn.full {
  width: 100%;
  justify-content: center;
  margin: var(--space-2) 0;
}

.rel {
  margin: var(--space-2) 0;
  line-height: 1.9;
}

.rel em {
  font-style: normal;
  color: var(--color-primary-text);
  margin: 0 2px;
}

.rel-arrow {
  margin: 0 4px;
  color: var(--color-text-muted);
}

.rel-dir {
  display: inline-block;
  width: 12px;
  color: var(--color-text-muted);
  font-family: ui-monospace, monospace;
}

blockquote {
  margin: var(--space-2) 0 0;
  padding: var(--space-2) var(--space-3);
  background: var(--color-bg);
  border-left: 3px solid var(--color-primary);
  border-radius: var(--radius-sm);
  font-size: 12.5px;
  line-height: 1.75;
  color: var(--color-text-secondary);
}

.rels {
  list-style: none;
  margin: var(--space-2) 0 0;
  padding: 0;
}

.rels li {
  padding: 5px 0;
  border-bottom: 1px solid var(--color-border-light);
  font-size: 12.5px;
}

.rels b {
  color: var(--color-primary-text);
  margin-right: 6px;
}

.howto {
  margin: 0 0 var(--space-2);
  padding-left: 18px;
  font-size: 12.5px;
  line-height: 1.8;
  color: var(--color-text-secondary);
}

.render-error {
  margin-top: var(--space-3);
  font-size: 12px;
  color: var(--color-error-text);
}

/* .muted / .small 已提到 style.css（六个文件里的同一份） */
@media (max-width: 1023px) {
  .graph-body {
    grid-template-columns: 1fr;
  }

  .canvas {
    height: 560px;
  }

  /* 手机上点节点后，详情不能落在 560px 画布下面 —— 用户会以为点击没反应。
     选中时改成底部浮层，关闭按钮回到画布。 */
  .side--active {
    position: fixed;
    left: 8px;
    right: 8px;
    bottom: 8px;
    z-index: var(--z-floating);
    max-height: 45vh;
    box-shadow: var(--shadow-overlay);
  }

  .keyboard-columns {
    grid-template-columns: 1fr;
  }
}
</style>
