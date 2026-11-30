import { type CourseVolume } from '@/archive/composer/features/home/composer/courseVolume'
import { cn } from '@/lib/utils'

// 画布的大小，和相邻两个知识点之间的横向、纵向间距。三档用的是同一把尺。
const WIDTH = 72
const HEIGHT = 62
const COLUMN_GAP = 10
const ROW_GAP = 10.5
const NODE_RADIUS = 2.3

// 每一档画几层、每层几个知识点，从上到下是先学到后学。
// 总数取这一档范围里靠中间的一个数：8、15、30。
const MAP_ROWS: Record<CourseVolume, number[]> = {
  light: [1, 2, 3, 2],
  medium: [1, 3, 4, 4, 3],
  deep: [2, 4, 6, 7, 6, 5],
}

interface Point {
  x: number
  y: number
}

// 把一层层的知识点排好位置，再给相邻两层连上线。排法是定死的，每次画出来都一样。
function layoutMiniMap(rows: number[]): { nodes: Point[]; edges: [Point, Point][] } {
  const top = (HEIGHT - (rows.length - 1) * ROW_GAP) / 2
  const levels = rows.map((count, level) =>
    Array.from({ length: count }, (_, index) => ({
      x: WIDTH / 2 + (index - (count - 1) / 2) * COLUMN_GAP,
      y: top + level * ROW_GAP,
    }))
  )

  const edges: [Point, Point][] = []
  for (let level = 1; level < levels.length; level += 1) {
    const parents = levels[level - 1]
    const children = levels[level]
    const linkedParents = new Set<number>()
    const link = (parentIndex: number, child: Point) => {
      linkedParents.add(parentIndex)
      edges.push([parents[parentIndex], child])
    }

    children.forEach((child, index) => {
      // 上一层里离它最近的两个。
      const [nearest, second] = parents
        .map((parent, parentIndex) => ({
          parentIndex,
          distance: Math.abs(parent.x - child.x),
        }))
        .sort((a, b) => a.distance - b.distance || a.parentIndex - b.parentIndex)
      link(nearest.parentIndex, child)
      // 正好夹在两个中间的，多半两个都连；正对着一个的，偶尔再斜着连一个。
      const between = second !== undefined && second.distance - nearest.distance < 0.01
      const turn = (index + level) % 3
      if (second !== undefined && (between ? turn !== 0 : turn === 0)) {
        link(second.parentIndex, child)
      }
    })

    // 上一层里还没有往下连的，连到下一层离它最近的那个。
    parents.forEach((parent, parentIndex) => {
      if (linkedParents.has(parentIndex)) {
        return
      }
      const closest = children.reduce((best, child) =>
        Math.abs(child.x - parent.x) < Math.abs(best.x - parent.x) ? child : best
      )
      edges.push([parent, closest])
    })
  }

  return { nodes: levels.flat(), edges }
}

const MINI_MAPS: Record<CourseVolume, ReturnType<typeof layoutMiniMap>> = {
  light: layoutMiniMap(MAP_ROWS.light),
  medium: layoutMiniMap(MAP_ROWS.medium),
  deep: layoutMiniMap(MAP_ROWS.deep),
}

// 一档体量大概会长出多大的一张知识地图：一个点是一个知识点，连线是先后关系。
// 三档用同一把尺画，所以体量越大，图就越大、越满。只是示意，颜色跟着文字的颜色走。
export function CourseVolumeMiniMap({
  className,
  volume,
}: {
  className?: string
  volume: CourseVolume
}) {
  const { edges, nodes } = MINI_MAPS[volume]

  return (
    <svg
      aria-hidden
      width={WIDTH}
      height={HEIGHT}
      viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      className={cn('shrink-0', className)}
    >
      <g stroke="currentColor" strokeOpacity={0.3} strokeWidth={1}>
        {edges.map(([from, to], index) => (
          <line key={index} x1={from.x} y1={from.y} x2={to.x} y2={to.y} />
        ))}
      </g>
      <g fill="currentColor">
        {nodes.map((node, index) => (
          <circle key={index} cx={node.x} cy={node.y} r={NODE_RADIUS} />
        ))}
      </g>
    </svg>
  )
}
