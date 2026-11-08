/**
 * v5.1 平面数据 → 三维几何的换算（纯函数，不依赖 three）。
 *
 * 数据的所有轮廓与图元都在 1px 正交网格上，但每层仍是原图裁切框内的相对坐标：
 * u 左→右（北→南），v 上→下（东→西）。每层 `aspect.east_west` 来自裁切框
 * 高度/宽度，绘图必须按它算平面高度，不能把所有楼层拉成同一个正方形。
 *
 * 场景采用 northSouth = PLAN_WIDTH 的示意单位；高度随楼层比例变化：
 * `height = PLAN_WIDTH * aspect.east_west`。不是米，也不是真实距离。
 */

export const PLAN_WIDTH = 1000

/** 楼板厚度。 */
export const SLAB_THICKNESS = 13

/** 楼层堆叠时的层间距（整馆视角）。 */
export const FLOOR_GAP = 165

/** 该层的示意平面高度；`aspect.east_west` 缺失时退回正方形。 */
export function planHeight(floor) {
  const ratio = Number(floor?.aspect?.east_west)
  return PLAN_WIDTH * (Number.isFinite(ratio) && ratio > 0 ? ratio : 1)
}

/** UV → 平面坐标；u/v 必须在 [0,1]。 */
export function uvToPlan(uv, floor) {
  if (!Array.isArray(uv) || uv.length !== 2) return null
  const [u, v] = uv
  if (![u, v].every(Number.isFinite) || u < 0 || u > 1 || v < 0 || v > 1) return null
  return [u * PLAN_WIDTH, v * planHeight(floor)]
}

/** UV 多边形 → 平面点列；闭合点保留，渲染层会按需闭合。 */
export function polygonToPlan(polygonUV, floor) {
  return (polygonUV || []).map((point) => uvToPlan(point, floor)).filter(Boolean)
}

/** UV 包围盒 → 平面矩形。 */
export function bboxToPlan(bboxUV, floor) {
  if (!Array.isArray(bboxUV) || bboxUV.length !== 4) return null
  const [u0, v0, u1, v1] = bboxUV
  if (![u0, v0, u1, v1].every(Number.isFinite)) return null
  if (u0 < 0 || v0 < 0 || u1 > 1 || v1 > 1 || u1 <= u0 || v1 <= v0) return null
  const height = planHeight(floor)
  return [u0 * PLAN_WIDTH, v0 * height, u1 * PLAN_WIDTH, v1 * height]
}

/** 楼层轮廓的 UV 点列 → 平面点列。 */
export function outlinePoints(footprintUV, floor) {
  return polygonToPlan(footprintUV, floor)
}

/** 平面点列的中心与包围盒，用于标签/相机；退化数据返回 null。 */
export function planBounds(points) {
  if (!Array.isArray(points) || !points.length) return null
  const xs = points.map((point) => point[0])
  const ys = points.map((point) => point[1])
  const minX = Math.min(...xs)
  const maxX = Math.max(...xs)
  const minY = Math.min(...ys)
  const maxY = Math.max(...ys)
  return {
    minX,
    minY,
    maxX,
    maxY,
    centerX: (minX + maxX) / 2,
    centerY: (minY + maxY) / 2,
    width: maxX - minX,
    height: maxY - minY,
  }
}

/** 平面点 → 世界坐标（XZ 平面）；Y 由楼层堆叠决定。 */
export function toWorld(x, y, levelY = 0) {
  return { x, y: levelY, z: y }
}

/** 多边形面积；用于把退化轮廓挡在渲染之前。 */
export function polygonArea(points) {
  let area = 0
  for (let i = 0; i < points.length; i += 1) {
    const [x1, y1] = points[i]
    const [x2, y2] = points[(i + 1) % points.length]
    area += x1 * y2 - x2 * y1
  }
  return Math.abs(area) / 2
}

/** 全部楼层轮廓的平面包围盒，用于初始相机取景。 */
export function boundsOf(floors) {
  let minX = Infinity
  let minY = Infinity
  let maxX = -Infinity
  let maxY = -Infinity
  for (const floor of floors || []) {
    for (const point of outlinePoints(floor.footprint_uv, floor)) {
      const [x, y] = point
      minX = Math.min(minX, x)
      minY = Math.min(minY, y)
      maxX = Math.max(maxX, x)
      maxY = Math.max(maxY, y)
    }
  }
  if (!Number.isFinite(minX)) return { minX: 0, minY: 0, maxX: PLAN_WIDTH, maxY: PLAN_WIDTH }
  return { minX, minY, maxX, maxY }
}
