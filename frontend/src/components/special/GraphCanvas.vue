<script setup>
/**
 * 知识图谱画布（Cytoscape 版）。
 *
 * ## 为什么换成 Cytoscape
 *
 * 之前是手写的 SVG + 力导向布局。它最终能跑，但代价是缩放/平移/命中检测/
 * 标签管理全要自己实现 —— 用户实际撞到的三个 bug 里有两个就源于这种自研状态管理
 * （聚焦 id 跨数据存活导致空白、模板引用失效变量导致整块不渲染）。
 * 渲染引擎这类东西不该自己造。Cytoscape 是网络可视化的事实标准，MIT、可离线，
 * 缩放/平移/选择/悬停/布局全部开箱即用。
 *
 * ## 保留的设计：聚焦 + 上下文
 *
 * 一次全画 176 节点 / 300 边必然是一团毛线球 —— 这不是布局参数没调好，是范式错了。
 * 默认只画高度数子图，点任一节点只看它的邻域，再点回到全图。
 * 数据整形在 `utils/graphModel.js`（纯函数，可独立测试）。
 *
 * ## 可溯源不能省
 *
 * 点连线可以看到它在原文中的依据（后端 `source_span`，在图上叫 `evidence`）——
 * 这是整个知识图谱「不是编出来的」的落点。
 */
import cytoscape from 'cytoscape'
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'

import AppIcon from '../common/AppIcon.vue'
import {
  BUDGET_CHOICES,
  DEFAULT_BUDGET,
  MAX_FIT_ZOOM,
  TYPE_COLORS,
  TYPE_LABELS,
  colorOf,
  kindOf,
  labelOf,
  pickLabelled,
  pickLayout,
  selectSubgraph,
  shortLabel,
} from '../../utils/graphModel.js'

const props = defineProps({
  nodes: { type: Array, default: () => [] },
  edges: { type: Array, default: () => [] },
  /** 外部请求聚焦某个节点（例如从详情里点「在图谱中聚焦」）。 */
  focusNodeId: { type: String, default: '' },
})

const emit = defineEmits(['select-node'])

const container = ref(null)
const cy = shallowRef(null)
const focusedId = ref('')
const selectedNodeId = ref('')
const selectedEdge = ref(null)
const hoveredId = ref('')
const nodeBudget = ref(DEFAULT_BUDGET)
const renderError = ref('')

// ---------------------------------------------------------------
// 数据整形
// ---------------------------------------------------------------

/**
 * `focusedId` 指向具体节点 id，但它**不会随数据一起更新**。
 * 早先正是这个原因导致「聚焦某个作者后图谱空白」：拿旧 id 去过滤新数据，
 * 找不到就是 0 个节点，画布一片空白；而「返回全图」会清掉它，
 * 所以症状表现为「返回全部就正常」。判据是「这个 id 还在不在数据里」，
 * 而不是「数据是否变了」—— 后者会在每次 props 引用变化时误清用户刚设的聚焦。
 */
watch(
  () => props.nodes,
  (nodes) => {
    if (focusedId.value && !nodes.some((node) => node.id === focusedId.value)) {
      focusedId.value = ''
      selectedNodeId.value = ''
    }
  },
)

watch(
  () => props.focusNodeId,
  (value) => {
    if (value) focusedId.value = value
  },
)

const subgraph = computed(() =>
  selectSubgraph(props.nodes, props.edges, {
    budget: nodeBudget.value,
    focusedId: focusedId.value,
  }),
)

const labelled = computed(() =>
  pickLabelled(subgraph.value.nodes, subgraph.value.edges, {
    degrees: subgraph.value.degrees,
    focusedId: focusedId.value,
  }),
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

// ---------------------------------------------------------------
// Cytoscape
// ---------------------------------------------------------------

/** 节点大小随度数增长但取平方根 —— 线性增长会让枢纽吃掉整个画布。 */
function sizeOf(degree) {
  // 测量得出：在这组布局参数下乘 1.35 之后，最大的节点渲染出来约 34px。
  // 原来 `22 + sqrt(d)*4` 配错单位的布局，最大节点画出来有 212px。
  return 26 + Math.sqrt(degree || 0) * 4
}

function buildElements() {
  const { nodes, edges, degrees } = subgraph.value

  const elements = nodes.map((node) => {
    const degree = degrees[node.id] || 0
    return {
      group: 'nodes',
      data: {
        id: node.id,
        label: shortLabel(labelOf(node.id)),
        full: labelOf(node.id),
        kind: kindOf(node.id),
        degree,
        color: colorOf(kindOf(node.id)),
        size: sizeOf(degree),
        // 常驻标签只给一部分节点；其余悬停或选中时才显示，
        // 否则一屏几百个标签叠成一团 —— 那正是原来最大的问题。
        showLabel: labelled.value.has(node.id) || node.id === focusedId.value,
      },
    }
  })

  let index = 0
  for (const edge of edges) {
    index += 1
    elements.push({
      group: 'edges',
      data: {
        // 同一对节点之间可能有多种关系，所以序号也要进 id，否则会互相覆盖
        id: `e${index}`,
        source: edge.source,
        target: edge.target,
        label: edge.label,
        evidence: edge.source_span || edge.evidence || '',
        itemId: edge.item_id ?? null,
        weight: Math.max(degrees[edge.source] || 0, degrees[edge.target] || 0),
      },
    })
  }
  return elements
}

const STYLE = [
  {
    selector: 'node',
    style: {
      'background-color': 'data(color)',
      width: 'data(size)',
      height: 'data(size)',
      'border-width': 1.5,
      'border-color': '#ffffff',
      label: 'data(label)',
      color: '#374151',
      // fit 之后的 zoom 通常不到 1，字号要按反推值给，渲染出来才约 11px
      'font-size': 13,
      'text-valign': 'bottom',
      'text-margin-y': 4,
      // 半透明底衬：标签压在连线或别的节点上也读得清
      'text-background-color': '#ffffff',
      'text-background-opacity': 0.85,
      'text-background-padding': 2,
      'text-background-shape': 'roundrectangle',
      // **不要设 min-zoomed-font-size。**
      //
      // 它是「缩放后小于这个像素就不画标签」。fit 之后 zoom 常常小于 1，
      // 于是一个 11px 的字号渲染出来低于阈值，**所有标签一起消失** ——
      // 概览图上一个标签都没有、聚焦时只剩一个被放大到 63px 的标签，
      // 就是这么来的。这是隐藏的失败：没有报错，只是什么都没画。
      'min-zoomed-font-size': 2,
      'transition-property': 'opacity, border-width',
      'transition-duration': '120ms',
    },
  },
  {
    // **布尔属性要用 `[!attr]`，不能用 `[attr = false]`。**
    //
    // `node[showLabel = false]` 是 Cytoscape 不认的写法，而**不合法的选择器会匹配
    // 所有元素** —— 于是 `label: ''` 作用到了每一个节点上，整个图谱一个标签都不显示。
    // 构建、551 个测试、浏览器控制台全都没有任何提示。
    // `scripts/verify_cytoscape_selectors.mjs` 现在会拦住这类写法。
    selector: 'node[!showLabel]',
    style: { label: '' },
  },
  {
    selector: 'node.hovered, node.selected',
    style: { label: 'data(label)', 'z-index': 30, 'border-width': 3, 'border-color': '#1f2937' },
  },
  {
    selector: 'node.focused',
    style: { 'border-width': 4, 'border-color': '#2563eb', 'z-index': 40, label: 'data(full)' },
  },
  {
    selector: 'edge',
    style: {
      width: 1,
      'line-color': '#cbd5e1',
      'curve-style': 'bezier',
      'target-arrow-shape': 'none',
      opacity: 0.6,
      'transition-property': 'opacity, line-color, width',
      'transition-duration': '120ms',
    },
  },
  { selector: 'edge.hot', style: { 'line-color': '#2563eb', width: 2, opacity: 1, 'z-index': 20 } },
  { selector: '.dimmed', style: { opacity: 0.12 } },
]

/** 悬停或选中时只高亮它的邻域，其余压暗 —— 图一大就靠这个保持可读。 */
function applyHighlight() {
  const instance = cy.value
  if (!instance) return
  const activeId = hoveredId.value || selectedNodeId.value
  instance.batch(() => {
    instance.elements().removeClass('dimmed hot')
    if (!activeId) return
    const keep = new Set([activeId])
    instance
      .getElementById(activeId)
      .neighborhood('node')
      .forEach((n) => keep.add(n.id()))
    instance.nodes().forEach((n) => {
      if (!keep.has(n.id())) n.addClass('dimmed')
    })
    instance.edges().forEach((e) => {
      if (e.source().id() === activeId || e.target().id() === activeId) e.addClass('hot')
      else e.addClass('dimmed')
    })
  })
}

/**
 * 把视野收进内容，但**限制放大倍率**。
 *
 * `cy.fit()` 在小图上会放得非常大：实测 4 个节点时 7.45x（标签渲染成 96.8px、
 * 节点 253px），聚焦单个枢纽时 2.76x（标签 35.9px）。
 * 内容少不代表要撑满屏幕 —— 那样反而不像一张图。
 *
 * 缩到 `MAX_FIT_ZOOM` 之后还要重新居中，否则内容会跑到画布一角。
 */
function fitCapped(instance, padding = 46) {
  instance.fit(undefined, padding)
  if (instance.zoom() > MAX_FIT_ZOOM) {
    instance.zoom({
      level: MAX_FIT_ZOOM,
      renderedPosition: {
        x: instance.width() / 2,
        y: instance.height() / 2,
      },
    })
    instance.center()
  }
}

function runLayout() {
  const instance = cy.value
  if (!instance) return
  const layout = pickLayout(subgraph.value.nodes.length, Boolean(focusedId.value))
  try {
    // fit: false —— 布局跑完再由 fitCapped 统一收视野，这样上限只有一处生效
    instance.layout({ ...layout.options, name: layout.name, fit: false }).run()
    fitCapped(instance, layout.options?.padding ?? 46)
  } catch (e) {
    // 布局失败不该白屏 —— 退回网格至少还能看见节点与关系
    renderError.value = `布局 ${layout.name} 失败，已改用网格：${e?.message || e}`
    try {
      instance.layout({ name: 'grid', padding: 40, fit: false }).run()
      fitCapped(instance, 40)
    } catch {
      /* 兜底也失败就只能保持现状 */
    }
  }
}

function render() {
  if (!container.value) return
  renderError.value = ''
  const elements = buildElements()

  if (!cy.value) {
    cy.value = cytoscape({
      container: container.value,
      elements,
      style: STYLE,
      wheelSensitivity: 0.22,
      minZoom: 0.15,
      maxZoom: 4,
      boxSelectionEnabled: false,
    })
    bindEvents(cy.value)
  } else {
    cy.value.batch(() => {
      cy.value.elements().remove()
      cy.value.add(elements)
    })
  }

  cy.value.nodes().forEach((node) => {
    if (node.id() === focusedId.value) node.addClass('focused')
    if (node.id() === selectedNodeId.value) node.addClass('selected')
  })
  runLayout()
  applyHighlight()
}

function bindEvents(instance) {
  instance.on('tap', 'node', (event) => {
    const id = event.target.id()
    selectedEdge.value = null
    selectedNodeId.value = id
    // 再点同一个节点 = 回到全图
    focusedId.value = focusedId.value === id ? '' : id
  })

  instance.on('tap', 'edge', (event) => {
    const edge = event.target
    selectedEdge.value = {
      source: edge.source().data('full'),
      target: edge.target().data('full'),
      label: edge.data('label'),
      evidence: edge.data('evidence'),
    }
    selectedNodeId.value = edge.source().id()
  })

  instance.on('tap', (event) => {
    // 点空白 = 取消选择
    if (event.target === instance) {
      selectedNodeId.value = ''
      selectedEdge.value = null
      applyHighlight()
    }
  })

  instance.on('mouseover', 'node', (event) => {
    hoveredId.value = event.target.id()
    event.target.addClass('hovered')
    applyHighlight()
  })
  instance.on('mouseout', 'node', (event) => {
    hoveredId.value = ''
    event.target.removeClass('hovered')
    applyHighlight()
  })
}

watch([subgraph, labelled], render)
watch(focusedId, () => {
  const instance = cy.value
  if (!instance) return
  instance.nodes().removeClass('focused')
  instance.nodes().forEach((node) => {
    if (node.id() === focusedId.value) node.addClass('focused')
  })
})

onMounted(render)

onBeforeUnmount(() => {
  cy.value?.destroy()
  cy.value = null
})

// ---------------------------------------------------------------
// 工具栏
// ---------------------------------------------------------------

function centerOf() {
  const el = container.value
  return el ? { x: el.clientWidth / 2, y: el.clientHeight / 2 } : undefined
}

function zoomIn() {
  const instance = cy.value
  if (instance) instance.zoom({ level: instance.zoom() * 1.25, renderedPosition: centerOf() })
}

function zoomOut() {
  const instance = cy.value
  if (instance) instance.zoom({ level: instance.zoom() * 0.8, renderedPosition: centerOf() })
}

function fit() {
  // 用同一个带上限的实现 —— 两处各写一遍迟早会不一致
  if (cy.value) fitCapped(cy.value, 50)
}

function resetView() {
  focusedId.value = ''
  selectedNodeId.value = ''
  selectedEdge.value = null
}

function changeBudget(value) {
  nodeBudget.value = Number(value)
  focusedId.value = ''
  selectedNodeId.value = ''
}

const selectedNode = computed(() =>
  selectedNodeId.value
    ? {
        id: selectedNodeId.value,
        label: labelOf(selectedNodeId.value),
        kind: kindOf(selectedNodeId.value),
        degree: subgraph.value.degrees[selectedNodeId.value] || 0,
      }
    : null,
)

const relationsOfSelected = computed(() => {
  if (!selectedNodeId.value) return []
  return props.edges.filter(
    (edge) => edge.source === selectedNodeId.value || edge.target === selectedNodeId.value,
  )
})
</script>

<template>
  <div class="graph-shell">
    <div class="graph-toolbar">
      <div class="crumbs">
        <template v-if="focusedId">
          <button class="btn btn-secondary btn-sm" @click="resetView">
            <AppIcon name="arrow-left" :size="13" /> 返回全图
          </button>
          <span class="focused-name">
            聚焦：<strong>{{ labelOf(focusedId) }}</strong>
            <span class="muted">（{{ subgraph.nodes.length }} 个邻居）</span>
          </span>
        </template>
        <span v-else class="muted small">
          显示 {{ subgraph.nodes.length }} 个节点 / {{ subgraph.edges.length }} 条关系
          <template v-if="subgraph.truncated">—— 已按关联度取前 {{ nodeBudget }} 个</template>
        </span>
      </div>

      <div class="tools">
        <label class="budget">
          显示
          <select :value="nodeBudget" @change="changeBudget($event.target.value)">
            <option v-for="n in BUDGET_CHOICES" :key="n" :value="n">{{ n }} 个节点</option>
          </select>
        </label>
        <button class="btn btn-secondary btn-sm" title="放大" @click="zoomIn">
          <AppIcon name="zoom-in" :size="13" />
        </button>
        <button class="btn btn-secondary btn-sm" title="缩小" @click="zoomOut">
          <AppIcon name="zoom-out" :size="13" />
        </button>
        <button class="btn btn-secondary btn-sm" title="适应视图" @click="fit">
          <AppIcon name="maximize" :size="13" />
        </button>
      </div>
    </div>

    <div class="graph-body">
      <div class="canvas-wrap">
        <div ref="container" class="canvas"></div>

        <!-- 空白时给出原因。原来的实现只留一个空容器，用户只能看到一片白。 -->
        <div v-if="!subgraph.nodes.length" class="canvas-empty">
          <AppIcon name="info" :size="26" />
          <p v-if="focusMissing">
            当前数据里没有「{{ labelOf(props.focusNodeId) }}」这个实体。 它可能是在别的筛选条件下载入的 ——
            清空「聚焦」或换回全部关系类型后再试。
          </p>
          <p v-else-if="nodes.length">当前筛选下没有可画的节点，请放宽筛选条件。</p>
          <p v-else>暂无关系数据。请先录入特藏资料，再点击「重新抽取关系」。</p>
          <button v-if="focusedId" class="btn btn-secondary btn-sm" @click="resetView">
            <AppIcon name="arrow-left" :size="13" /> 返回全图
          </button>
        </div>

        <div class="graph-overlay">
          <div v-if="legendKinds.length" class="legend">
            <span v-for="item in legendKinds" :key="item.kind" class="legend-item">
              <i :style="{ background: item.color }"></i>{{ item.label }}
            </span>
          </div>
          <p class="hint">滚轮缩放 · 拖动平移 · 点击节点聚焦其邻域 · 点击连线看原文依据</p>
        </div>
      </div>

      <aside class="side">
        <template v-if="selectedEdge">
          <h4><AppIcon name="target" :size="14" /> 关系详情</h4>
          <p class="rel">
            <b>{{ selectedEdge.source }}</b>
            <em>{{ selectedEdge.label }}</em>
            <b>{{ selectedEdge.target }}</b>
          </p>
          <p class="muted small">原文依据：</p>
          <blockquote>{{ selectedEdge.evidence || '（未记录原文片段）' }}</blockquote>
        </template>

        <template v-else-if="selectedNode">
          <h4>{{ selectedNode.label }}</h4>
          <p class="muted small">
            {{ TYPE_LABELS[selectedNode.kind] || selectedNode.kind }} · {{ selectedNode.degree }} 条关系
          </p>
          <button class="btn btn-secondary btn-sm full" @click="emit('select-node', selectedNode.id)">
            <AppIcon name="info" :size="13" /> 查看完整档案
          </button>
          <ul class="rels">
            <li v-for="(edge, i) in relationsOfSelected.slice(0, 40)" :key="i">
              <b>{{ edge.label }}</b>
              {{ edge.source === selectedNodeId ? labelOf(edge.target) : labelOf(edge.source) }}
            </li>
          </ul>
          <p v-if="relationsOfSelected.length > 40" class="muted small">
            仅显示前 40 条，共 {{ relationsOfSelected.length }} 条
          </p>
        </template>

        <template v-else>
          <h4><AppIcon name="info" :size="14" /> 怎么用</h4>
          <ol class="howto">
            <li><b>点击节点</b>：只看它和它的邻居，图立刻变得可读。</li>
            <li><b>再次点击</b>同一节点：回到全图。</li>
            <li><b>点击连线</b>：查看这条关系在原文中的依据。</li>
            <li><b>滚轮 / 拖动</b>：缩放与平移。</li>
          </ol>
          <p class="muted small">标签按关联度分级显示 —— 放不下的不画，鼠标悬停任一节点可看全名。</p>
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
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  overflow: hidden;
}
.canvas {
  width: 100%;
  /* 力导向布局天然是近似圆形的，而画布是宽的 —— 高度给足可以少浪费横向空间。
     实测 30 个节点的包围盒约 791x771（近正方形），画布 1030x620 的比例是 1.66。 */
  height: 700px;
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
  background: var(--color-surface);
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
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  padding: var(--space-3);
  max-height: 680px;
  overflow-y: auto;
  font-size: var(--text-sm);
}
.side h4 {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0 0 4px;
  font-size: 14px;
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
  color: var(--color-primary);
  margin: 0 6px;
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
  color: var(--color-primary);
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
  color: var(--color-error);
}
.muted {
  color: var(--color-text-muted);
}
.small {
  font-size: 12px;
}
@media (max-width: 1000px) {
  .graph-body {
    grid-template-columns: 1fr;
  }
  .canvas {
    height: 440px;
  }
}
</style>
