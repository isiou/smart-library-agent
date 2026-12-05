<script setup>
/** 馆藏布局的三维示意场景（v5.1 直角化手动描点） */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import {
  FLOOR_GAP,
  PLAN_WIDTH,
  SLAB_THICKNESS,
  outlinePoints,
  planBounds,
  planHeight,
  polygonArea,
  polygonToPlan,
  uvToPlan,
} from './floorGeometry'
import { LAYOUT_SCENE_COLORS as SCENE } from '../../utils/chartTheme'
import { prefersReducedMotion } from '../../utils/motion'

const props = defineProps({
  /** 四层 v5.1 平面（来自 /api/v1/layout/floors 的 floors） */
  floors: { type: Array, default: () => [] },
  /** 当前楼层；整馆视角下用来强调其中一层 */
  activeLevel: { type: Number, default: 2 },
  /** `floor` 只看一层；`building` 四层竖向展开 */
  mode: { type: String, default: 'floor' },
  /** 定位/选中结果：书架段 ids、锚点与状态 */
  highlight: { type: Object, default: null },
  /** 分区在馆册数：zone id → 册数，用于悬停提示 */
  zoneCounts: { type: Object, default: () => ({}) },
  /** 'iso' 轴测 | 'top' 俯视 */
  viewAngle: { type: String, default: 'iso' },
  /** 递增即把相机拉回当前预设视角 */
  resetSignal: { type: Number, default: 0 },
})

const emit = defineEmits(['select-feature'])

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
let floorGroups = []
let labels = []
let raycaster = null
let pointer = null
let downPoint = null
let hoverGroup = null
let hoverKey = ''
let locatorGroup = null
let locatorLabel = null
let locatorMaterial = null
let viewAngleState = props.viewAngle === 'top' ? 'top' : 'iso'

const BG = SCENE.bg
const EDGE = SCENE.edge
const reducedMotion = prefersReducedMotion()

/** 整馆视角只保留楼层名与定位标签，避免四层书架段文字重叠 */
const BUILDING_LABEL_KINDS = new Set(['floor', 'locator'])

/** 标签遮挡时保留优先级更高的一类，先排定位与楼层，再排分区 */
const LABEL_PRIORITY = { locator: 0, floor: 1, compass: 2, open: 3, zone: 4 }

const TYPE_LABEL = {
  'collection-shelf': '分类书架区',
  'periodical-shelf': '期刊架',
  'new-arrivals-display': '新书展示架',
  'study-zone': '备考空间',
  'shelf-cluster': '中庭书架组',
  'furniture-cluster': '中庭设施',
  'room-label': '房间',
  toilet: '卫生间',
  circulation: '楼梯/出入口',
  'service-point': '服务点',
}

/** 格式化统计信息 */
function formatCount(value) {
  return value >= 10000 ? `${(value / 10000).toFixed(1)} 万册` : `${value} 册`
}

/** zone统计信息 */
function zoneCount(key) {
  const value = props.zoneCounts?.[key]
  return typeof value === 'number' ? value : null
}

/** zoneOpacity信息 */
function zoneOpacity(type) {
  if (type === 'new-arrivals-display') return 0.78
  if (type === 'study-zone') return 0.24
  if (type === 'shelf-cluster') return 0.5
  if (type === 'furniture-cluster') return 0.38
  if (type === 'periodical-shelf' || type === 'collection-shelf') return 0.66
  return 0.5
}

/** featureDepth信息 */
function featureDepth(type) {
  if (type === 'new-arrivals-display') return 3.4
  if (type === 'study-zone') return 1.8
  if (type === 'shelf-cluster') return 1.6
  if (type === 'furniture-cluster') return 1
  return 2.4
}

/** featureLabel信息 */
function featureLabel(feature, zone) {
  if (zone) return zone.short_label || zone.label
  if (feature.type === 'service-point') return '签到点'
  return null
}

/** 判断SpecialFeature信息 */
function isSpecialFeature(feature) {
  return feature.type === 'new-arrivals-display' || feature.type === 'study-zone'
}

/** shape信息 */
function shapeFrom(points) {
  const shape = new THREE.Shape()
  points.forEach(([x, y], index) => {
    if (index === 0) shape.moveTo(x, -y)
    else shape.lineTo(x, -y)
  })
  shape.closePath()
  return shape
}

/** extrude信息 */
function extrude(shape, depth, material) {
  const geometry = new THREE.ExtrudeGeometry(shape, { depth, bevelEnabled: false })
  geometry.rotateX(-Math.PI / 2)
  return new THREE.Mesh(geometry, material)
}

/** flatGeometry信息 */
function flatGeometry(shape) {
  const geometry = new THREE.ShapeGeometry(shape)
  geometry.rotateX(-Math.PI / 2)
  return geometry
}

/** closedLine信息 */
function closedLine(points, y) {
  const vertices = [...points, points[0]].map(([x, z]) => new THREE.Vector3(x, y, z))
  return new THREE.BufferGeometry().setFromPoints(vertices)
}

/** disposeObject信息 */
function disposeObject(object) {
  object.traverse((node) => {
    node.geometry?.dispose()
    if (Array.isArray(node.material)) node.material.forEach((material) => material.dispose())
    else node.material?.dispose()
  })
}

/**
 * addLabel信息
 *
 * @param text 参数值
 * @param position 参数值
 * @param kind 参数值
 * @param parent 参数值
 * @param options 参数值
 */
function addLabel(text, position, kind, parent, options = {}) {
  const el = document.createElement('span')
  el.className = `map-label map-label--${kind}`
  if (options.className) el.classList.add(options.className)
  if (options.color) {
    const dot = document.createElement('i')
    dot.className = 'map-label__dot'
    dot.style.background = options.color
    el.appendChild(dot)
  }
  const body = document.createElement('b')
  body.textContent = text
  el.appendChild(body)
  labelHost.value?.appendChild(el)
  const rect = el.getBoundingClientRect()
  labels.push({
    el,
    position,
    kind,
    parent,
    featureId: options.featureId || null,
    width: rect.width,
    height: rect.height,
    dim: false,
  })
}

/**
 * addCompassLabel信息
 *
 * @param text 参数值
 * @param position 参数值
 * @param dir 参数值
 * @param parent 参数值
 */
function addCompassLabel(text, position, dir, parent) {
  const el = document.createElement('span')
  el.className = `map-label map-label--compass compass--${dir}`
  el.textContent = text
  labelHost.value?.appendChild(el)
  const rect = el.getBoundingClientRect()
  labels.push({
    el,
    position,
    kind: 'compass',
    parent,
    width: rect.width,
    height: rect.height,
    dim: false,
  })
}

/** facilityGeometry信息 */
function facilityGeometry(feature) {
  if (feature.type === 'toilet') return { radius: 7.5, height: 3, opacity: 0.78, color: feature.color }
  if (feature.type === 'room-label') return { radius: 4.5, height: 1.2, opacity: 0.42, color: feature.color }
  if (feature.type === 'service-point') {
    return { radius: 8.5, height: 4, opacity: 0.9, color: SCENE.amenity.service }
  }
  return { radius: 7, height: 2.6, opacity: 0.72, color: feature.color }
}

/**
 * 构建Feature信息
 *
 * @param floor 参数值
 * @param floorEntry 参数值
 * @param feature 参数值
 * @param zone 参数值
 * @param group 参数值
 * @param picks 参数值
 *
 * @returns 处理结果
 */
function buildFeature(floor, floorEntry, feature, zone, group, picks) {
  const anchor = uvToPlan(feature.anchor_uv, floor)
  const points = feature.polygon_uv ? polygonToPlan(feature.polygon_uv, floor) : []
  const area = points.length >= 3 ? polygonArea(points) : 0
  const color = new THREE.Color(feature.color || SCENE.neutral)

  if (points.length >= 3 && area > 1) {
    const opacity = zoneOpacity(feature.type)
    const depth = featureDepth(feature.type)
    const material = new THREE.MeshStandardMaterial({
      color,
      transparent: true,
      opacity,
      roughness: 0.86,
      metalness: 0,
      side: THREE.DoubleSide,
    })
    const mesh = extrude(shapeFrom(points), depth, material)
    mesh.position.y = SLAB_THICKNESS + 0.25
    const outlineColor = color.clone().multiplyScalar(0.7)
    const outline = new THREE.Line(
      closedLine(points, SLAB_THICKNESS + 0.25 + depth + 0.45),
      new THREE.LineBasicMaterial({ color: outlineColor, transparent: true, opacity: 0.78 }),
    )
    mesh.userData = { kind: 'feature', feature, zone, floor: floor.level }
    group.add(mesh)
    group.add(outline)
    picks.push(mesh)

    const entry = {
      mesh,
      outline,
      feature,
      zone,
      floor: floor.level,
      baseColor: color.clone(),
      baseOpacity: opacity,
      baseOutlineColor: outlineColor.clone(),
      baseOutlineOpacity: 0.78,
    }
    floorEntry.featureEntries.push(entry)

    const text = featureLabel(feature, zone)
    if (text && area >= 3000 && anchor) {
      addLabel(text, new THREE.Vector3(anchor[0], SLAB_THICKNESS + depth + 9, anchor[1]), 'zone', group, {
        color: feature.color,
        className: isSpecialFeature(feature) ? 'is-special' : '',
        featureId: feature.id,
      })
    }
    return entry
  }

  if (!anchor) return null
  const facility = facilityGeometry(feature)
  const material = new THREE.MeshStandardMaterial({
    color: new THREE.Color(facility.color || feature.color || SCENE.neutral),
    transparent: true,
    opacity: facility.opacity,
    roughness: 0.8,
    metalness: 0,
  })
  const mesh = new THREE.Mesh(
    new THREE.CylinderGeometry(facility.radius, facility.radius, facility.height, 20),
    material,
  )
  mesh.position.set(anchor[0], SLAB_THICKNESS + facility.height / 2 + 0.4, anchor[1])
  mesh.userData = { kind: 'feature', feature, zone, floor: floor.level }
  group.add(mesh)
  picks.push(mesh)

  const entry = {
    mesh,
    outline: null,
    feature,
    zone,
    floor: floor.level,
    baseColor: material.color.clone(),
    baseOpacity: facility.opacity,
    baseOutlineColor: null,
    baseOutlineOpacity: 0,
    facility,
  }
  floorEntry.featureEntries.push(entry)
  return entry
}

/**
 * 构建Floor信息
 *
 * @param floor 参数值
 *
 * @returns 处理结果
 */
function buildFloor(floor) {
  const group = new THREE.Group()
  const picks = []
  const slabMaterial = new THREE.MeshStandardMaterial({
    color: SCENE.slab,
    roughness: 0.92,
    metalness: 0,
  })
  const outline = outlinePoints(floor.footprint_uv, floor)
  const entry = { level: floor.level, group, picks, slabMaterial, featureEntries: [] }
  if (outline.length < 3) return entry

  group.name = `XUJC-F${floor.level}`
  const slab = extrude(shapeFrom(outline), SLAB_THICKNESS, slabMaterial)
  group.add(slab)
  group.add(
    new THREE.LineSegments(
      new THREE.EdgesGeometry(slab.geometry, 25),
      new THREE.LineBasicMaterial({ color: EDGE, transparent: true, opacity: 0.9 }),
    ),
  )

  for (const area of floor.open_areas || []) {
    const points = polygonToPlan(area.polygon_uv, floor)
    if (points.length < 3 || polygonArea(points) < 1) continue
    const fill = new THREE.Mesh(
      flatGeometry(shapeFrom(points)),
      new THREE.MeshBasicMaterial({
        color: SCENE.openFill,
        transparent: true,
        opacity: 0.16,
        depthWrite: false,
        side: THREE.DoubleSide,
      }),
    )
    fill.position.y = SLAB_THICKNESS + 0.7
    fill.renderOrder = 1
    group.add(fill)
    const line = new THREE.Line(
      closedLine(points, SLAB_THICKNESS + 1.05),
      new THREE.LineDashedMaterial({
        color: SCENE.openEdge,
        transparent: true,
        opacity: 0.82,
        dashSize: 16,
        gapSize: 10,
      }),
    )
    line.computeLineDistances()
    group.add(line)
    const bounds = planBounds(points)
    if (bounds) {
      addLabel(
        area.label,
        new THREE.Vector3(bounds.centerX, SLAB_THICKNESS + 16, bounds.centerY + 62),
        'open',
        group,
      )
    }
  }

  const zoneById = new Map((floor.zones || []).map((zone) => [zone.id, zone]))
  for (const feature of floor.features || []) {
    const zone = feature.semantic_zone_id ? zoneById.get(feature.semantic_zone_id) || null : null
    buildFeature(floor, entry, feature, zone, group, picks)
  }

  const bounds = planBounds(outline)
  if (bounds) {
    addLabel(
      `${floor.level}F · ${floor.name}`,
      new THREE.Vector3(bounds.centerX, SLAB_THICKNESS + 128, bounds.centerY),
      'floor',
      group,
    )
  }

  const height = planHeight(floor)
  const compass = [
    ['东区', PLAN_WIDTH / 2, -26, 'east'],
    ['西区', PLAN_WIDTH / 2, height + 26, 'west'],
    ['北区', -30, height / 2, 'north'],
    ['南区', PLAN_WIDTH + 30, height / 2, 'south'],
  ]
  for (const [text, x, y, dir] of compass) {
    addCompassLabel(text, new THREE.Vector3(x, SLAB_THICKNESS + 6, y), dir, group)
  }
  return entry
}

/** 清空HoverOverlay信息 */
function clearHoverOverlay() {
  if (hoverGroup) {
    hoverGroup.parent?.remove(hoverGroup)
    disposeObject(hoverGroup)
    hoverGroup = null
  }
}

/** 清空Hover信息 */
function clearHover() {
  clearHoverOverlay()
  hoverKey = ''
  tooltipRef.value?.classList.remove('is-visible')
}

/**
 * 清空Locator信息
 */
function clearLocator() {
  if (locatorGroup) {
    locatorGroup.parent?.remove(locatorGroup)
    disposeObject(locatorGroup)
    locatorGroup = null
  }
  locatorMaterial = null
  if (locatorLabel) {
    locatorLabel.el.remove()
    labels = labels.filter((item) => item !== locatorLabel)
    locatorLabel = null
  }
}

/** 清空Scene信息 */
function clearScene() {
  clearHover()
  clearLocator()
  for (const entry of floorGroups) {
    scene.remove(entry.group)
    disposeObject(entry.group)
  }
  floorGroups = []
  for (const label of labels) label.el.remove()
  labels = []
}

/** visibleEntries信息 */
function visibleEntries() {
  return props.mode === 'building'
    ? floorGroups
    : floorGroups.filter((entry) => entry.level === props.activeLevel)
}

/** 构建信息 */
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

/**
 * 更新View信息
 *
 * @param initial 参数值
 */
function updateView(initial = false) {
  if (!floorGroups.length) return
  const levels = floorGroups.map((entry) => entry.level).sort((a, b) => a - b)
  const shown = new Set(visibleEntries().map((entry) => entry.level))
  for (const entry of floorGroups) {
    entry.group.visible = shown.has(entry.level)
    entry.group.position.y = props.mode === 'building' ? levels.indexOf(entry.level) * FLOOR_GAP : 0
    const emphasis = props.mode === 'building' ? entry.level === props.activeLevel : true
    entry.slabMaterial.color.setHex(emphasis ? SCENE.slab : SCENE.slabDim)
  }
  clearHover()
  updateLocator()
  if (initial) frameCamera(viewAngleState)
  else fitFrustum()
  // 页面隐藏或 rAF 被节流时也要立刻收掉隐藏层标签；否则首帧会把四层标签叠在一起
  projectLabels()
}

/**
 * fitFrustum信息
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
  if (halfW / halfH < aspect) halfW = halfH * aspect
  else halfH = halfW / aspect

  camera.left = -halfW
  camera.right = halfW
  camera.top = halfH
  camera.bottom = -halfH
  const right = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 0)
  const up = new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld, 1)
  camera.position.addScaledVector(right, (minX + maxX) / 2).addScaledVector(up, (minY + maxY) / 2)
  controls?.target.addScaledVector(right, (minX + maxX) / 2).addScaledVector(up, (minY + maxY) / 2)
  camera.updateProjectionMatrix()
  camera.updateMatrixWorld(true)
}

/**
 * frameCamera信息
 *
 * @param preset 参数值
 */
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
    camera.position.set(center.x, center.y + span * 1.7, center.z + span * 0.001)
  } else {
    camera.position.set(center.x + span * 0.7, center.y + span * 1.32, center.z + span * 1.0)
  }
  camera.lookAt(center)
  controls.target.copy(center)
  controls.update()
  fitFrustum()
}

/**
 * 应用Highlight信息
 */
function applyHighlight() {
  const target = props.highlight
  const wanted = new Set(target?.featureIds || [])
  const focusId = target?.focusFeatureId || null
  for (const label of labels) {
    if (label.kind === 'zone') label.dim = Boolean(target && wanted.size) && !wanted.has(label.featureId)
  }
  for (const entry of floorGroups) {
    for (const item of entry.featureEntries) {
      const on = wanted.has(item.feature.id)
      if (!target || !wanted.size) {
        item.mesh.material.color.copy(item.baseColor)
        item.mesh.material.opacity = item.baseOpacity
        if (item.outline) {
          item.outline.material.color.copy(item.baseOutlineColor)
          item.outline.material.opacity = item.baseOutlineOpacity
        }
        continue
      }
      if (on) {
        item.mesh.material.color.copy(item.baseColor)
        item.mesh.material.opacity = Math.min(0.9, item.baseOpacity + 0.18)
        if (item.outline) {
          item.outline.material.color.setHex(SCENE.hoverEdge)
          item.outline.material.opacity = item.feature.id === focusId ? 1 : 0.92
        }
      } else {
        item.mesh.material.color.copy(item.baseColor).multiplyScalar(0.82)
        item.mesh.material.opacity = Math.max(0.05, item.baseOpacity * 0.24)
        if (item.outline) {
          item.outline.material.color.copy(item.baseOutlineColor)
          item.outline.material.opacity = item.baseOutlineOpacity * 0.24
        }
      }
    }
  }
  updateLocator()
  projectLabels()
}

/**
 * locator文本信息
 *
 * @param target 参数值
 * @param count 参数值
 * @param floorOnly 参数值
 *
 * @returns 处理结果
 */
function locatorText(target, count, floorOnly) {
  const shelfLike = ['collection-shelf', 'periodical-shelf', 'new-arrivals-display', 'study-zone'].includes(
    target.featureType,
  )
  const prefix =
    target.status === 'legacy_class_fallback'
      ? '分类推断'
      : target.status === 'staff_assisted'
        ? '服务台协助'
        : target.status === 'selected-zone'
          ? '分区'
          : target.status === 'selected-feature'
            ? shelfLike
              ? '书架段'
              : '图元'
            : '目录'
  const floorText = target.floor != null ? `${target.floor}F` : ''
  const zoneText = target.zoneLabel ? ` · ${target.zoneLabel}` : ''
  const rackText = target.rackLabel ? ` · ${target.rackLabel}` : ''
  const countText = count > 1 ? ` · ${count} 段` : ''
  const suffixParts = []
  if (target.status === 'legacy_class_fallback') suffixParts.push('示意')
  if (floorOnly) suffixParts.push('仅楼层')
  const suffix = suffixParts.length ? `（${suffixParts.join(' · ')}）` : ''
  return `${prefix}${floorText ? ` · ${floorText}` : ''}${zoneText}${rackText}${countText}${suffix}`
}

/**
 * 更新Locator信息
 */
function updateLocator() {
  clearLocator()
  const target = props.highlight
  if (props.mode !== 'floor' || !target) return
  if (target.floor != null && target.floor !== props.activeLevel) return

  const floor = props.floors.find((item) => item.level === props.activeLevel)
  const entry = floorGroups.find((item) => item.level === props.activeLevel && item.group.visible)
  if (!floor || !entry) return

  const anchors = (target.anchors || [])
    .map((anchor) => ({ ...anchor, point: uvToPlan(anchor.anchorUV, floor) }))
    .filter((anchor) => anchor.point)
  const floorOnly = !anchors.length
  const floorOutline = outlinePoints(floor.footprint_uv, floor)
  const floorBounds = floorOnly ? planBounds(floorOutline) : null
  if (floorOnly && !floorBounds) return

  const marker = new THREE.Group()
  locatorMaterial = new THREE.MeshBasicMaterial({
    color: SCENE.hoverEdge,
    transparent: true,
    opacity: 0.92,
    depthTest: false,
    depthWrite: false,
    side: THREE.DoubleSide,
  })
  if (floorOnly) {
    // 只到楼层时用整层轮廓描边，不在地板中央放置假架位圆点
    const line = new THREE.Line(closedLine(floorOutline, SLAB_THICKNESS + 4.2), locatorMaterial)
    line.renderOrder = 9
    marker.add(line)
  } else {
    for (const anchor of anchors) {
      const ring = new THREE.Mesh(new THREE.RingGeometry(24, 33, 48), locatorMaterial)
      ring.rotation.x = -Math.PI / 2
      ring.position.set(anchor.point[0], SLAB_THICKNESS + 4.2, anchor.point[1])
      ring.renderOrder = 9
      marker.add(ring)
      const dot = new THREE.Mesh(new THREE.CircleGeometry(5.5, 24), locatorMaterial)
      dot.rotation.x = -Math.PI / 2
      dot.position.set(anchor.point[0], SLAB_THICKNESS + 4.3, anchor.point[1])
      dot.renderOrder = 9
      marker.add(dot)
    }

    const [anchorX, anchorY] = anchors[0].point
    const poleHeight = 76
    const pole = new THREE.Mesh(new THREE.CylinderGeometry(1.8, 1.8, poleHeight, 8), locatorMaterial)
    pole.position.set(anchorX, SLAB_THICKNESS + poleHeight / 2, anchorY)
    pole.renderOrder = 9
    marker.add(pole)
    const cap = new THREE.Mesh(new THREE.SphereGeometry(3.6, 16, 12), locatorMaterial)
    cap.position.set(anchorX, SLAB_THICKNESS + poleHeight, anchorY)
    cap.renderOrder = 9
    marker.add(cap)
  }
  entry.group.add(marker)
  locatorGroup = marker

  const anchorX = floorOnly ? floorBounds.centerX : anchors[0].point[0]
  const anchorY = floorOnly ? floorBounds.centerY : anchors[0].point[1]
  const labelY = floorOnly ? SLAB_THICKNESS + 18 : SLAB_THICKNESS + 76 + 15
  const el = document.createElement('span')
  el.className = 'map-label map-label--locator'
  el.textContent = locatorText(target, floorOnly ? 0 : anchors.length, floorOnly)
  labelHost.value?.appendChild(el)
  const rect = el.getBoundingClientRect()
  locatorLabel = {
    el,
    position: new THREE.Vector3(anchorX, labelY, anchorY),
    kind: 'locator',
    parent: entry.group,
    width: rect.width,
    height: rect.height,
    dim: false,
  }
  labels.push(locatorLabel)
}

/**
 * projectLabels信息
 */
function projectLabels() {
  if (!camera || !labelHost.value) return
  const width = canvasHost.value?.clientWidth || 1
  const height = canvasHost.value?.clientHeight || 1
  const vector = new THREE.Vector3()
  const projected = []
  const highlightOn =
    props.mode === 'floor' &&
    props.highlight &&
    (props.highlight.floor == null || props.highlight.floor === props.activeLevel)
  for (const label of labels) {
    const hidden =
      !label.parent?.visible ||
      (props.mode === 'building' && !BUILDING_LABEL_KINDS.has(label.kind)) ||
      (highlightOn && ['floor', 'zone', 'open'].includes(label.kind))
    if (hidden) {
      label.el.style.opacity = '0'
      continue
    }
    vector.copy(label.position)
    label.parent?.localToWorld(vector)
    vector.project(camera)
    if (vector.z >= 1) {
      label.el.style.opacity = '0'
      continue
    }
    projected.push({
      label,
      x: (vector.x * 0.5 + 0.5) * width,
      y: (-vector.y * 0.5 + 0.5) * height,
    })
  }

  // 同一区域内有多个书架段时标签会自然靠得很近
  projected.sort((a, b) => (LABEL_PRIORITY[a.label.kind] ?? 5) - (LABEL_PRIORITY[b.label.kind] ?? 5))
  const zoneRects = projected
    .filter((item) => item.label.kind === 'zone')
    .map(({ label, x, y }) => {
      const w = label.width || label.el.offsetWidth || 40
      const h = label.height || label.el.offsetHeight || 18
      return { left: x - w / 2, right: x + w / 2, top: y - h / 2, bottom: y + h / 2 }
    })
  const occupied = []
  for (const item of projected) {
    const { label, x, y } = item
    const w = label.width || label.el.offsetWidth || 40
    const h = label.height || label.el.offsetHeight || 18
    const rect = { left: x - w / 2, right: x + w / 2, top: y - h / 2, bottom: y + h / 2 }
    let blocked = false
    if (label.kind === 'zone') {
      blocked = occupied.some(
        (area) =>
          rect.left < area.right &&
          rect.right > area.left &&
          rect.top < area.bottom &&
          rect.bottom > area.top,
      )
    } else if (label.kind === 'floor') {
      // 楼层名让位于分区名：短标签更具体，楼层仍由页签标示
      blocked = zoneRects.some(
        (area) =>
          rect.left < area.right &&
          rect.right > area.left &&
          rect.top < area.bottom &&
          rect.bottom > area.top,
      )
    }
    if (!blocked) occupied.push(rect)
    label.el.style.transform = `translate(-50%, -50%) translate(${x}px, ${y}px)`
    label.el.style.opacity = blocked ? '0' : label.dim ? '0.28' : '1'
  }
}

/**
 * tooltip信息
 *
 * @param data 参数值
 *
 * @returns 处理结果
 */
function tooltipFor(data) {
  const { feature, zone } = data
  const title = feature.label
  const label = zone?.short_label || zone?.label || ''
  const subject =
    zone?.subject && zone.subject !== label && zone.subject !== zone.label && zone.subject !== '用户新增分组'
      ? ` · ${zone.subject}`
      : ''
  const where = zone ? `${label}${subject}` : TYPE_LABEL[feature.type] || '图元'
  const count = zone ? zoneCount(zone.id) : null
  return { title, where, meta: count !== null && count > 0 ? `在馆约 ${formatCount(count)}` : '' }
}

/**
 * 构建HoverOverlay信息
 *
 * @param data 参数值
 */
function buildHoverOverlay(data) {
  clearHoverOverlay()
  const floor = props.floors.find((item) => item.level === data.floor)
  const entry = floorGroups.find((item) => item.level === data.floor)
  if (!floor || !entry) return
  const group = new THREE.Group()
  const points = data.feature.polygon_uv ? polygonToPlan(data.feature.polygon_uv, floor) : []
  if (points.length >= 3) {
    const fill = new THREE.Mesh(
      flatGeometry(shapeFrom(points)),
      new THREE.MeshBasicMaterial({
        color: SCENE.hoverFill,
        transparent: true,
        opacity: 0.18,
        depthWrite: false,
        side: THREE.DoubleSide,
      }),
    )
    fill.position.y = SLAB_THICKNESS + 4.1
    group.add(fill)
    group.add(
      new THREE.Line(
        closedLine(points, SLAB_THICKNESS + 4.4),
        new THREE.LineBasicMaterial({
          color: SCENE.hoverEdge,
          transparent: true,
          opacity: 0.95,
          depthTest: false,
        }),
      ),
    )
  } else {
    const anchor = uvToPlan(data.feature.anchor_uv, floor)
    if (!anchor) return
    const radius = (data.facility?.radius || 7) + 7
    const ring = new THREE.Mesh(
      new THREE.RingGeometry(radius, radius + 4, 36),
      new THREE.MeshBasicMaterial({
        color: SCENE.hoverEdge,
        transparent: true,
        opacity: 0.95,
        depthTest: false,
        side: THREE.DoubleSide,
      }),
    )
    ring.rotation.x = -Math.PI / 2
    ring.position.set(anchor[0], SLAB_THICKNESS + 3.6, anchor[1])
    group.add(ring)
  }
  group.renderOrder = 7
  entry.group.add(group)
  hoverGroup = group
}

/**
 * 显示Hover信息
 *
 * @param data 参数值
 * @param clientX 参数值
 * @param clientY 参数值
 */
function showHover(data, clientX, clientY) {
  const key = `${data.floor}:${data.feature.id}`
  if (key !== hoverKey) {
    hoverKey = key
    buildHoverOverlay(data)
    const tip = tooltipRef.value
    if (tip) {
      const info = tooltipFor(data)
      const title = document.createElement('strong')
      title.textContent = info.title
      const where = document.createElement('span')
      where.className = 'map-tooltip__where'
      where.textContent = info.where
      if (info.meta) {
        const meta = document.createElement('span')
        meta.className = 'map-tooltip__meta'
        meta.textContent = info.meta
        tip.replaceChildren(title, where, meta)
      } else {
        tip.replaceChildren(title, where)
      }
    }
  }

  const tip = tooltipRef.value
  if (!tip) return
  const rect = rootRef.value.getBoundingClientRect()
  const x = Math.max(8, Math.min(clientX - rect.left + 14, rect.width - 270))
  const y = Math.max(8, Math.min(clientY - rect.top + 14, rect.height - 110))
  tip.style.transform = `translate(${x}px, ${y}px)`
  tip.classList.add('is-visible')
}

/** 抽取信息 */
function pickAt(clientX, clientY) {
  if (!canvasHost.value || !raycaster) return null
  const rect = canvasHost.value.getBoundingClientRect()
  pointer.x = ((clientX - rect.left) / rect.width) * 2 - 1
  pointer.y = -((clientY - rect.top) / rect.height) * 2 + 1
  raycaster.setFromCamera(pointer, camera)
  const targets = visibleEntries().flatMap((entry) => entry.picks)
  const hits = raycaster.intersectObjects(targets, false)
  return hits.length ? hits[0].object.userData : null
}

/** PointerMove信息 */
function onPointerMove(event) {
  if (event.buttons !== 0) {
    clearHover()
    return
  }
  const data = pickAt(event.clientX, event.clientY)
  if (!data) clearHover()
  else showHover(data, event.clientX, event.clientY)
}

/** PointerLeave信息 */
function onPointerLeave() {
  clearHover()
}

/** Resize信息 */
function onResize() {
  if (!renderer || !camera || !canvasHost.value) return
  const width = canvasHost.value.clientWidth
  const height = canvasHost.value.clientHeight
  if (!width || !height) return
  renderer.setSize(width, height, false)
  fitFrustum()
}

/** PointerDown信息 */
function onPointerDown(event) {
  downPoint = { x: event.clientX, y: event.clientY }
}

/** PointerUp信息 */
function onPointerUp(event) {
  if (!downPoint) return
  const moved = Math.hypot(event.clientX - downPoint.x, event.clientY - downPoint.y)
  downPoint = null
  if (moved > 4) return
  const data = pickAt(event.clientX, event.clientY)
  if (!data) return
  emit('select-feature', { feature: data.feature, zone: data.zone, floor: data.floor })
}

/** animate信息 */
function animate(time) {
  frame = requestAnimationFrame(animate)
  controls?.update()
  if (!reducedMotion && locatorMaterial) {
    locatorMaterial.opacity = 0.74 + Math.sin(time / 420) * 0.18
  }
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

  scene.add(new THREE.HemisphereLight(SCENE.light, SCENE.hemiGround, 1.15))
  const key = new THREE.DirectionalLight(SCENE.light, 1.55)
  key.position.set(700, 1100, 900)
  scene.add(key)
  const fill = new THREE.DirectionalLight(SCENE.light, 0.45)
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

/** 三维场景对读屏的替代文本：canvas 内容读屏不可见，必须由容器声明它"是什么" */
const sceneLabel = computed(() => {
  if (props.mode === 'building') {
    return `整馆三维布局，共 ${props.floors.length} 层`
  }
  const floor = props.floors.find((item) => item.level === props.activeLevel)
  const parts = [floor?.name ? `${floor.name}平面布局` : `第 ${props.activeLevel} 层平面布局`]
  const hl = props.highlight
  if (hl?.zoneLabel) parts.push(`当前定位 ${hl.zoneLabel}`)
  if (hl?.rackLabel) parts.push(`目录架号 ${hl.rackLabel}`)
  return parts.join('，')
})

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
  <div ref="rootRef" class="map-scene" role="img" :aria-label="sceneLabel">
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
  gap: 3px;
  min-width: 150px;
  max-width: 260px;
  padding: 9px 11px;
  border: 1px solid rgb(255 255 255 / 12%);
  border-radius: var(--radius-md);
  background: rgb(28 29 31 / 94%);
  color: var(--dh-text-scene);
  box-shadow: 0 4px 16px rgb(0 0 0 / 28%);
  pointer-events: none;
  opacity: 0;
  transition: opacity var(--duration-fast) linear;
}

.map-tooltip.is-visible {
  opacity: 1;
}
</style>

<style>
/** 标签由运行时插入 DOM，拿不到 scoped 的 data-v 属性 */
.map-label {
  position: absolute;
  top: 0;
  left: 0;
  font-family: var(--font-sans);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  pointer-events: none;
  -webkit-font-smoothing: antialiased;
  /** 首帧默认不可见；projectLabels() 会给可见标签写 inline opacity:1， */
  opacity: 0;
  transition: opacity var(--duration-fast) linear;
}

.map-label b {
  font-weight: var(--weight-medium);
}

.map-label__dot {
  width: 6px;
  height: 6px;
  flex-shrink: 0;
  border-radius: 50%;
}

.map-label--zone {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 7px;
  border: 1px solid rgb(27 28 30 / 12%);
  border-radius: 999px;
  background: rgb(255 255 255 / 86%);
  color: var(--dh-scene-label);
  font-size: 11px;
  font-weight: var(--weight-medium);
  letter-spacing: 0.01em;
  box-shadow: 0 1px 3px rgb(27 28 30 / 12%);
}

.map-label--zone.is-special {
  border-color: rgb(217 164 65 / 55%);
  background: rgb(255 248 232 / 94%);
  color: var(--dh-scene-badge);
}

.map-label--open {
  padding: 1px 7px;
  border: 1px dashed rgb(107 97 83 / 48%);
  border-radius: 999px;
  color: var(--dh-scene-room);
  font-size: 10px;
  letter-spacing: 0.04em;
}

.map-label--floor {
  font-size: 15px;
  font-weight: var(--weight-medium);
  letter-spacing: 0.16em;
  color: var(--dh-scene-label);
  text-shadow: 0 0 6px rgb(255 255 255 / 76%);
}

.map-label--locator {
  z-index: 3;
  padding: 5px 11px;
  border: 1px solid var(--dh-on-accent-gold-border);
  border-radius: 999px;
  background: var(--dh-accent-gold);
  color: var(--dh-on-accent-gold);
  font-size: 12px;
  font-weight: var(--weight-semibold);
  letter-spacing: 0.01em;
  box-shadow: 0 4px 14px rgb(0 0 0 / 35%);
}

.map-label--locator::after {
  content: '';
  position: absolute;
  left: 50%;
  bottom: -4px;
  width: 8px;
  height: 8px;
  background: inherit;
  border-right: 1px solid rgb(27 28 30 / 16%);
  border-bottom: 1px solid rgb(27 28 30 / 16%);
  transform: translateX(-50%) rotate(45deg);
}

.map-label--compass {
  padding: 2px 8px;
  border: 1px solid rgb(255 255 255 / 12%);
  border-radius: 999px;
  background: rgb(23 24 26 / 62%);
  font-size: var(--text-2xs);
  font-weight: var(--weight-medium);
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

.map-tooltip strong {
  font-size: var(--text-2xs);
  font-weight: var(--weight-medium);
  letter-spacing: 0.01em;
}

.map-tooltip__where,
.map-tooltip__meta {
  font-size: var(--text-2xs);
  line-height: 1.55;
  color: var(--dh-scene-tooltip);
}

.map-tooltip__meta {
  color: var(--dh-scene-tooltip-meta);
}
</style>
