// Site plan in site metres (north up): plot, setbacks, buildable area, the building, neighbours and CARTO
// candidates, on an optional CARTO basemap. Click an edge to set its setback, a candidate to pick it, or the
// map to draw a plot. Wheel to zoom, drag to pan.
import { useEffect, useMemo, useRef, useState } from 'react'
import { centroid, lonlatToEnu, enuToLonlat, type Pt } from '../geo'

export interface Candidate { id: string; ring: Pt[]; label: string; kind: 'building' | 'parcel' }
export type Basemap = 'osm' | 'carto' | 'none'
const ATTRIBUTION: Record<Basemap, string> = { osm: '© OpenStreetMap contributors', carto: '© OpenStreetMap contributors © CARTO', none: '' }

interface Props {
  origin: { lon: number; lat: number }
  boundary?: Pt[]
  buildable?: Pt[]
  footprint?: Pt[]
  context?: Pt[][]
  candidates?: Candidate[]
  picked?: string | null
  onPick?: (id: string) => void
  setbacks?: { default?: number; edges?: Record<string, number> }
  edge?: number | null
  onEdge?: (i: number | null) => void
  drawing?: Pt[] | null
  onDraw?: (p: Pt) => void
  onFinish?: () => void
  basemap?: Basemap
}

const W = 860, H = 560

function tilesFor(bbox: [number, number, number, number], origin: { lon: number; lat: number }, span: number, map: Basemap) {
  const mpp = span / W
  const z = Math.max(14, Math.min(19, Math.round(Math.log2((156543.03 * Math.cos((origin.lat * Math.PI) / 180)) / mpp))))
  const n = 2 ** z
  const [x0, y0, x1, y1] = bbox
  const ll = enuToLonlat([[x0, y0], [x1, y1]], origin.lon, origin.lat)
  const tx = (lon: number) => Math.floor(((lon + 180) / 360) * n)
  const ty = (lat: number) => Math.floor(((1 - Math.log(Math.tan((lat * Math.PI) / 180) + 1 / Math.cos((lat * Math.PI) / 180)) / Math.PI) / 2) * n)
  const lonOf = (x: number) => (x / n) * 360 - 180
  const latOf = (y: number) => (Math.atan(Math.sinh(Math.PI * (1 - (2 * y) / n))) * 180) / Math.PI
  const out: { key: string; href: string; x: number; y: number; w: number; h: number }[] = []
  const [ax, bx] = [tx(ll[0][0]), tx(ll[1][0])], [ay, by] = [ty(ll[1][1]), ty(ll[0][1])]
  if ((bx - ax + 1) * (by - ay + 1) > 64) return out
  for (let x = ax; x <= bx; x++) {
    for (let y = ay; y <= by; y++) {
      const [[ex0, ey0], [ex1, ey1]] = lonlatToEnu([[lonOf(x), latOf(y)], [lonOf(x + 1), latOf(y + 1)]], origin.lon, origin.lat)
      const s = 'abcd'[(x + y) % 4]
      const href = map === 'osm' ? `https://tile.openstreetmap.org/${z}/${x}/${y}.png` : `https://${s}.basemaps.cartocdn.com/light_all/${z}/${x}/${y}.png`
      out.push({ key: `${map}/${z}/${x}/${y}`, href, x: ex0, y: -ey0, w: ex1 - ex0, h: ey0 - ey1 })
    }
  }
  return out
}

const path = (r: Pt[], close = true) => (r.length ? `M${r.map(([x, y]) => `${x},${-y}`).join('L')}${close ? 'Z' : ''}` : '')

export default function SitePlan(p: Props) {
  const svg = useRef<SVGSVGElement>(null)
  const content = useMemo(() => {
    const pts = [...(p.boundary ?? []), ...(p.footprint ?? []), ...(p.candidates ?? []).flatMap((c) => c.ring), ...(p.drawing ?? [])]
    return pts.length ? pts : ([[-30, -20], [30, 20]] as Pt[])
  }, [p.boundary, p.footprint, p.candidates, p.drawing])
  const fit = useMemo(() => {
    const xs = content.map((q) => q[0]), ys = content.map((q) => q[1])
    const cx = (Math.min(...xs) + Math.max(...xs)) / 2, cy = (Math.min(...ys) + Math.max(...ys)) / 2
    const span = Math.max(40, (Math.max(...xs) - Math.min(...xs)) * 1.35, (Math.max(...ys) - Math.min(...ys)) * 1.35 * (W / H))
    return { cx, cy, span }
  }, [content])
  const [view, setView] = useState(fit)
  const fitKey = `${p.boundary?.length}-${p.candidates?.length}-${(p.boundary?.[0] ?? []).join()}`
  // eslint-disable-next-line react-hooks/set-state-in-effect
  useEffect(() => setView(fit), [fitKey]) // refit when the plot or the candidate set changes, not on every edit
  const sh = (view.span * H) / W
  const vb = [view.cx - view.span / 2, -view.cy - sh / 2, view.span, sh]
  const px = view.span / W                        // metres per screen pixel, for stroke widths and text

  const toMetres = (e: { clientX: number; clientY: number }): Pt => {
    const s = svg.current!, pt = s.createSVGPoint()
    pt.x = e.clientX
    pt.y = e.clientY
    const m = pt.matrixTransform(s.getScreenCTM()!.inverse())
    return [Math.round(m.x * 100) / 100, Math.round(-m.y * 100) / 100]
  }
  const drag = useRef<{ x: number; y: number; cx: number; cy: number; moved: boolean } | null>(null)

  const map = p.basemap ?? 'none'
  const tiles = map !== 'none' ? tilesFor([vb[0], -vb[1] - vb[3], vb[0] + vb[2], -vb[1]], p.origin, view.span, map) : []
  const sb = p.setbacks
  const edgeD = (i: number) => sb?.edges?.[String(i)] ?? sb?.default ?? 0

  return (
    <div className="siteplan">
      <svg ref={svg} viewBox={vb.join(' ')} width="100%" height={H} role="img" aria-label="Site plan"
        onWheel={(e) => {
          const [mx, my] = toMetres(e)
          const k = e.deltaY > 0 ? 1.15 : 1 / 1.15
          setView((v) => ({ span: Math.min(2000, Math.max(10, v.span * k)), cx: mx + (v.cx - mx) * k, cy: my + (v.cy - my) * k }))
        }}
        onPointerDown={(e) => { drag.current = { x: e.clientX, y: e.clientY, cx: view.cx, cy: view.cy, moved: false } }}
        onPointerMove={(e) => {
          const d = drag.current
          if (!d || !(e.buttons & 1)) return
          const dx = (e.clientX - d.x) * px, dy = (e.clientY - d.y) * px
          if (Math.abs(e.clientX - d.x) + Math.abs(e.clientY - d.y) > 3) d.moved = true
          if (d.moved) setView((v) => ({ ...v, cx: d.cx - dx, cy: d.cy + dy }))
        }}
        onPointerUp={(e) => {
          const d = drag.current
          drag.current = null
          if (d?.moved) return
          if (p.drawing && p.onDraw) p.onDraw(toMetres(e))
        }}
        onDoubleClick={() => p.drawing && p.onFinish?.()}
        style={{ cursor: p.drawing ? 'crosshair' : 'grab', touchAction: 'none' }}>
        <rect x={vb[0]} y={vb[1]} width={vb[2]} height={vb[3]} fill="#fbfbfb" />
        {tiles.map((t) => <image key={t.key} href={t.href} x={t.x} y={t.y} width={t.w} height={t.h} preserveAspectRatio="none" opacity={0.9} />)}

        {(p.context ?? []).map((r, i) => <path key={i} d={path(r)} fill="#e4e4e4" stroke="#9a9a9a" strokeWidth={px} />)}
        {(p.candidates ?? []).map((c) => (
          <path key={c.id} d={path(c.ring)} className={`cand ${c.kind}${p.picked === c.id ? ' on' : ''}`} strokeWidth={px * (p.picked === c.id ? 2.5 : 1.2)}
            onPointerUp={(e) => { if (!drag.current?.moved) { e.stopPropagation(); p.onPick?.(c.id) } }}>
            <title>{c.label}</title>
          </path>
        ))}

        {p.buildable && p.buildable.length > 2 && <path d={path(p.buildable)} fill="rgba(26,86,219,0.05)" stroke="#1a56db" strokeWidth={px * 1.2} strokeDasharray={`${px * 6} ${px * 4}`} />}
        {p.footprint && <path d={path(p.footprint)} fill="rgba(31,31,31,0.12)" stroke="#1f1f1f" strokeWidth={px * 1.6} />}

        {p.boundary && p.boundary.map((a, i) => {
          const b = p.boundary![(i + 1) % p.boundary!.length]
          const mid: Pt = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
          const [cx, cy] = centroid(p.boundary!)
          const nx = cx - mid[0], ny = cy - mid[1], L = Math.hypot(nx, ny) || 1
          const on = p.edge === i
          return (
            <g key={i} className="edge" onPointerUp={(e) => { if (!drag.current?.moved && !p.drawing) { e.stopPropagation(); p.onEdge?.(on ? null : i) } }}>
              <line x1={a[0]} y1={-a[1]} x2={b[0]} y2={-b[1]} stroke="transparent" strokeWidth={px * 14} />
              <line x1={a[0]} y1={-a[1]} x2={b[0]} y2={-b[1]} stroke={on ? '#1a56db' : '#000'} strokeWidth={px * (on ? 3 : 1.8)} />
              <text x={mid[0] + (nx / L) * px * 14} y={-(mid[1] + (ny / L) * px * 14)} fontSize={px * 11} textAnchor="middle" dominantBaseline="middle"
                fill={on ? '#1a56db' : '#444'}>{edgeD(i) ? `${edgeD(i)} m` : '0'}</text>
            </g>
          )
        })}

        {p.drawing && (
          <g>
            <path d={path(p.drawing, false)} fill="none" stroke="#1a56db" strokeWidth={px * 2} />
            {p.drawing.map(([x, y], i) => <circle key={i} cx={x} cy={-y} r={px * 4} fill={i === 0 ? '#1a56db' : '#fff'} stroke="#1a56db" strokeWidth={px * 1.5} />)}
          </g>
        )}

        <g transform={`translate(${vb[0] + vb[2] - px * 34}, ${vb[1] + px * 40})`}>
          <path d={`M0,${-px * 22} L${px * 7},${px * 6} L0,0 L${-px * 7},${px * 6} Z`} fill="#1f1f1f" />
          <text y={-px * 26} fontSize={px * 11} textAnchor="middle">N</text>
        </g>
        {(() => {
          const len = [5, 10, 20, 50, 100, 200, 500].find((l) => l / px > 70) ?? 500
          const x0 = vb[0] + px * 16, y0 = vb[1] + vb[3] - px * 18
          return (
            <g>
              <line x1={x0} y1={y0} x2={x0 + len} y2={y0} stroke="#1f1f1f" strokeWidth={px * 2} />
              <text x={x0 + len / 2} y={y0 - px * 6} fontSize={px * 10} textAnchor="middle">{len} m</text>
            </g>
          )
        })()}
        {map !== 'none' && <text x={vb[0] + vb[2] - px * 8} y={vb[1] + vb[3] - px * 6} fontSize={px * 9} textAnchor="end" fill="#555">{ATTRIBUTION[map]}</text>}
      </svg>
    </div>
  )
}
