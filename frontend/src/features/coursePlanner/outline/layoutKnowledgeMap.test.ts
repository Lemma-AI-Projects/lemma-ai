import { describe, expect, it } from 'vitest'

import { courseOutlineSample } from '@/mock/courseOutlineSample'
import { layoutKnowledgeMap, type KnowledgeMapLayout } from './layoutKnowledgeMap'

/** 把只含 M / L / C 的 SVG path 按固定步长采样成点。 */
function samplePath(path: string): [number, number][] {
  const tokens = path.match(/[MLC]|-?\d+(?:\.\d+)?/g) ?? []
  const points: [number, number][] = []
  let index = 0
  let current: [number, number] = [0, 0]
  const read = (): [number, number] => [Number(tokens[index++]), Number(tokens[index++])]
  while (index < tokens.length) {
    const command = tokens[index++]
    if (command === 'M') {
      current = read()
    } else if (command === 'L') {
      const next = read()
      for (let t = 0; t <= 1; t += 0.05) {
        points.push([
          current[0] + (next[0] - current[0]) * t,
          current[1] + (next[1] - current[1]) * t,
        ])
      }
      current = next
    } else if (command === 'C') {
      const c1 = read()
      const c2 = read()
      const end = read()
      for (let t = 0; t <= 1; t += 0.02) {
        const u = 1 - t
        points.push([
          u ** 3 * current[0] + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t ** 3 * end[0],
          u ** 3 * current[1] + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t ** 3 * end[1],
        ])
      }
      current = end
    }
  }
  return points
}

/** 连线穿过了别的节点（不是它自己的两头）的地方。 */
function listCrossings(layout: KnowledgeMapLayout): string[] {
  const crossings = new Set<string>()
  for (const edge of layout.edges) {
    for (const [x, y] of samplePath(edge.path)) {
      for (const node of layout.nodes) {
        if (node.id === edge.from || node.id === edge.to) continue
        const inside =
          x > node.x + 1 &&
          x < node.x + node.width - 1 &&
          y > node.y + 1 &&
          y < node.y + node.height - 1
        if (inside) crossings.add(`${edge.id} passes through ${node.id}`)
      }
    }
  }
  return [...crossings]
}

/** 一条连线上每一段贝塞尔曲线的两头：[起点, 第二个控制点, 终点]。 */
function listSegments(path: string): [number, number][][] {
  const numbers = (path.match(/-?\d+(?:\.\d+)?/g) ?? []).map(Number)
  const points: [number, number][] = []
  for (let index = 0; index < numbers.length; index += 2) {
    points.push([numbers[index], numbers[index + 1]])
  }
  const segments: [number, number][][] = []
  for (let index = 1; index + 2 < points.length; index += 3) {
    segments.push([points[index - 1], points[index + 1], points[index + 2]])
  }
  return segments
}

// 真实模型建出来的一张地图（高一物理运动学）：一条很深的主链，加一条从第 5 层
// 直接连到最后一层的长边（打点计时器测速度 → 逐差法求加速度）。
const deepChainMap = {
  points: [
    { id: 'k1', name: '参考系与质点' },
    { id: 'k2', name: '路程与位移' },
    { id: 'k3', name: '平均速度' },
    { id: 'k4', name: '瞬时速度' },
    { id: 'k5', name: '加速度' },
    { id: 'k6', name: '匀变速直线运动' },
    { id: 'k7', name: '速度公式 v=v₀+at' },
    { id: 'k8', name: '位移公式 x=v₀t+½at²' },
    { id: 'k9', name: '速度–位移公式 v²−v₀²=2ax' },
    { id: 'k10', name: '匀变速平均速度公式' },
    { id: 'k11', name: '匀变速位移差公式 Δx=aT²' },
    { id: 'k12', name: 'v–t 图像' },
    { id: 'k13', name: '打点计时器' },
    { id: 'k14', name: '打点计时器测速度' },
    { id: 'k15', name: '逐差法求加速度' },
    { id: 'k16', name: '自由落体运动' },
  ],
  edges: [
    { from: 'k1', to: 'k2' },
    { from: 'k2', to: 'k3' },
    { from: 'k3', to: 'k4' },
    { from: 'k4', to: 'k5' },
    { from: 'k4', to: 'k14' },
    { from: 'k5', to: 'k6' },
    { from: 'k5', to: 'k12' },
    { from: 'k6', to: 'k7' },
    { from: 'k6', to: 'k10' },
    { from: 'k6', to: 'k16' },
    { from: 'k7', to: 'k8' },
    { from: 'k8', to: 'k9' },
    { from: 'k8', to: 'k11' },
    { from: 'k11', to: 'k15' },
    { from: 'k13', to: 'k14' },
    { from: 'k14', to: 'k15' },
  ],
}

describe('layoutKnowledgeMap', () => {
  const layout = layoutKnowledgeMap(
    courseOutlineSample.knowledgePoints,
    courseOutlineSample.prerequisites
  )
  const nodeById = new Map(layout.nodes.map((node) => [node.id, node]))

  it('places every knowledge point exactly once, inside the canvas', () => {
    expect(layout.nodes.map((node) => node.id).sort()).toEqual(
      courseOutlineSample.knowledgePoints.map((point) => point.id).sort()
    )
    for (const node of layout.nodes) {
      expect(node.x).toBeGreaterThanOrEqual(0)
      expect(node.x + node.width).toBeLessThanOrEqual(layout.width + 0.5)
      expect(node.y + node.height).toBeLessThanOrEqual(layout.height)
    }
  })

  it('puts every prerequisite above the point that depends on it', () => {
    expect(layout.edges).toHaveLength(courseOutlineSample.prerequisites.length)
    for (const edge of layout.edges) {
      const from = nodeById.get(edge.from)
      const to = nodeById.get(edge.to)
      expect(from && to && from.y < to.y).toBe(true)
    }
  })

  it('keeps nodes on the same row from overlapping', () => {
    for (const a of layout.nodes) {
      for (const b of layout.nodes) {
        if (a === b || a.y !== b.y || a.x > b.x) continue
        expect(a.x + a.width).toBeLessThan(b.x)
      }
    }
  })

  it('never routes an edge through a node other than its own two ends', () => {
    expect(listCrossings(layout)).toEqual([])
    expect(listCrossings(layoutKnowledgeMap(deepChainMap.points, deepChainMap.edges))).toEqual([])
  })

  it('leaves and reaches every node vertically, so the arrow points straight at it', () => {
    for (const map of [layout, layoutKnowledgeMap(deepChainMap.points, deepChainMap.edges)]) {
      for (const edge of map.edges) {
        const segments = listSegments(edge.path)
        expect(segments.length).toBeGreaterThan(0)
        for (const [, control, end] of segments) {
          // 每一段落到终点时切线竖直：第二个控制点在终点的正上方。
          expect(control[0]).toBe(end[0])
          expect(control[1]).toBeLessThan(end[1])
        }
      }
    }
  })

  it('spreads a long edge’s sideways travel over its layers', () => {
    const map = layoutKnowledgeMap(deepChainMap.points, deepChainMap.edges)
    const long = map.edges.find((edge) => edge.id === 'k14->k15')
    const travels = listSegments(long?.path ?? '').map(([start, , end]) => Math.abs(end[0] - start[0]))
    const total = travels.reduce((sum, travel) => sum + travel, 0)
    // 一条跨 5 层的边：不能先竖直走到底、再在最后一层的空隙里横着扫过去。
    expect(travels.length).toBe(5)
    expect(Math.max(...travels)).toBeLessThan(total * 0.75)
  })

  it('is no wider than its widest row', () => {
    const rowExtents = new Map<number, number>()
    for (const node of layout.nodes) {
      rowExtents.set(node.y, (rowExtents.get(node.y) ?? 0) + node.width)
    }
    const rowCount = new Map<number, number>()
    for (const node of layout.nodes) {
      rowCount.set(node.y, (rowCount.get(node.y) ?? 0) + 1)
    }
    // 节点宽度之和 + 节点间距，再留出走线占位的余量。
    const widestPacked = Math.max(
      ...[...rowExtents.entries()].map(
        ([y, width]) => width + ((rowCount.get(y) ?? 1) - 1) * 14
      )
    )
    expect(layout.width).toBeLessThanOrEqual(widestPacked + 60)
  })

  it('sets isolated knowledge points apart below the graph', () => {
    const isolated = nodeById.get('notation')
    const graphBottom = Math.max(
      ...layout.nodes
        .filter((node) => node.id !== 'notation')
        .map((node) => node.y + node.height)
    )
    expect(isolated?.y).toBeGreaterThan(graphBottom)
    expect(layout.nodes.at(-1)?.id).toBe('notation')
  })

  it('survives degenerate input: empty, self-loops, unknown ids and cycles', () => {
    expect(layoutKnowledgeMap([], [])).toMatchObject({ nodes: [], edges: [] })

    const cyclic = layoutKnowledgeMap(
      [
        { id: 'a', name: 'A' },
        { id: 'b', name: 'B' },
      ],
      [
        { from: 'a', to: 'b' },
        { from: 'b', to: 'a' },
        { from: 'a', to: 'a' },
        { from: 'a', to: 'missing' },
      ]
    )
    expect(cyclic.nodes).toHaveLength(2)
    expect(cyclic.edges.map((edge) => edge.id)).toEqual(['a->b', 'b->a'])
  })
})
