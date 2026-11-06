// 馆藏布局的几何守卫：架号必须沿环形连续，且排架要朝向中庭。
//
// 这里不重复后端已经校验的「越界/重叠」（见 backend/tests/test_layout.py），
// 专门盯后端管不到的两件事：
//   1. 排架贴在**过道**一侧（官方图上的架号就印在这一侧），不是贴外墙；
//   2. 架号在平面上沿环形连续，不能画反。
// 这两类错误都不会报错：图看着正常，只是「45 架」落在排架的另一头。
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'

import { shelfRun, shelfSlots } from '../src/components/layout-map/floorGeometry.js'

const root = path.resolve(import.meta.dirname, '..')
const layoutPath = path.join(root, '..', 'backend', 'resources', 'library_layout.json')
const layout = JSON.parse(fs.readFileSync(layoutPath, 'utf8'))

const failures = []

/** 多边形 → 外接矩形。中庭是多边形，判定距离要先用它的包围盒。 */
function polygonRect(points) {
  const xs = points.map((point) => point[0])
  const ys = points.map((point) => point[1])
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)]
}

/** 点到矩形的最短距离（在矩形内为 0）。 */
function distanceToRect(x, y, rect) {
  const [x1, y1, x2, y2] = rect
  const dx = Math.max(x1 - x, 0, x - x2)
  const dy = Math.max(y1 - y, 0, y - y2)
  return Math.hypot(dx, dy)
}

function distance(a, b) {
  return Math.hypot(a.x - b.x, a.y - b.y)
}

function slotOf(block, number) {
  return shelfSlots(block).find((slot) => slot.number === number) || null
}

for (const floor of layout.floors) {
  const atrium = polygonRect(floor.atrium)

  for (const block of floor.blocks) {
    const slots = shelfSlots(block)
    if (!slots.length) {
      failures.push(`${floor.level}F ${block.id} 没有生成任何书架格子`)
      continue
    }
    const numbers = slots.map((slot) => slot.number).sort((a, b) => a - b)
    const [from, to] = block.shelves
    assert.equal(numbers[0], Math.min(from, to), `${block.id} 起始架号不对`)
    assert.equal(numbers.at(-1), Math.max(from, to), `${block.id} 结束架号不对`)

    // 排架必须比区块中心更靠近中庭 —— 官方图上的架号都印在过道一侧，
    // 书架背靠外墙。把 side 写成外墙那一侧时，这里会立刻失败。
    const run = shelfRun(block)
    const runMid = { x: (run.x1 + run.x2) / 2, y: (run.y1 + run.y2) / 2 }
    const [rx1, ry1, rx2, ry2] = block.rect
    const center = { x: (rx1 + rx2) / 2, y: (ry1 + ry2) / 2 }
    const runGap = distanceToRect(runMid.x, runMid.y, atrium)
    const centerGap = distanceToRect(center.x, center.y, atrium)
    if (runGap >= centerGap) {
      failures.push(
        `${floor.level}F ${block.id} 的排架贴错了边（side=${block.side}）：` +
          `排架离中庭 ${runGap.toFixed(0)}，区块中心 ${centerGap.toFixed(0)}`,
      )
    }
  }

  // 架号必须从 1 开始、逐号连续，不能有断号或重号。
  const all = floor.blocks.flatMap((block) => shelfSlots(block).map((slot) => slot.number))
  const unique = [...new Set(all)].sort((a, b) => a - b)
  for (let i = 1; i < unique.length; i += 1) {
    if (unique[i] !== unique[i - 1] + 1) {
      failures.push(`${floor.level}F 架号不连续：${unique[i - 1]} 之后是 ${unique[i]}`)
    }
  }
  if (unique[0] !== 1) failures.push(`${floor.level}F 的架号没有从 1 开始（起点 ${unique[0]}）`)

  // 同一面墙上的相邻两段，接缝不该拉得太开（房间与楼梯会占位，留 260 的余量）。
  const blocks = [...floor.blocks].sort((a, b) => a.shelves[0] - b.shelves[0])
  for (let i = 1; i < blocks.length; i += 1) {
    const prev = blocks[i - 1]
    const cur = blocks[i]
    if (prev.side !== cur.side) continue
    const end = slotOf(prev, Math.max(...prev.shelves))
    const start = slotOf(cur, Math.min(...cur.shelves))
    if (!end || !start) continue
    const gap = distance(end, start)
    if (gap > 260) {
      failures.push(`${floor.level}F ${prev.id} → ${cur.id} 的接缝过远：${gap.toFixed(0)}`)
    }
  }
}

if (failures.length) {
  console.error('[XX] 布局几何')
  for (const failure of failures) console.error(`  - ${failure}`)
  process.exit(1)
}
console.log(`[OK] 布局几何（${layout.floors.length} 层：排架朝向与架号连续性）`)
