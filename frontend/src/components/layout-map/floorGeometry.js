/**
 * 平面数据 → 三维几何的换算（纯函数，不依赖 three）。
 *
 * 坐标约定：平面图用 (x, y)，x 向右、y 向下，原点在图幅左上角，单位约 8cm。
 * 三维里 X = x、Z = y、Y 向上，所以「东区」在 -Z 方向、「北区」在 -X 方向 ——
 * 与官方图的馆内方位标注一致（上=东区、下=西区、左=北区、右=南区）。
 *
 * 单独成模块的理由：这些换算是可测的算术，塞进组件的生命周期里就没法验证
 * 「书架 45 到底落在哪一段」这类问题。
 */

/** 书架沿墙内缩的距离（平面单位）。太小会与外墙重叠，太大就贴不到墙。 */
const SHELF_INSET = 34

/** 书架排两端各留的空隙，避免两段书架在转角处粘成一坨。 */
const RUN_MARGIN = 26

/** 单排书架的进深。 */
export const SHELF_DEPTH = 13

/** 书架高度（平面单位，约 2.1m）。 */
export const SHELF_HEIGHT = 26

/** 楼板厚度。 */
export const SLAB_THICKNESS = 13

/** 楼层堆叠时的层间距（整馆视角）。 */
export const FLOOR_GAP = 165

/**
 * 把区块矩形与「书架靠哪一侧的过道」换算成书架排的起止点。
 *
 * `side` 是**朝向中庭的那条边**，不是外墙：官方图上的架号就印在过道一侧，
 * 书架背靠外墙。所以左列区块是 `e`、右列是 `w`、下排是 `n`、上排是 `s`。
 */
export function shelfRun(block) {
  const [x1, y1, x2, y2] = block.rect
  const side = block.side
  const horizontal = side === 'n' || side === 's'
  // 边距要跟着区块尺寸收：固定 26 的边距会让 50 单位宽的窄条算出负跨度，
  // 一格都排不出来（三楼 12–14 架那段就是这种情况）。
  const span = horizontal ? x2 - x1 : y2 - y1
  const margin = Math.min(RUN_MARGIN, span * 0.15)
  // 进深方向的内缩也要跟着区块厚度收：底部那些 40 多单位厚的条带，
  // 固定 34 的内缩会越过中线，排架反而跑到离中庭更远的那一侧。
  const thickness = horizontal ? y2 - y1 : x2 - x1
  const inset = Math.min(SHELF_INSET, thickness * 0.35)
  if (horizontal) {
    const y = side === 'n' ? y1 + inset : y2 - inset
    return { horizontal: true, x1: x1 + margin, y1: y, x2: x2 - margin, y2: y }
  }
  const x = side === 'w' ? x1 + inset : x2 - inset
  return { horizontal: false, x1: x, y1: y1 + margin, x2: x, y2: y2 - margin }
}

/**
 * 架号在这段排架上的增长方向。
 *
 * 架号沿环形连续编号（见 JSON 的 `shelf_loop`）：北区自上而下、西区自左向右、
 * 南区自下而上、东区自右向左。所以右列（`w`）与上排（`s`）是反向的 ——
 * 这两处原来画反了，导致「45 架」落在排架的另一头。
 */
function isReversed(side) {
  return side === 'w' || side === 's'
}

/**
 * 把一段书架排按架号均分成若干格子。
 *
 * 返回的每个格子带 `number`（架号）与中心点、长度、朝向，渲染层直接照着摆方块。
 * 架号在数据里是连续的闭区间，均分是唯一能从官方图推出的排布方式 ——
 * 图只给了「这类书在 42–49 架」，没给每一架的宽度。
 */
export function shelfSlots(block) {
  const run = shelfRun(block)
  const from = Math.min(block.shelves[0], block.shelves[1])
  const to = Math.max(block.shelves[0], block.shelves[1])
  const count = to - from + 1
  const span = run.horizontal ? run.x2 - run.x1 : run.y2 - run.y1
  if (count <= 0 || span <= 0) return []
  const step = span / count
  const reversed = isReversed(block.side)
  const slots = []
  for (let index = 0; index < count; index += 1) {
    const offset = step * (index + 0.5)
    // 反向时从排架末端往回摆：第 0 格落在 x2/y2 一侧。
    const along = reversed ? span - offset : offset
    slots.push({
      number: from + index,
      x: run.horizontal ? run.x1 + along : run.x1,
      y: run.horizontal ? run.y1 : run.y1 + along,
      length: Math.max(step * 0.86, 6),
      horizontal: run.horizontal,
    })
  }
  return slots
}

/**
 * 区块矩形 → 平面多边形（顺时针）。渲染层用它画分类色块。
 */
export function rectPolygon(rect) {
  const [x1, y1, x2, y2] = rect
  return [
    [x1, y1],
    [x2, y1],
    [x2, y2],
    [x1, y2],
  ]
}

/** 平面点 → 世界坐标（XZ 平面）。 */
export function toWorld(x, y, levelY = 0) {
  return { x, y: levelY, z: y }
}

/**
 * 多边形面积（用于判断书架排的朝向是否与区块长边一致，也用于布局自检）。
 */
export function polygonArea(points) {
  let area = 0
  for (let i = 0; i < points.length; i += 1) {
    const [x1, y1] = points[i]
    const [x2, y2] = points[(i + 1) % points.length]
    area += x1 * y2 - x2 * y1
  }
  return Math.abs(area) / 2
}

/**
 * 平面整体包围盒，用于相机取景。
 */
export function boundsOf(floors) {
  let minX = Infinity
  let minY = Infinity
  let maxX = -Infinity
  let maxY = -Infinity
  for (const floor of floors) {
    for (const [x, y] of floor.outline) {
      minX = Math.min(minX, x)
      minY = Math.min(minY, y)
      maxX = Math.max(maxX, x)
      maxY = Math.max(maxY, y)
    }
  }
  if (!Number.isFinite(minX)) return { minX: 0, minY: 0, maxX: 1000, maxY: 760 }
  return { minX, minY, maxX, maxY }
}
