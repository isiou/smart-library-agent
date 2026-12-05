// 馆藏布局的几何守卫（v5.1 直角化手动描点模型）
import fs from 'node:fs'
import path from 'node:path'

import {
  PLAN_WIDTH,
  bboxToPlan,
  outlinePoints,
  planBounds,
  planHeight,
  polygonArea,
  polygonToPlan,
  uvToPlan,
} from '../src/components/layout-map/floorGeometry.js'

const root = path.resolve(import.meta.dirname, '..')
const layoutPath = path.join(root, '..', 'backend', 'resources', 'library_layout.json')
const layout = JSON.parse(fs.readFileSync(layoutPath, 'utf8'))
const floors = layout.floors || []
const failures = []

/** 检查UV信息 */
function checkUV(point, where) {
  if (!Array.isArray(point) || point.length !== 2) {
    failures.push(`${where} 不是 [u,v]`)
    return false
  }
  if (!point.every((value) => Number.isFinite(value) && value >= 0 && value <= 1)) {
    failures.push(`${where} 越出 [0,1]：${JSON.stringify(point)}`)
    return false
  }
  return true
}

/**
 * 检查Ring信息
 *
 * @param ring 参数值
 * @param where 参数值
 *
 * @returns 处理结果
 */
function checkRing(ring, where) {
  if (!Array.isArray(ring) || ring.length < 3) {
    failures.push(`${where} 至少需要 3 个点`)
    return false
  }
  let ok = ring.every((point, index) => checkUV(point, `${where}[${index}]`))
  if (ok && polygonArea(ring) <= 0) {
    failures.push(`${where} 面积为 0`)
    ok = false
  }
  return ok
}

/** 判断Orthogonal信息 */
function isOrthogonal(ring) {
  return ring.every((point, index) => {
    const other = ring[(index + 1) % ring.length]
    return point[0] === other[0] || point[1] === other[1]
  })
}

/**
 * 检查SourceRing信息
 *
 * @param ring 参数值
 * @param where 参数值
 *
 * @returns 处理结果
 */
function checkSourceRing(ring, where) {
  if (!Array.isArray(ring) || ring.length < 4) {
    failures.push(`${where} 至少需要 4 个点`)
    return false
  }
  let ok = true
  for (const [index, point] of ring.entries()) {
    if (!Array.isArray(point) || point.length !== 2) {
      failures.push(`${where}[${index}] 不是 [x,y]`)
      ok = false
      continue
    }
    if (!point.every((value) => Number.isFinite(value) && Number.isInteger(value))) {
      failures.push(`${where}[${index}] 没有吸附到整数网格：${JSON.stringify(point)}`)
      ok = false
    }
    const next = ring[(index + 1) % ring.length]
    if (point[0] === next[0] && point[1] === next[1]) {
      failures.push(`${where}[${index}] 与下一点重复`)
      ok = false
    }
  }
  if (ok && !isOrthogonal(ring)) failures.push(`${where} 存在斜边，不是直角轮廓`)
  if (ok && polygonArea(ring) <= 0) failures.push(`${where} 面积为 0`)
  return ok
}

/**
 * pointPolygon信息
 *
 * @param point 参数值
 * @param ring 参数值
 *
 * @returns 处理结果
 */
function pointInPolygon(point, ring) {
  const [x, y] = point
  let inside = false
  for (let index = 0; index < ring.length; index += 1) {
    const [x1, y1] = ring[index]
    const [x2, y2] = ring[(index + 1) % ring.length]
    if (y1 > y !== y2 > y) {
      const crossX = ((x2 - x1) * (y - y1)) / (y2 - y1) + x1
      if (x < crossX) inside = !inside
    }
  }
  return inside
}

/**
 * 检查Projected信息
 *
 * @param points 参数值
 * @param floor 参数值
 * @param where 参数值
 */
function checkProjected(points, floor, where) {
  if (!points.length) {
    failures.push(`${where} 无法换算到平面坐标`)
    return
  }
  const height = planHeight(floor)
  for (const [x, y] of points) {
    if (x < -1e-6 || x > PLAN_WIDTH + 1e-6 || y < -1e-6 || y > height + 1e-6) {
      failures.push(`${where} 投影越出画布：${JSON.stringify([x, y])}`)
      return
    }
  }
  const bounds = planBounds(points)
  if (!bounds || bounds.width <= 0 || bounds.height <= 0) failures.push(`${where} 投影包围盒退化`)
}

if (layout.schemaVersion !== '5.1.0') {
  failures.push(`数据结构版本应为 5.1.0，实际 ${layout.schemaVersion}`)
}
if (layout.geometryAudit?.status !== 'passed') {
  failures.push(`几何审计未通过：${layout.geometryAudit?.status}`)
}
if ((layout.geometryAudit?.issues || []).length) {
  failures.push(`几何审计仍有 ${layout.geometryAudit.issues.length} 个问题`)
}
if (floors.length !== 4) failures.push(`应建模 4 层，实际 ${floors.length} 层`)

const floorById = new Map()
const floorByNumber = new Map()
const zonesById = new Map()
const featuresById = new Map()
const classCodes = new Map()
let activeZoneCount = 0
const auditByFloor = new Map((layout.geometryAudit?.floorSummary || []).map((item) => [item.floorId, item]))

for (const floor of floors) {
  const where = `${floor.id || '(无 id)'}`
  if (floor.id !== `F${floor.floorNumber}`) failures.push(`${where} 的 id 与 floorNumber 不一致`)
  if (!Number.isInteger(floor.floorNumber) || floor.floorNumber < 2 || floor.floorNumber > 5) {
    failures.push(`${where} floorNumber 越界：${floor.floorNumber}`)
  }
  if (floorById.has(floor.id) || floorByNumber.has(floor.floorNumber)) {
    failures.push(`${where} 楼层重复`)
  }
  floorById.set(floor.id, floor)
  floorByNumber.set(floor.floorNumber, floor)

  const aspect = floor.relativePlanAspect || {}
  const ratio = Number(aspect.eastWest)
  if (!Number.isFinite(ratio) || ratio <= 0) failures.push(`${where} 缺少有效的 eastWest 比例`)
  const planFloor = { ...floor, aspect: { east_west: ratio } }
  const crop = floor.sourceCropPx || {}
  if (Number(crop.width) > 0 && Number(crop.height) > 0) {
    const expected = crop.height / crop.width
    if (Number.isFinite(ratio) && Math.abs(ratio - expected) > 1e-4) {
      failures.push(`${where} eastWest=${ratio} 与裁切框高宽比 ${expected} 不一致`)
    }
  }

  if (!checkSourceRing(floor.footprintPx, `${where} footprintPx`)) {
    // 继续检查图元，便于一次看到全部问题
  }
  const footprint = floor.footprintUV || []
  checkRing(footprint, `${where} footprintUV`)
  const outline = outlinePoints(footprint, planFloor)
  if (outline.length !== footprint.length) {
    failures.push(`${where} 有轮廓点无法换算到平面坐标`)
  } else {
    checkProjected(outline, planFloor, `${where} footprint`)
  }

  if ((floor.voids || []).length) {
    failures.push(`${where} 不应再有楼板孔洞；开敞区必须放在 openAreas 叠加层`)
  }

  const openAreas = floor.openAreas || []
  if (openAreas.length !== 1) failures.push(`${where} 应有且仅有 1 个中庭叠加区`)
  for (const area of openAreas) {
    const areaWhere = `${where} ${area.id}`
    if (!area.id) failures.push(`${where} 存在没有 id 的 openArea`)
    if (!checkSourceRing(area.sourcePolygonPx, `${areaWhere} sourcePolygonPx`)) continue
    if (!checkRing(area.polygonUV, `${areaWhere} polygonUV`)) continue
    checkProjected(polygonToPlan(area.polygonUV, planFloor), planFloor, `${areaWhere} polygon`)
    const source = area.sourcePolygonPx
    const xs = source.map((point) => point[0])
    const ys = source.map((point) => point[1])
    const width = Math.max(...xs) - Math.min(...xs)
    const height = Math.max(...ys) - Math.min(...ys)
    if (width !== 72 || height !== 106) {
      failures.push(`${areaWhere} 中庭尺寸应为 72x106，实际 ${width}x${height}`)
    }
  }

  const zoneIds = new Set()
  let floorActive = 0
  for (const zone of floor.zones || []) {
    const zoneWhere = `${where} ${zone.id}`
    if (!zone.id || zoneIds.has(zone.id) || zonesById.has(zone.id)) {
      failures.push(`${zoneWhere} 分区 id 缺失或重复`)
    }
    zoneIds.add(zone.id)
    zonesById.set(zone.id, zone)
    const ids = zone.featureIds || []
    if (ids.length) floorActive += 1
    for (const code of zone.classificationCodes || []) {
      const key = String(code).toUpperCase()
      if (classCodes.has(key)) {
        failures.push(`分类号 ${key} 同时属于 ${classCodes.get(key)} 与 ${zone.id}`)
      } else {
        classCodes.set(key, zone.id)
      }
    }
  }
  activeZoneCount += floorActive

  for (const feature of floor.features || []) {
    const featureWhere = `${where} ${feature.id || '(无 id)'}`
    if (!feature.id || featuresById.has(feature.id)) {
      failures.push(`${featureWhere} feature id 缺失或重复`)
    }
    featuresById.set(feature.id, { feature, floor })
    if (!feature.label) failures.push(`${featureWhere} 缺少 label`)
    if (!checkSourceRing(feature.sourcePolygonPx, `${featureWhere} sourcePolygonPx`)) continue
    if (!feature.sourceAnchorPx || !pointInPolygon(feature.sourceAnchorPx, feature.sourcePolygonPx)) {
      failures.push(`${featureWhere} 源锚点不在图元内`)
    }
    if (!checkUV(feature.anchorUV, `${featureWhere} anchorUV`)) continue
    const anchorPoint = uvToPlan(feature.anchorUV, planFloor)
    if (!anchorPoint) failures.push(`${featureWhere} 锚点无法换算`)

    if (feature.bboxUV) {
      const rect = bboxToPlan(feature.bboxUV, planFloor)
      if (!rect) {
        failures.push(`${featureWhere} bboxUV 无效：${JSON.stringify(feature.bboxUV)}`)
      } else {
        const [x1, y1, x2, y2] = rect
        const [x, y] = anchorPoint || []
        if (Number.isFinite(x) && (x < x1 - 1e-6 || x > x2 + 1e-6 || y < y1 - 1e-6 || y > y2 + 1e-6)) {
          failures.push(`${featureWhere} 锚点不在 bbox 内`)
        }
      }
    }

    if (feature.polygonUV) {
      if (!checkRing(feature.polygonUV, `${featureWhere} polygonUV`)) continue
      const projected = polygonToPlan(feature.polygonUV, planFloor)
      if (projected.length !== feature.polygonUV.length) {
        failures.push(`${featureWhere} 有 polygon 点无法换算`)
      } else {
        checkProjected(projected, planFloor, `${featureWhere} polygon`)
      }
      if (Number.isFinite(feature.footprintContainmentRatio) && feature.footprintContainmentRatio < 0.999) {
        failures.push(`${featureWhere} 落在楼层轮廓内的比例只有 ${feature.footprintContainmentRatio}`)
      }
    }

    const hasShelfRange = feature.shelfStart != null || feature.shelfEnd != null
    if (hasShelfRange) {
      if (
        !Number.isInteger(feature.shelfStart) ||
        !Number.isInteger(feature.shelfEnd) ||
        feature.shelfStart > feature.shelfEnd
      ) {
        failures.push(`${featureWhere} shelfStart/shelfEnd 无效`)
      }
    } else if (/书架/.test(feature.label || '')) {
      failures.push(`${featureWhere} 标签含“书架”但没有 shelfStart/shelfEnd`)
    }

    if (feature.semanticZoneId) {
      const zone = zonesById.get(feature.semanticZoneId)
      if (!zone) {
        failures.push(`${featureWhere} 指向不存在的分区 ${feature.semanticZoneId}`)
      } else if (!(zone.featureIds || []).includes(feature.id)) {
        failures.push(`${featureWhere} 的 semanticZoneId 未被分区的 featureIds 收录`)
      }
    }
  }

  const audit = auditByFloor.get(floor.id)
  if (!audit) {
    failures.push(`${where} 缺少 geometryAudit.floorSummary`)
  } else {
    if (audit.features != null && audit.features !== floor.features?.length) {
      failures.push(`${where} 审计 feature 数与数据不一致`)
    }
    if (audit.openAreas != null && audit.openAreas !== openAreas.length) {
      failures.push(`${where} 审计 openArea 数与数据不一致`)
    }
    if (audit.zoneCount != null && audit.zoneCount !== floor.zones?.length) {
      failures.push(`${where} 审计 zone 数与数据不一致`)
    }
    if (audit.issues) failures.push(`${where} 审计仍有 ${audit.issues} 个问题`)
  }
}

// 分类兜底链路依赖这些代码；缺少任何一个时页面会静默退到“仅楼层”
for (const code of [
  'A',
  'B',
  'C',
  'D',
  'E',
  'F',
  'G',
  'H',
  'I',
  'J',
  'K',
  'N',
  'O',
  'P',
  'Q',
  'R',
  'S',
  'T',
  'TN',
  'TP',
  'TS',
  'TQ',
  'TU',
  'U',
  'V',
  'X',
  'Z',
]) {
  if (!classCodes.has(code)) failures.push(`分类兜底缺少 ${code}`)
}

for (const zoneId of [
  'F5-EXAM',
  'F5-CURRENT',
  'F5-BACK-2019-2024',
  'F5-FOREIGN',
  'F5-BACK-2013-2018',
  'F5-SOCIETY-2015',
  'F5-报纸',
]) {
  if (!zonesById.has(zoneId)) failures.push(`期刊/备考分区缺少 ${zoneId}`)
}

if (failures.length) {
  console.error('[XX] 布局几何')
  for (const failure of failures) console.error(`  - ${failure}`)
  process.exit(1)
}

const featureTotal = floors.reduce((sum, floor) => sum + (floor.features?.length || 0), 0)
const openTotal = floors.reduce((sum, floor) => sum + (floor.openAreas?.length || 0), 0)
console.log(
  `[OK] 布局几何（${floors.length} 层 / ${featureTotal} 个图元 / ${activeZoneCount} 个已描分区 / ${zonesById.size - activeZoneCount} 个空分组 / ${openTotal} 个 72x106 中庭；直角边、锚点与分类兜底一致）`,
)
