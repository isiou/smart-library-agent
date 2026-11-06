<script setup>
/**
 * 馆藏布局的三维场景。
 *
 * 视觉语言取自地铁站剖切模型：白色体块浮在深底上、正交视角、只靠轮廓线与色块
 * 表达层次，不用投影。这样做的原因不只是好看 —— 读者要回答的是「这本书在哪一层、
 * 哪个区、怎么走过去」，轴测视角能同时给出楼层关系与平面位置，平面图给不了前者。
 *
 * 数据全部来自 `floorGeometry.js` 的换算，本组件只负责画和交互：
 * 布局改了不动这里，改 `resources/library_layout.json`。
 *
 * 四层几何一次建好、切楼层只改 group.visible：重建整馆会把用户转过的相机姿态
 * 一起清掉，而且每次切楼层都要重新生成几百个书架格子。显隐切换要求三件事同步
 * 跟着走 —— 标签投影、拾取目标、相机取景包围盒，否则会选到看不见的那一层。
 */
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { FLOOR_GAP, SHELF_DEPTH, SHELF_HEIGHT, SLAB_THICKNESS, shelfSlots } from './floorGeometry'

const props = defineProps({
  /** 四层平面数据（来自 /api/v1/layout/floors）。 */
  floors: { type: Array, default: () => [] },
  /** 当前楼层；整馆视角下用来强调其中一层。 */
  activeLevel: { type: Number, default: 2 },
  /** `floor` 只看一层；`building` 四层竖向爆开。 */
  mode: { type: String, default: 'floor' },
  /** 图例：key → 颜色与名称。 */
  legend: { type: Array, default: () => [] },
  /** 定位结果：要高亮的区块、书架区间与架号。 */
  highlight: { type: Object, default: null },
  /** 分类区在馆册数：key → 册数，只用于悬停提示。 */
  zoneCounts: { type: Object, default: () => ({}) },
  /** 'iso' 轴测 | 'top' 俯视。 */
  viewAngle: { type: String, default: 'iso' },
  /** 递增即把相机拉回当前预设视角（页面上的「重置视角」）。 */
  resetSignal: { type: Number, default: 0 },
})

const emit = defineEmits(['select-block', 'select-shelf'])

const rootRef = ref(null)
const canvasHost = ref(null)
const labelHost = ref(null)
const tooltipRef = ref(null)
const ready = ref(false)

let renderer = null
let scene = null
let camera = null
let controls = null
let frame = 0
let observer = null
/** 四层一次性建好：{ level, group, picks, slabMaterial }。 */
let floorGroups = []
/** 标签：{ el, position, kind, parent } */
let labels = []
let raycaster = null
let pointer = null
let downPoint = null
let highlighted = new Set()
/** 悬停光罩是独立 Mesh，不碰材质系统 —— 定位高亮与呼吸动画都在改材质颜色。 */
let hoverBox = null
let hoverKey = ''
let viewAngleState = props.viewAngle === 'top' ? 'top' : 'iso'

const BG = 0x17181a
const EDGE = 0x2b2c2e

/** 功能区设施：kind → 强调色；洗手间/楼梯/电梯仍是灰色路标。 */
const SPECIAL_AMENITY = {
  reading: 0xd9a441,
  service: 0x2f6b9c,
  exhibition: 0x1a7a59,
}

/** 整馆视角要收起的标签：四层房间号与分区字母叠在一起会糊成一片。 */
const COMPACT_LABEL_KINDS = new Set(['room', 'amenity', 'special', 'zone', 'compass'])

function colorOf(key) {
  const item = props.legend.find((entry) => entry.key === key)
  return item?.color || '#8f8b81'
}

function labelOf(key) {
  const item = props.legend.find((entry) => entry.key === key)
  return item?.label || key
}

/**
 * 分区标签副行：短类名 + 本段架号。
 * 图例 key 本身已是短名（现刊/外文）时不重复；年份开头的长标题截断后
 * 只剩「2019-20…」，没有辨识度，不如只留架号。
 */
function zoneSub(block, range) {
  const head = labelOf(block.legend)
    .split(/[、,，]/)[0]
    .trim()
  if (head === block.legend || head.length > 7 || /^\d/.test(head)) return range
  return `${head} · ${range}`
}

function zoneCount(key) {
  const value = props.zoneCounts?.[key]
  return typeof value === 'number' ? value : null
}

function formatCount(value) {
  return value >= 10000 ? `${(value / 10000).toFixed(1)} 万册` : `${value} 册`
}

/** 平面点数组 → THREE.Shape。用 (x, -y) 是为了旋转后 y 轴朝北。 */
function shapeFrom(points) {
  const shape = new THREE.Shape()
  points.forEach(([x, y], index) => {
    if (index === 0) shape.moveTo(x, -y)
    else shape.lineTo(x, -y)
  })
  shape.closePath()
  return shape
}

/** 挤出体统一绕 X 轴转 -90°，让平面落在 XZ、挤出方向朝上。 */
function extrude(shape, depth, material) {
  const geometry = new THREE.ExtrudeGeometry(shape, { depth, bevelEnabled: false })
  geometry.rotateX(-Math.PI / 2)
  return new THREE.Mesh(geometry, material)
}

/** 标签是 HTML 而不是贴图：文字始终清晰，也不受相机角度影响。 */
function addLabel(text, position, kind, parent) {
  const el = document.createElement('span')
  el.className = `map-label map-label--${kind}`
  el.textContent = text
  labelHost.value?.appendChild(el)
  labels.push({ el, position, kind, parent })
}

/** 方位徽标按东南西北分色，四个方向一眼能分开。 */
function addCompassLabel(text, position, dir, parent) {
  const el = document.createElement('span')
  el.className = `map-label map-label--compass compass--${dir}`
  el.textContent = text
  labelHost.value?.appendChild(el)
  labels.push({ el, position, kind: 'compass', parent })
}

/**
 * 分区标签：主行是图例字母，副行是短类名 + 这一段自己的架号范围。
 * 同一图例常被切成好几块（如二楼 F 分成 43-45 / 46-60 / 61-71），
 * 副行必须用 block.shelves 而不是图例的全区间，否则每块都写着「43-71」。
 */
function addZoneLabel(block, sub, position, parent) {
  const el = document.createElement('span')
  el.className = `map-label map-label--zone${block.legend === '少儿' ? ' is-special' : ''}`
  const main = document.createElement('b')
  main.textContent = block.legend
  el.appendChild(main)
  if (sub) {
    const small = document.createElement('small')
    small.textContent = sub
    el.appendChild(small)
  }
  labelHost.value?.appendChild(el)
  labels.push({ el, position, kind: 'zone', parent })
}

function buildFloor(floor) {
  const group = new THREE.Group()
  const picks = []
  const slabMaterial = new THREE.MeshStandardMaterial({
    color: 0xf4f2ec,
    roughness: 0.92,
    metalness: 0,
  })

  const outline = shapeFrom(floor.outline)
  const atrium = shapeFrom(floor.atrium)
  outline.holes.push(new THREE.Path(atrium.getPoints()))
  const slab = extrude(outline, SLAB_THICKNESS, slabMaterial)
  group.add(slab)

  // 轮廓线：模型的"建筑感"几乎全靠这条深色描边，比加投影便宜也更清楚。
  const edges = new THREE.LineSegments(
    new THREE.EdgesGeometry(slab.geometry, 25),
    new THREE.LineBasicMaterial({ color: EDGE, transparent: true, opacity: 0.9 }),
  )
  group.add(edges)

  // 分类色块：贴在地面上，标出「这一类书占哪一块」。
  for (const block of floor.blocks) {
    const [x1, y1, x2, y2] = block.rect
    const width = x2 - x1
    const depth = y2 - y1
    const patch = new THREE.Mesh(
      new THREE.PlaneGeometry(width, depth),
      new THREE.MeshBasicMaterial({
        color: new THREE.Color(colorOf(block.legend)),
        transparent: true,
        opacity: 0.22,
        depthWrite: false,
      }),
    )
    patch.rotation.x = -Math.PI / 2
    patch.position.set(x1 + width / 2, SLAB_THICKNESS + 0.6, y1 + depth / 2)
    patch.userData = { kind: 'block', block }
    group.add(patch)
    picks.push(patch)
  }

  // 书架：一格一个方块。架号是定位的最小单位，所以必须逐个可见。
  const shelfGeometry = new THREE.BoxGeometry(1, 1, 1)
  for (const block of floor.blocks) {
    const color = new THREE.Color(colorOf(block.legend))
    for (const slot of shelfSlots(block)) {
      const mesh = new THREE.Mesh(
        shelfGeometry,
        new THREE.MeshStandardMaterial({ color, roughness: 0.78, metalness: 0.02 }),
      )
      const length = slot.horizontal ? slot.length : SHELF_DEPTH
      const depth = slot.horizontal ? SHELF_DEPTH : slot.length
      mesh.scale.set(length, SHELF_HEIGHT, depth)
      mesh.position.set(slot.x, SLAB_THICKNESS + SHELF_HEIGHT / 2, slot.y)
      mesh.userData = {
        kind: 'shelf',
        number: slot.number,
        block,
        floor: floor.level,
        baseColor: color.clone(),
      }
      group.add(mesh)
      picks.push(mesh)
    }
  }

  // 设施：普通路标是小灰盘；功能区加彩色台面 + 外圈，轴测视角下也能一眼认出。
  for (const amenity of floor.amenities || []) {
    const [x, y] = amenity.at
    const special = SPECIAL_AMENITY[amenity.kind]
    const radius = special ? 16 : 9
    const disc = new THREE.Mesh(
      new THREE.CylinderGeometry(radius, radius, special ? 7 : 3, 24),
      new THREE.MeshStandardMaterial({
        color: special ?? 0x8f8b81,
        roughness: 0.86,
        metalness: 0.04,
      }),
    )
    disc.position.set(x, SLAB_THICKNESS + (special ? 3.5 : 1.5), y)
    group.add(disc)
    if (special) {
      const ring = new THREE.Mesh(
        new THREE.RingGeometry(radius + 4, radius + 7, 32),
        new THREE.MeshBasicMaterial({
          color: special,
          transparent: true,
          opacity: 0.72,
          side: THREE.DoubleSide,
        }),
      )
      ring.rotation.x = -Math.PI / 2
      ring.position.set(x, SLAB_THICKNESS + 7.6, y)
      group.add(ring)
    }
    addLabel(
      amenity.label,
      new THREE.Vector3(x, SLAB_THICKNESS + (special ? 26 : 16), y),
      special ? 'special' : 'amenity',
      group,
    )
  }

  for (const room of floor.rooms || []) {
    const [x, y] = room.at
    addLabel(room.label, new THREE.Vector3(x, SLAB_THICKNESS + 8, y), 'room', group)
  }

  // 分区字母 + 短类名 + 本段架号；太窄的条带只留字母，免得文字挤出色块。
  for (const block of floor.blocks) {
    const [x1, y1, x2, y2] = block.rect
    const from = Math.min(block.shelves[0], block.shelves[1])
    const to = Math.max(block.shelves[0], block.shelves[1])
    const range = from === to ? `${from} 架` : `${from}–${to} 架`
    const roomy = x2 - x1 >= 110 && y2 - y1 >= 62
    addZoneLabel(
      block,
      roomy ? zoneSub(block, range) : '',
      new THREE.Vector3((x1 + x2) / 2, SLAB_THICKNESS + 34, (y1 + y2) / 2),
      group,
    )
  }

  addLabel(floor.name, new THREE.Vector3(500, SLAB_THICKNESS + 74, 400), 'floor', group)
  // 方位徽标贴在模型四周：官方图的东区在上、西区在下、北区在左、南区在右。
  // 四个词随模型一起转，始终贴着对应的那一侧。
  const compass = [
    ['东区', 500, 12, 'east'],
    ['西区', 500, 748, 'west'],
    ['北区', 16, 380, 'north'],
    ['南区', 984, 380, 'south'],
  ]
  for (const [text, x, y, dir] of compass) {
    addCompassLabel(text, new THREE.Vector3(x, SLAB_THICKNESS + 4, y), dir, group)
  }
  return { level: floor.level, group, picks, slabMaterial }
}

function clearHover() {
  if (hoverBox) hoverBox.visible = false
  hoverKey = ''
  tooltipRef.value?.classList.remove('is-visible')
}

function clearScene() {
  for (const entry of floorGroups) {
    scene.remove(entry.group)
    entry.group.traverse((node) => {
      if (node.geometry) node.geometry.dispose()
      if (node.material) {
        if (Array.isArray(node.material)) node.material.forEach((m) => m.dispose())
        else node.material.dispose()
      }
    })
  }
  floorGroups = []
  for (const label of labels) label.el.remove()
  labels = []
  if (hoverBox) {
    scene.remove(hoverBox)
    hoverBox.traverse((node) => {
      node.geometry?.dispose()
      node.material?.dispose()
    })
    hoverBox = null
  }
  clearHover()
}

/** 当前真正显示出来的层；拾取、标签、取景都必须以它为准。 */
function visibleEntries() {
  return props.mode === 'building'
    ? floorGroups
    : floorGroups.filter((entry) => entry.level === props.activeLevel)
}

function buildAll() {
  if (!scene || !props.floors.length) return
  clearScene()
  for (const floor of props.floors) {
    const entry = buildFloor(floor)
    scene.add(entry.group)
    floorGroups.push(entry)
  }
  applyHighlight()
  updateView(true)
}

/** 楼层/整馆切换只改显隐与层高，不重建几何，也不动相机姿态。 */
function updateView(initial = false) {
  if (!floorGroups.length) return
  const levels = floorGroups.map((entry) => entry.level).sort((a, b) => a - b)
  const shown = new Set(visibleEntries().map((entry) => entry.level))
  for (const entry of floorGroups) {
    entry.group.visible = shown.has(entry.level)
    entry.group.position.y = props.mode === 'building' ? levels.indexOf(entry.level) * FLOOR_GAP : 0
    const emphasis = props.mode === 'building' ? entry.level === props.activeLevel : true
    entry.slabMaterial.color.setHex(emphasis ? 0xf4f2ec : 0xd9d7d0)
  }
  clearHover()
  if (initial) frameCamera(viewAngleState)
  else fitFrustum()
}

/**
 * 相机取景。
 *
 * 正交相机的可见范围由 frustum 决定，不是由距离决定，所以「把模型框满」
 * 必须把模型的包围盒投影到相机空间去算，不能拿平面宽高直接当 frustum ——
 * 轴测视角下深度的投影高度往往比宽度还大，按宽度算会把楼层切掉一半。
 * 包围盒只统计可见层：隐藏的楼层不该把单层视图撑小。
 */
function fitFrustum() {
  if (!camera || !floorGroups.length) return
  const entries = visibleEntries()
  if (!entries.length) return
  const box = new THREE.Box3()
  scene.updateMatrixWorld(true)
  for (const entry of entries) box.expandByObject(entry.group)
  if (box.isEmpty()) return

  camera.updateMatrixWorld(true)
  const inverse = camera.matrixWorldInverse
  const corner = new THREE.Vector3()
  let minX = Infinity
  let minY = Infinity
  let maxX = -Infinity
  let maxY = -Infinity
  for (let i = 0; i < 8; i += 1) {
    corner.set(i & 1 ? box.max.x : box.min.x, i & 2 ? box.max.y : box.min.y, i & 4 ? box.max.z : box.min.z)
    corner.applyMatrix4(inverse)
    minX = Math.min(minX, corner.x)
    maxX = Math.max(maxX, corner.x)
    minY = Math.min(minY, corner.y)
    maxY = Math.max(maxY, corner.y)
  }

  const pad = 1.12
  let halfW = ((maxX - minX) / 2) * pad
  let halfH = ((maxY - minY) / 2) * pad
  const aspect = (canvasHost.value?.clientWidth || 1) / (canvasHost.value?.clientHeight || 1)
  // 画布比例与模型比例不一致时，撑开较小的一边，保证两边都装得下。
  if (halfW / halfH < aspect) halfW = halfH * aspect
  else halfH = halfW / aspect

  camera.left = -halfW
  camera.right = halfW
  camera.top = halfH
  camera.bottom = -halfH
  // 包围盒中心不一定在原点：沿相机的右/上方向平移，把内容挪到正中。
  const right = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 0)
  const up = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 1)
  const shiftRight = (minX + maxX) / 2
  const shiftUp = (minY + maxY) / 2
  camera.position.addScaledVector(right, shiftRight).addScaledVector(up, shiftUp)
  // target 必须一起平移：只挪相机会让 OrbitControls 下一帧把视线重新指向旧 target，
  // 视角被悄悄转走，反复切换楼层后模型会越漂越小。
  controls?.target.addScaledVector(right, shiftRight).addScaledVector(up, shiftUp)
  camera.updateProjectionMatrix()
  camera.updateMatrixWorld(true)
}

/** 回到预设视角：轴测看楼层关系，俯视看平面分区。 */
function frameCamera(preset = viewAngleState) {
  if (!camera || !floorGroups.length) return
  const entries = visibleEntries()
  if (!entries.length) return
  const box = new THREE.Box3()
  scene.updateMatrixWorld(true)
  for (const entry of entries) box.expandByObject(entry.group)
  if (box.isEmpty()) return
  const center = box.getCenter(new THREE.Vector3())
  const size = box.getSize(new THREE.Vector3())
  const span = Math.max(size.x, size.z, size.y)

  controls.minPolarAngle = preset === 'top' ? 0 : 0.18
  if (preset === 'top') {
    // 完全正上方会让 lookAt 退化，给 Z 一点微小偏移。
    camera.position.set(center.x, center.y + span * 1.7, center.z + span * 0.001)
  } else {
    camera.position.set(center.x + span * 0.7, center.y + span * 1.32, center.z + span * 1.0)
  }
  camera.lookAt(center)
  controls.target.copy(center)
  controls.update()
  fitFrustum()
}

/** 高亮：命中的书架提亮并轻微上浮，色块加深。 */
function applyHighlight() {
  const target = props.highlight
  const blocks = new Set(target?.blocks || [])
  const from = target?.shelves?.from ?? null
  const to = target?.shelves?.to ?? null
  const shelf = target?.shelf ?? null
  highlighted = new Set()

  for (const entry of floorGroups) {
    entry.group.traverse((node) => {
      const data = node.userData
      if (!data) return
      if (data.kind === 'shelf') {
        const inRange = from !== null && data.number >= from && data.number <= to
        const isExact = shelf !== null && data.number === shelf
        const on = blocks.has(data.block.id) && (inRange || isExact || from === null)
        const material = node.material
        if (on) {
          material.color.copy(data.baseColor)
          material.emissive = new THREE.Color(colorOf(data.block.legend))
          material.emissiveIntensity = isExact ? 1.2 : 0.85
          // 命中段整体拔高一截：轴测视角下，高度差比亮度差更容易一眼看到，
          // 也不会因为色块本身颜色偏浅而看不出高亮。
          const pop = isExact ? 1.9 : 1.35
          node.scale.y = SHELF_HEIGHT * pop
          node.position.y = SLAB_THICKNESS + (SHELF_HEIGHT * pop) / 2
          highlighted.add(node)
        } else {
          // 有定位时把无关书架压暗，让目标从一片彩色里跳出来；
          // 没有定位时恢复原色，整层仍是完整的分类图。
          const dim = target ? 0.42 : 1
          material.color.copy(data.baseColor).multiplyScalar(dim)
          material.emissiveIntensity = 0
          material.emissive = new THREE.Color(0x000000)
          node.scale.y = SHELF_HEIGHT
          node.position.y = SLAB_THICKNESS + SHELF_HEIGHT / 2
        }
      }
      if (data.kind === 'block') {
        if (!target) node.material.opacity = 0.22
        else node.material.opacity = blocks.has(data.block.id) ? 0.42 : 0.08
      }
    })
  }
}

/** 高亮呼吸：靠 emissiveIntensity 做，不动几何，开销可以忽略。 */
function pulse(time) {
  if (!highlighted.size) return
  const k = 0.75 + Math.sin(time / 420) * 0.35
  for (const node of highlighted) {
    node.material.emissiveIntensity = node.material.emissiveIntensity > 0.9 ? 1.15 * k : 0.55 * k
  }
}

function projectLabels() {
  if (!camera || !labelHost.value) return
  const width = canvasHost.value?.clientWidth || 1
  const height = canvasHost.value?.clientHeight || 1
  const vector = new THREE.Vector3()
  for (const label of labels) {
    // 隐藏层的标签必须一起收掉，否则四层的房间号会浮在同一块画布上。
    const hidden =
      !label.parent?.visible || (props.mode === 'building' && COMPACT_LABEL_KINDS.has(label.kind))
    if (hidden) {
      label.el.style.opacity = '0'
      continue
    }
    vector.copy(label.position)
    label.parent?.localToWorld(vector)
    vector.project(camera)
    const x = (vector.x * 0.5 + 0.5) * width
    const y = (-vector.y * 0.5 + 0.5) * height
    const visible = vector.z < 1
    label.el.style.transform = `translate(-50%, -50%) translate(${x}px, ${y}px)`
    label.el.style.opacity = visible ? '1' : '0'
  }
}

/** 悬停光罩用独立 Mesh：定位高亮正在改材质，不能再往上叠一层颜色。 */
function ensureHoverBox() {
  if (hoverBox) return hoverBox
  const geometry = new THREE.BoxGeometry(1, 1, 1)
  hoverBox = new THREE.Mesh(
    geometry,
    new THREE.MeshBasicMaterial({
      color: 0xffe6a3,
      transparent: true,
      opacity: 0.28,
      depthWrite: false,
    }),
  )
  // 薄板在轴测下只是一片淡色，加一圈亮黄描边才看得出「悬停在这里」。
  hoverBox.add(
    new THREE.LineSegments(
      new THREE.EdgesGeometry(geometry),
      new THREE.LineBasicMaterial({
        color: 0xffd166,
        transparent: true,
        opacity: 0.95,
        depthWrite: false,
      }),
    ),
  )
  hoverBox.visible = false
  hoverBox.renderOrder = 6
  scene.add(hoverBox)
  return hoverBox
}

function pickAt(clientX, clientY) {
  if (!canvasHost.value || !raycaster) return null
  const rect = canvasHost.value.getBoundingClientRect()
  pointer.x = ((clientX - rect.left) / rect.width) * 2 - 1
  pointer.y = -((clientY - rect.top) / rect.height) * 2 + 1
  raycaster.setFromCamera(pointer, camera)
  const targets = visibleEntries().flatMap((entry) => entry.picks)
  const hits = raycaster.intersectObjects(targets, false)
  return hits.length ? hits[0].object : null
}

function tooltipFor(data) {
  const key = data.block.legend
  const from = Math.min(data.block.shelves[0], data.block.shelves[1])
  const to = Math.max(data.block.shelves[0], data.block.shelves[1])
  const range = from === to ? `${from} 架` : `${from}–${to} 架`
  const count = zoneCount(key)
  return {
    title: labelOf(key),
    where:
      data.kind === 'shelf'
        ? `${data.floor}F · 第 ${data.number} 架（属 ${range} 区段）`
        : `本段书架 ${range}`,
    meta: count === null ? '' : `该区在馆约 ${formatCount(count)}`,
  }
}

function showHover(object, clientX, clientY) {
  const data = object.userData
  const box = ensureHoverBox()
  object.getWorldPosition(box.position)
  if (data.kind === 'shelf') {
    box.scale.set(object.scale.x * 1.1, object.scale.y * 1.1, object.scale.z * 1.1)
  } else {
    const [x1, y1, x2, y2] = data.block.rect
    box.scale.set((x2 - x1) * 1.02, 6, (y2 - y1) * 1.02)
    box.position.y += 1.5
  }
  box.visible = true

  const tip = tooltipRef.value
  if (!tip) return
  const key = data.kind === 'shelf' ? `s:${data.block.id}:${data.number}` : `b:${data.block.id}`
  if (key !== hoverKey) {
    hoverKey = key
    const info = tooltipFor(data)
    const title = document.createElement('strong')
    title.textContent = info.title
    const where = document.createElement('span')
    where.className = 'map-tooltip__where'
    where.textContent = info.where
    const nodes = [title, where]
    if (info.meta) {
      const meta = document.createElement('span')
      meta.className = 'map-tooltip__meta'
      meta.textContent = info.meta
      nodes.push(meta)
    }
    tip.replaceChildren(...nodes)
  }
  const rect = rootRef.value.getBoundingClientRect()
  const x = Math.max(8, Math.min(clientX - rect.left + 14, rect.width - 240))
  const y = Math.max(8, Math.min(clientY - rect.top + 14, rect.height - 96))
  tip.style.transform = `translate(${x}px, ${y}px)`
  tip.classList.add('is-visible')
}

function onPointerMove(event) {
  // 正在拖拽旋转时不要弹提示，光标下不断换对象会闪成一片。
  if (event.buttons !== 0) {
    clearHover()
    return
  }
  const object = pickAt(event.clientX, event.clientY)
  if (!object) {
    clearHover()
    return
  }
  showHover(object, event.clientX, event.clientY)
}

function onPointerLeave() {
  clearHover()
}

function onResize() {
  if (!renderer || !camera || !canvasHost.value) return
  const width = canvasHost.value.clientWidth
  const height = canvasHost.value.clientHeight
  if (!width || !height) return
  renderer.setSize(width, height, false)
  // 只重算 frustum，不重置相机姿态：用户转过的角度不该因为窗口变化被清掉。
  fitFrustum()
}

function onPointerDown(event) {
  downPoint = { x: event.clientX, y: event.clientY }
}

function onPointerUp(event) {
  // 拖拽旋转后不该触发选中：位移超过 4px 一律当作"在转视角"。
  if (!downPoint) return
  const moved = Math.hypot(event.clientX - downPoint.x, event.clientY - downPoint.y)
  downPoint = null
  if (moved > 4) return

  const object = pickAt(event.clientX, event.clientY)
  if (!object) return
  const data = object.userData
  if (data.kind === 'shelf') emit('select-shelf', data)
  else if (data.kind === 'block') emit('select-block', data.block)
}

function animate(time) {
  frame = requestAnimationFrame(animate)
  controls?.update()
  pulse(time)
  projectLabels()
  renderer?.render(scene, camera)
}

onMounted(() => {
  if (!canvasHost.value) return
  scene = new THREE.Scene()
  scene.background = new THREE.Color(BG)

  camera = new THREE.OrthographicCamera(-600, 600, 400, -400, 0.1, 5000)

  renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false })
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
  canvasHost.value.appendChild(renderer.domElement)

  // 三点光：环境光打底、主光从东南上方来、补光压暗部。不用阴影 ——
  // 参考图的空间感来自体块与描边，投影会把浅色模型糊成一片。
  scene.add(new THREE.HemisphereLight(0xffffff, 0x2a2a28, 1.15))
  const key = new THREE.DirectionalLight(0xffffff, 1.55)
  key.position.set(700, 1100, 900)
  scene.add(key)
  const fill = new THREE.DirectionalLight(0xffffff, 0.45)
  fill.position.set(-600, 400, -500)
  scene.add(fill)

  controls = new OrbitControls(camera, renderer.domElement)
  controls.enableDamping = true
  controls.dampingFactor = 0.08
  controls.minPolarAngle = 0.18
  controls.maxPolarAngle = Math.PI / 2.15
  controls.enablePan = true
  controls.screenSpacePanning = true
  controls.zoomSpeed = 0.9

  raycaster = new THREE.Raycaster()
  pointer = new THREE.Vector2()

  observer = new ResizeObserver(onResize)
  observer.observe(canvasHost.value)

  renderer.domElement.addEventListener('pointerdown', onPointerDown)
  renderer.domElement.addEventListener('pointerup', onPointerUp)
  renderer.domElement.addEventListener('pointermove', onPointerMove)
  renderer.domElement.addEventListener('pointerleave', onPointerLeave)

  ready.value = true
  buildAll()
  onResize()
  frame = requestAnimationFrame(animate)
})

onBeforeUnmount(() => {
  cancelAnimationFrame(frame)
  observer?.disconnect()
  renderer?.domElement.removeEventListener('pointerdown', onPointerDown)
  renderer?.domElement.removeEventListener('pointerup', onPointerUp)
  renderer?.domElement.removeEventListener('pointermove', onPointerMove)
  renderer?.domElement.removeEventListener('pointerleave', onPointerLeave)
  clearScene()
  controls?.dispose()
  renderer?.dispose()
  renderer = null
  scene = null
})

// 数据换了才重建几何；楼层与整馆切换只走 updateView，相机姿态保持不变。
watch(() => props.floors, buildAll, { deep: false })
watch(
  () => [props.activeLevel, props.mode],
  () => updateView(false),
)
watch(
  () => props.viewAngle,
  (value) => {
    viewAngleState = value === 'top' ? 'top' : 'iso'
    frameCamera(viewAngleState)
  },
)
watch(
  () => props.resetSignal,
  () => frameCamera(viewAngleState),
)
watch(() => props.highlight, applyHighlight, { deep: true })
</script>

<template>
  <div ref="rootRef" class="map-scene">
    <div ref="canvasHost" class="map-canvas"></div>
    <div ref="labelHost" class="map-labels" aria-hidden="true"></div>
    <div ref="tooltipRef" class="map-tooltip" role="tooltip"></div>
    <div v-if="!ready" class="map-loading">正在生成三维布局…</div>
  </div>
</template>

<style scoped>
.map-scene {
  position: relative;
  width: 100%;
  height: 100%;
  min-height: 420px;
  overflow: hidden;
  background: var(--dh-bg-scene);
  border-radius: var(--radius-lg);
}

.map-canvas {
  position: absolute;
  inset: 0;
}

.map-canvas :deep(canvas) {
  display: block;
  width: 100%;
  height: 100%;
  cursor: grab;
}

.map-canvas :deep(canvas:active) {
  cursor: grabbing;
}

.map-labels {
  position: absolute;
  inset: 0;
  pointer-events: none;
}

.map-loading {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  color: var(--dh-text-muted);
  font-size: var(--text-sm);
}

.map-tooltip {
  position: absolute;
  top: 0;
  left: 0;
  z-index: 4;
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 148px;
  max-width: 220px;
  padding: 8px 10px;
  border: 1px solid rgb(255 255 255 / 12%);
  border-radius: 8px;
  background: rgb(28 29 31 / 93%);
  color: var(--dh-text-scene);
  box-shadow: 0 4px 16px rgb(0 0 0 / 28%);
  pointer-events: none;
  opacity: 0;
  transition: opacity 100ms linear;
}

.map-tooltip.is-visible {
  opacity: 1;
}
</style>

<style>
/* 标签是运行时插进 DOM 的，拿不到 scoped 的 data-v 属性，所以写成全局 + 前缀限定。 */
.map-label {
  position: absolute;
  top: 0;
  left: 0;
  font-family: var(--font-sans);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  pointer-events: none;
  -webkit-font-smoothing: antialiased;
  transition: opacity 120ms linear;
}

/* 分类标签：细字重 + 淡副行，避免两行粗字压在色块上显得臃肿。 */
.map-label--zone {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  font-size: 12px;
  font-weight: 500;
  letter-spacing: 0.02em;
  color: var(--dh-scene-label);
  text-shadow: 0 0 4px rgb(255 255 255 / 60%);
}

.map-label--zone b {
  font-weight: 500;
}

.map-label--zone small {
  font-size: 9px;
  font-weight: 400;
  letter-spacing: 0.01em;
  opacity: 0.78;
  /* 主行的白描边是为了压住书架，副行在浅色块上不需要 —— 叠上去会把小字冲得发虚。 */
  text-shadow: none;
}

/* 少儿这类没有分类号的功能区：细琥珀描边，不再用实心色块。 */
.map-label--zone.is-special b {
  padding: 0 6px;
  border-radius: 999px;
  background: rgb(217 164 65 / 18%);
  box-shadow: inset 0 0 0 1px rgb(217 164 65 / 55%);
  color: var(--dh-scene-badge);
  text-shadow: none;
}

.map-label--floor {
  font-size: 14px;
  font-weight: 500;
  letter-spacing: 0.16em;
  color: var(--dh-text-scene-muted);
}

/* 四方徽标贴在楼板外沿：细底 + 细边，四色区分方向但不再做成厚胶囊。 */
.map-label--compass {
  padding: 2px 8px;
  border: 1px solid rgb(255 255 255 / 12%);
  border-radius: 999px;
  background: rgb(23 24 26 / 62%);
  font-size: 11px;
  font-weight: 500;
  letter-spacing: 0.06em;
  color: var(--dh-text-scene-muted);
}

.map-label--compass.compass--east {
  color: var(--dh-compass-east);
  border-color: rgb(232 184 120 / 38%);
}

.map-label--compass.compass--west {
  color: var(--dh-compass-west);
  border-color: rgb(147 188 217 / 38%);
}

.map-label--compass.compass--north {
  color: var(--dh-compass-north);
  border-color: rgb(157 201 170 / 38%);
}

.map-label--compass.compass--south {
  color: var(--dh-compass-south);
  border-color: rgb(219 161 154 / 38%);
}

/* 功能区（备考联盟区、中日文化交流中心、西侧展区）：轻底 + 细边。 */
.map-label--special {
  padding: 1px 7px;
  border: 1px solid rgb(255 255 255 / 10%);
  border-radius: 999px;
  background: rgb(23 24 26 / 62%);
  color: var(--dh-scene-special);
  font-size: 10px;
  font-weight: 500;
  letter-spacing: 0.02em;
}

.map-label--room,
.map-label--amenity {
  font-size: 9px;
  font-weight: 400;
  color: var(--dh-scene-room);
  letter-spacing: 0.04em;
}

.map-tooltip strong {
  font-size: 11px;
  font-weight: 500;
  letter-spacing: 0.01em;
}

.map-tooltip__where,
.map-tooltip__meta {
  font-size: 10px;
  color: var(--dh-scene-tooltip);
}

.map-tooltip__meta {
  color: var(--dh-scene-tooltip-meta);
}
</style>
