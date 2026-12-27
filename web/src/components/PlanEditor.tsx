// Architecture plan editor in the building frame (grid axes horizontal and vertical).
// Footprint: drag corners (they snap to grid lines and to square corners), click + on an edge to add one,
// double-click a corner to remove it. Grid: drag a bubble to move its line. Cores: drag to move, drag the
// corner square to resize. Wheel to zoom, drag the background to pan.
import { useMemo, useRef, useState } from 'react'
import type { Intent } from '../api/types'
import { baysInFootprint, buildable, enuToFrame, gridNames, nodesOf, type Pt } from '../geo'
import { clone } from './fields'

export type Tool = 'footprint' | 'grid' | 'cores'

interface Props {
  intent: Intent
  onChange: (i: Intent) => void
  tool: Tool
  selectedCore: string | null
  onSelectCore: (id: string | null) => void
  readOnly?: boolean
}

type Drag =
  | { kind: 'vertex'; i: number }
  | { kind: 'gx' | 'gy'; i: number }
  | { kind: 'core' | 'core-size'; id: string; dx: number; dy: number }
  | { kind: 'pan'; x: number; y: number; cx: number; cy: number }

const W = 860, H = 560
const snap = (v: number, s = 0.1) => Math.round(v / s) * s
const r2 = (v: number) => Math.round(v * 100) / 100

export default function PlanEditor({ intent: P, onChange, tool, selectedCore, onSelectCore, readOnly }: Props) {
  const svg = useRef<SVGSVGElement>(null)
  const A = P.architecture
  const g = A.grid
  const [nx, ny] = gridNames(g)
  const fp = A.footprint
  const plot = useMemo(() => (P.site.boundary ? enuToFrame(P.site.boundary, A.frame) : []), [P.site.boundary, A.frame])
  const bl = useMemo(() => (P.site.boundary ? enuToFrame(buildable(P.site.boundary, P.site.setbacks), A.frame) : []), [P.site.boundary, P.site.setbacks, A.frame])
  const bays = useMemo(() => baysInFootprint(g.x, g.y, fp), [g, fp])
  const nodes = useMemo(() => nodesOf(bays), [bays])
  const col = P.structure.columns.find((c) => c.storeys[0] === 1) ?? P.structure.columns[0]

  const fit = useMemo(() => {
    const pts = [...fp, ...plot, [g.x[0], g.y[0]] as Pt, [g.x[g.x.length - 1], g.y[g.y.length - 1]] as Pt]
    const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1])
    const cx = (Math.min(...xs) + Math.max(...xs)) / 2, cy = (Math.min(...ys) + Math.max(...ys)) / 2
    return { cx, cy, span: Math.max(30, (Math.max(...xs) - Math.min(...xs)) * 1.3, (Math.max(...ys) - Math.min(...ys)) * 1.3 * (W / H)) }
  }, [fp, plot, g])
  const [view, setView] = useState<{ cx: number; cy: number; span: number } | null>(null)
  const v = view ?? fit
  const sh = (v.span * H) / W
  const vb = [v.cx - v.span / 2, -v.cy - sh / 2, v.span, sh]
  const px = v.span / W
  const drag = useRef<Drag | null>(null)

  const metres = (e: { clientX: number; clientY: number }): Pt => {
    const s = svg.current!, pt = s.createSVGPoint()
    pt.x = e.clientX
    pt.y = e.clientY
    const m = pt.matrixTransform(s.getScreenCTM()!.inverse())
    return [m.x, -m.y]
  }
  const edit = (fn: (d: Intent) => void) => { const d = clone(P); fn(d); onChange(d) }

  const start = (e: React.PointerEvent, d: Drag) => {
    if (readOnly && d.kind !== 'pan') return
    e.stopPropagation()
    svg.current!.setPointerCapture(e.pointerId)
    drag.current = d
  }
  const move = (e: React.PointerEvent) => {
    const d = drag.current
    if (!d) return
    if (d.kind === 'pan') {
      setView({ ...v, cx: d.cx - (e.clientX - d.x) * px, cy: d.cy + (e.clientY - d.y) * px })
      return
    }
    let [x, y] = metres(e)
    if (d.kind === 'vertex') {
      const n = fp.length, a = fp[(d.i - 1 + n) % n], b = fp[(d.i + 1) % n]
      const tol = 10 * px
      // snap: to a neighbour's x / y (square corners), to grid lines, then to 0.1 m
      const pick = (val: number, targets: number[]) => targets.find((c) => Math.abs(val - c) < tol) ?? snap(val)
      x = pick(x, [a[0], b[0], ...g.x])
      y = pick(y, [a[1], b[1], ...g.y])
      edit((q) => { q.architecture.footprint[d.i] = [r2(x), r2(y)] })
    } else if (d.kind === 'gx' || d.kind === 'gy') {
      const arr = d.kind === 'gx' ? g.x : g.y
      const lo = d.i > 0 ? arr[d.i - 1] + 2 : -Infinity, hi = d.i < arr.length - 1 ? arr[d.i + 1] - 2 : Infinity
      const val = r2(Math.max(lo, Math.min(hi, snap(d.kind === 'gx' ? x : y, 0.05))))
      edit((q) => { (d.kind === 'gx' ? q.architecture.grid.x : q.architecture.grid.y)[d.i] = val })
    } else if (d.kind === 'core' || d.kind === 'core-size') {
      const { id, kind, dx, dy } = d
      edit((q) => {
        const c = q.architecture.cores.find((k) => k.id === id)
        if (!c) return
        if (kind === 'core') { c.x = r2(snap(x - dx)); c.y = r2(snap(y - dy)) }
        else { c.w = r2(Math.max(1, snap(x - c.x))); c.d = r2(Math.max(1, snap(y - c.y))) }
      })
    }
  }
  const end = () => { drag.current = null }

  const x0 = Math.min(...g.x), x1 = Math.max(...g.x), y0 = Math.min(...g.y), y1 = Math.max(...g.y)
  const ext = 2.5
  const path = (r: Pt[]) => (r.length ? `M${r.map(([a, b]) => `${a},${-b}`).join('L')}Z` : '')
  const bub = 0.9 * Math.max(1, px * 14)

  return (
    <svg ref={svg} viewBox={vb.join(' ')} width="100%" height={H} className={`plan-editor tool-${tool}`} role="img" aria-label="Architecture plan"
      onPointerDown={(e) => start(e, { kind: 'pan', x: e.clientX, y: e.clientY, cx: v.cx, cy: v.cy })}
      onPointerMove={move} onPointerUp={end} onPointerCancel={end}
      onWheel={(e) => {
        const [mx, my] = metres(e)
        const k = e.deltaY > 0 ? 1.15 : 1 / 1.15
        setView({ span: Math.min(600, Math.max(8, v.span * k)), cx: mx + (v.cx - mx) * k, cy: my + (v.cy - my) * k })
      }}
      onDoubleClick={() => view && setView(null)}
      style={{ touchAction: 'none' }}>
      <rect x={vb[0]} y={vb[1]} width={vb[2]} height={vb[3]} fill="#fff" />
      {plot.length > 2 && <path d={path(plot)} fill="none" stroke="#000" strokeWidth={px * 1.4} />}
      {bl.length > 2 && <path d={path(bl)} fill="rgba(26,86,219,0.04)" stroke="#1a56db" strokeWidth={px} strokeDasharray={`${px * 6} ${px * 4}`} />}

      {bays.map(([ix, iy]) => (
        <rect key={`${ix}-${iy}`} x={g.x[ix]} y={-g.y[iy + 1]} width={g.x[ix + 1] - g.x[ix]} height={g.y[iy + 1] - g.y[iy]} fill="#eef3ff" />
      ))}
      <path d={path(fp)} fill="rgba(31,31,31,0.06)" stroke="#1f1f1f" strokeWidth={px * 2} />

      {/* grid lines with bubbles and spans */}
      {g.x.map((x, i) => (
        <g key={`x${i}`} className={`gline${tool === 'grid' ? ' live' : ''}`}>
          <line x1={x} x2={x} y1={-(y1 + ext)} y2={-(y0 - ext)} stroke="#8a8f98" strokeWidth={px} strokeDasharray={`${px * 8} ${px * 3} ${px * 2} ${px * 3}`} />
          <circle cx={x} cy={-(y1 + ext + bub)} r={bub} fill="#fff" stroke="#000" strokeWidth={px * 1.2}
            onPointerDown={(e) => tool === 'grid' && start(e, { kind: 'gx', i })} />
          <text x={x} y={-(y1 + ext + bub)} fontSize={bub * 1.05} textAnchor="middle" dominantBaseline="central" pointerEvents="none">{nx[i]}</text>
          {i < g.x.length - 1 && <text x={(x + g.x[i + 1]) / 2} y={-(y1 + ext * 0.45)} fontSize={px * 10} textAnchor="middle" fill="#6b6b6b" pointerEvents="none">{(g.x[i + 1] - x).toFixed(2)}</text>}
        </g>
      ))}
      {g.y.map((y, i) => (
        <g key={`y${i}`} className={`gline${tool === 'grid' ? ' live' : ''}`}>
          <line y1={-y} y2={-y} x1={x0 - ext} x2={x1 + ext} stroke="#8a8f98" strokeWidth={px} strokeDasharray={`${px * 8} ${px * 3} ${px * 2} ${px * 3}`} />
          <circle cx={x0 - ext - bub} cy={-y} r={bub} fill="#fff" stroke="#000" strokeWidth={px * 1.2}
            onPointerDown={(e) => tool === 'grid' && start(e, { kind: 'gy', i })} />
          <text x={x0 - ext - bub} y={-y} fontSize={bub * 1.05} textAnchor="middle" dominantBaseline="central" pointerEvents="none">{ny[i]}</text>
          {i < g.y.length - 1 && <text x={x0 - ext * 0.45} y={-(y + g.y[i + 1]) / 2} fontSize={px * 10} textAnchor="middle" fill="#6b6b6b" pointerEvents="none"
            transform={`rotate(-90 ${x0 - ext * 0.45} ${-(y + g.y[i + 1]) / 2})`}>{(g.y[i + 1] - y).toFixed(2)}</text>}
        </g>
      ))}

      {/* columns at the corners of the bays the footprint covers */}
      {[...nodes].map((k) => {
        const [ix, iy] = k.split(',').map(Number)
        return <rect key={k} x={g.x[ix] - col.b / 2} y={-g.y[iy] - col.h / 2} width={col.b} height={col.h} fill="#1f1f1f" pointerEvents="none" />
      })}

      {A.cores.map((c) => {
        const on = selectedCore === c.id
        return (
          <g key={c.id} className={`core ${c.kind}${on ? ' on' : ''}`}>
            <rect x={c.x} y={-(c.y + c.d)} width={c.w} height={c.d} fill={c.kind === 'lift' ? 'rgba(90,90,90,0.22)' : 'rgba(90,90,90,0.12)'}
              stroke={on ? '#1a56db' : '#444'} strokeWidth={px * (on ? 2.2 : 1.4)}
              onPointerDown={(e) => { if (tool !== 'cores') return; onSelectCore(c.id); const [mx, my] = metres(e); start(e, { kind: 'core', id: c.id, dx: mx - c.x, dy: my - c.y }) }} />
            {c.kind === 'stair' && Array.from({ length: Math.max(2, Math.floor(c.d / 0.3)) }, (_, k) => (
              <line key={k} x1={c.x} x2={c.x + c.w / 2 - 0.05} y1={-(c.y + (k + 1) * (c.d / (Math.floor(c.d / 0.3) + 1)))} y2={-(c.y + (k + 1) * (c.d / (Math.floor(c.d / 0.3) + 1)))} stroke="#999" strokeWidth={px * 0.8} pointerEvents="none" />
            ))}
            {c.kind === 'lift' && <path d={`M${c.x},${-c.y}L${c.x + c.w},${-(c.y + c.d)}M${c.x + c.w},${-c.y}L${c.x},${-(c.y + c.d)}`} stroke="#777" strokeWidth={px} pointerEvents="none" />}
            <text x={c.x + c.w / 2} y={-(c.y + c.d / 2)} fontSize={px * 11} textAnchor="middle" dominantBaseline="central" pointerEvents="none" fill="#1f1f1f">{c.id}</text>
            {tool === 'cores' && on && (
              <rect x={c.x + c.w - px * 5} y={-(c.y + c.d) - px * 5} width={px * 10} height={px * 10} fill="#1a56db" style={{ cursor: 'nwse-resize' }}
                onPointerDown={(e) => start(e, { kind: 'core-size', id: c.id, dx: 0, dy: 0 })} />
            )}
          </g>
        )
      })}

      {tool === 'footprint' && !readOnly && fp.map((p, i) => {
        const q = fp[(i + 1) % fp.length]
        const m: Pt = [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2]
        return (
          <g key={i}>
            <circle cx={m[0]} cy={-m[1]} r={px * 6} fill="#fff" stroke="#1a56db" strokeWidth={px} className="add-vertex"
              onPointerDown={(e) => { e.stopPropagation(); edit((d) => { d.architecture.footprint.splice(i + 1, 0, [r2(m[0]), r2(m[1])]) }) }}>
              <title>Add a corner here</title>
            </circle>
            <text x={m[0]} y={-m[1]} fontSize={px * 10} textAnchor="middle" dominantBaseline="central" fill="#1a56db" pointerEvents="none">+</text>
            <rect x={p[0] - px * 5} y={-p[1] - px * 5} width={px * 10} height={px * 10} fill="#1a56db" className="vertex"
              onPointerDown={(e) => start(e, { kind: 'vertex', i })}
              onDoubleClick={(e) => { e.stopPropagation(); if (fp.length > 3) edit((d) => { d.architecture.footprint.splice(i, 1) }) }}>
              <title>Drag to move; double-click to remove</title>
            </rect>
          </g>
        )
      })}
    </svg>
  )
}
