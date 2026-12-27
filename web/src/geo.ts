// Site and building geometry, mirroring engine/aecpipe/architecture.py so the editor can show areas,
// setbacks, bays and planning checks as you edit, before the engine runs. The engine stays the authority.
//
// Site (ENU): metres east / north of site.origin. Building frame: metres along the grid, placed with
// ENU = (frame.x, frame.y) + R(angle) · (X, Y).
import * as pc from 'polygon-clipping'

export type Pt = [number, number]
export interface Frame { x: number; y: number; angle_deg: number }

const A = 6378137
const E2 = 6.69437999014e-3
const TOL = 0.05

// ------------------------------------------------------------------------------------ geodesy
function scales(lat0: number): [number, number] {
  const phi = (lat0 * Math.PI) / 180
  const s2 = Math.sin(phi) ** 2
  const m = (A * (1 - E2)) / (1 - E2 * s2) ** 1.5
  const n = A / Math.sqrt(1 - E2 * s2)
  return [(m * Math.PI) / 180, (n * Math.cos(phi) * Math.PI) / 180]
}
const r3 = (v: number) => Math.round(v * 1000) / 1000

export function lonlatToEnu(pts: Pt[], lon0: number, lat0: number): Pt[] {
  const [my, mx] = scales(lat0)
  return pts.map(([lon, lat]) => [r3((lon - lon0) * mx), r3((lat - lat0) * my)])
}

export function enuToLonlat(pts: Pt[], lon0: number, lat0: number): Pt[] {
  const [my, mx] = scales(lat0)
  return pts.map(([x, y]) => [lon0 + x / mx, lat0 + y / my])
}

export function frameToEnu(pts: Pt[], f: Frame): Pt[] {
  const a = (f.angle_deg * Math.PI) / 180, c = Math.cos(a), s = Math.sin(a)
  return pts.map(([x, y]) => [f.x + c * x - s * y, f.y + s * x + c * y])
}

export function enuToFrame(pts: Pt[], f: Frame): Pt[] {
  const a = (f.angle_deg * Math.PI) / 180, c = Math.cos(a), s = Math.sin(a)
  return pts.map(([x, y]) => [c * (x - f.x) + s * (y - f.y), -s * (x - f.x) + c * (y - f.y)])
}

// ------------------------------------------------------------------------------------ polygons
export function signedArea(p: Pt[]): number {
  let s = 0
  for (let i = 0; i < p.length; i++) {
    const [x1, y1] = p[i], [x2, y2] = p[(i + 1) % p.length]
    s += x1 * y2 - x2 * y1
  }
  return s / 2
}
export const area = (p: Pt[]) => Math.abs(signedArea(p))
export const ccw = (p: Pt[]): Pt[] => (signedArea(p) < 0 ? [...p].reverse() : p)

export function centroid(p: Pt[]): Pt {
  let cx = 0, cy = 0, a = 0
  for (let i = 0; i < p.length; i++) {
    const [x1, y1] = p[i], [x2, y2] = p[(i + 1) % p.length]
    const f = x1 * y2 - x2 * y1
    cx += (x1 + x2) * f
    cy += (y1 + y2) * f
    a += f
  }
  if (Math.abs(a) < 1e-12) return [p.reduce((s, q) => s + q[0], 0) / p.length, p.reduce((s, q) => s + q[1], 0) / p.length]
  return [cx / (3 * a), cy / (3 * a)]
}

export function inside(pt: Pt, poly: Pt[]): boolean {
  let c = false
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j]
    if (yi > pt[1] !== yj > pt[1] && pt[0] < ((xj - xi) * (pt[1] - yi)) / (yj - yi) + xi) c = !c
  }
  return c
}

export function distToSegment(p: Pt, a: Pt, b: Pt): number {
  const dx = b[0] - a[0], dy = b[1] - a[1]
  const L = dx * dx + dy * dy
  const t = L ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L)) : 0
  return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)
}

const distToRing = (p: Pt, poly: Pt[]) => Math.min(...poly.map((a, i) => distToSegment(p, a, poly[(i + 1) % poly.length])))
export const covers = (poly: Pt[], p: Pt, tol = TOL) => inside(p, poly) || distToRing(p, poly) <= tol

export function selfIntersects(p: Pt[]): boolean {
  const n = p.length
  const cross = (a: Pt, b: Pt, c: Pt) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
  for (let i = 0; i < n; i++) {
    for (let j = i + 1; j < n; j++) {
      if (Math.abs(i - j) <= 1 || (i === 0 && j === n - 1)) continue
      const a = p[i], b = p[(i + 1) % n], c = p[j], d = p[(j + 1) % n]
      if (cross(a, b, c) * cross(a, b, d) < 0 && cross(c, d, a) * cross(c, d, b) < 0) return true
    }
  }
  return false
}

const toPc = (p: Pt[]): pc.Polygon => [[...p, p[0]]]
const ringsOf = (mp: pc.MultiPolygon): Pt[][] => mp.map((poly) => poly[0].slice(0, -1) as Pt[])
const mpArea = (mp: pc.MultiPolygon) => mp.reduce((s, poly) => s + area(poly[0] as Pt[]) - poly.slice(1).reduce((h, r) => h + area(r as Pt[]), 0), 0)

function segmentBuffer(a: Pt, b: Pt, d: number): pc.Polygon {
  const ang = Math.atan2(b[1] - a[1], b[0] - a[0])
  const ring: Pt[] = []
  const N = 16
  for (let k = 0; k <= N; k++) {               // half-circle around b, then around a
    const t = ang - Math.PI / 2 + (Math.PI * k) / N
    ring.push([b[0] + d * Math.cos(t), b[1] + d * Math.sin(t)])
  }
  for (let k = 0; k <= N; k++) {
    const t = ang + Math.PI / 2 + (Math.PI * k) / N
    ring.push([a[0] + d * Math.cos(t), a[1] + d * Math.sin(t)])
  }
  return [[...ring, ring[0]]]
}

export interface Setbacks { default?: number; edges?: Record<string, number> }

/** Plot minus a strip along each edge: every point is at least that edge's setback from it. */
export function buildable(boundary: Pt[], sb: Setbacks | undefined): Pt[] {
  if (boundary.length < 3) return []
  const d0 = sb?.default ?? 0
  const strips = boundary.map((p, i) => {
    const d = sb?.edges?.[String(i)] ?? d0
    return d > 0 ? segmentBuffer(p, boundary[(i + 1) % boundary.length], d) : null
  }).filter((s): s is pc.Polygon => !!s)
  if (!strips.length) return boundary
  const out = ringsOf(pc.difference(toPc(boundary), ...strips))
  return out.length ? out.reduce((a, b) => (area(a) >= area(b) ? a : b)) : []
}

export function intersectionArea(a: Pt[], b: Pt[]): number {
  return a.length > 2 && b.length > 2 ? mpArea(pc.intersection(toPc(a), toPc(b))) : 0
}
export function differenceArea(a: Pt[], b: Pt[]): number {
  if (a.length < 3) return 0
  return b.length < 3 ? area(a) : mpArea(pc.difference(toPc(a), toPc(b)))
}

// ------------------------------------------------------------------------------------ frames
function hull(pts: Pt[]): Pt[] {
  const p = [...pts].sort((a, b) => a[0] - b[0] || a[1] - b[1])
  const cr = (o: Pt, a: Pt, b: Pt) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
  const lo: Pt[] = [], hi: Pt[] = []
  for (const q of p) { while (lo.length >= 2 && cr(lo[lo.length - 2], lo[lo.length - 1], q) <= 0) lo.pop(); lo.push(q) }
  for (const q of [...p].reverse()) { while (hi.length >= 2 && cr(hi[hi.length - 2], hi[hi.length - 1], q) <= 0) hi.pop(); hi.push(q) }
  return lo.slice(0, -1).concat(hi.slice(0, -1))
}

/** Frame aligned with the longest side of the minimum rotated rectangle, origin at its lower-left corner. */
export function fitFrame(poly: Pt[]): Frame {
  const h = hull(poly)
  let best = { a: Infinity, ang: 0, w: 0, d: 0 }
  for (let i = 0; i < h.length; i++) {
    const [x1, y1] = h[i], [x2, y2] = h[(i + 1) % h.length]
    const ang = Math.atan2(y2 - y1, x2 - x1)
    const loc = enuToFrame(h, { x: 0, y: 0, angle_deg: (ang * 180) / Math.PI })
    const xs = loc.map((p) => p[0]), ys = loc.map((p) => p[1])
    const w = Math.max(...xs) - Math.min(...xs), d = Math.max(...ys) - Math.min(...ys)
    if (w * d < best.a - 1e-9) best = { a: w * d, ang, w, d }
  }
  let deg = (best.ang * 180) / Math.PI
  if (best.d > best.w) deg += 90                               // X along the long side
  deg = ((((deg + 90) % 180) + 180) % 180) - 90
  const fr = { x: 0, y: 0, angle_deg: Math.round(deg * 1000) / 1000 }
  const loc = enuToFrame(poly, fr)
  const [ox, oy] = frameToEnu([[Math.min(...loc.map((p) => p[0])), Math.min(...loc.map((p) => p[1]))]], fr)[0]
  return { x: r3(ox), y: r3(oy), angle_deg: fr.angle_deg }
}

export function placeOnSite(footprint: Pt[], boundary: Pt[], sb: Setbacks | undefined): Frame {
  const fr = fitFrame(boundary)
  const bl = buildable(boundary, sb)
  const [tx, ty] = centroid(bl.length ? bl : boundary)
  const [cx, cy] = centroid(footprint)
  const a = (fr.angle_deg * Math.PI) / 180
  return { x: r3(tx - (Math.cos(a) * cx - Math.sin(a) * cy)), y: r3(ty - (Math.sin(a) * cx + Math.cos(a) * cy)), angle_deg: fr.angle_deg }
}

export function simplify(poly: Pt[], tol: number): Pt[] {
  if (poly.length <= 4) return poly
  const dp = (pts: Pt[]): Pt[] => {
    if (pts.length < 3) return pts
    let dmax = 0, idx = 0
    for (let i = 1; i < pts.length - 1; i++) {
      const d = distToSegment(pts[i], pts[0], pts[pts.length - 1])
      if (d > dmax) { dmax = d; idx = i }
    }
    return dmax > tol ? dp(pts.slice(0, idx + 1)).slice(0, -1).concat(dp(pts.slice(idx))) : [pts[0], pts[pts.length - 1]]
  }
  const far = poly.reduce((bi, p, i) => (Math.hypot(p[0] - poly[0][0], p[1] - poly[0][1]) > Math.hypot(poly[bi][0] - poly[0][0], poly[bi][1] - poly[0][1]) ? i : bi), 0)
  const a = dp(poly.slice(0, far + 1)), b = dp([...poly.slice(far), poly[0]])
  const out = a.slice(0, -1).concat(b.slice(0, -1))
  return out.length >= 3 ? out : poly
}

export function outlineToFootprint(polyEnu: Pt[]): { frame: Frame; footprint: Pt[] } {
  const pts = simplify(polyEnu, 0.3)
  const frame = fitFrame(pts)
  const fp = ccw(enuToFrame(pts, frame).map(([x, y]) => [Math.round(x * 100) / 100, Math.round(y * 100) / 100] as Pt))
  return { frame, footprint: fp }
}

// ------------------------------------------------------------------------------------ grid
export interface Grid { x: number[]; y: number[]; names_x?: string[]; names_y?: string[] }

export function gridNames(g: Grid): [string[], string[]] {
  return [g.names_x ?? g.x.map((_, i) => String(i + 1)), g.names_y ?? g.y.map((_, i) => String.fromCharCode(65 + i))]
}

export function baysInFootprint(gx: number[], gy: number[], fp: Pt[], tol = TOL): [number, number][] {
  const out: [number, number][] = []
  if (fp.length < 3) return out
  for (let ix = 0; ix < gx.length - 1; ix++) {
    for (let iy = 0; iy < gy.length - 1; iy++) {
      const c: Pt = [(gx[ix] + gx[ix + 1]) / 2, (gy[iy] + gy[iy + 1]) / 2]
      const corners: Pt[] = [[gx[ix], gy[iy]], [gx[ix + 1], gy[iy]], [gx[ix], gy[iy + 1]], [gx[ix + 1], gy[iy + 1]]]
      if (inside(c, fp) && corners.every((p) => covers(fp, p, tol))) out.push([ix, iy])
    }
  }
  return out
}

export function nodesOf(bays: [number, number][]): Set<string> {
  const s = new Set<string>()
  for (const [ix, iy] of bays) for (const dx of [0, 1]) for (const dy of [0, 1]) s.add(`${ix + dx},${iy + dy}`)
  return s
}

const r2 = (v: number) => Math.round(v * 100) / 100
const letters = (n: number) => Array.from({ length: n }, (_, i) => (i < 26 ? String.fromCharCode(65 + i) : `A${String.fromCharCode(65 + i - 26)}`))

/** Grid lines at the footprint's corners, spans subdivided to max_span and merged below min_span. */
export function autoGrid(fp: Pt[], target = 6.0, minSpan = 3.0, maxSpan = 7.5): Grid {
  const axis = (vals: number[], lo: number, hi: number) => {
    const lines = [...new Set([...vals, lo, hi].map(r2))].sort((a, b) => a - b)
    const merged = [lines[0]]
    for (const v of lines.slice(1)) {
      if (v - merged[merged.length - 1] < minSpan && v !== lines[lines.length - 1]) continue
      if (v - merged[merged.length - 1] < minSpan && merged.length > 1) { merged[merged.length - 1] = v; continue }
      merged.push(v)
    }
    const out = [merged[0]]
    for (let i = 0; i + 1 < merged.length; i++) {
      const a = merged[i], b = merged[i + 1]
      let n = Math.max(1, Math.ceil((b - a) / maxSpan - 1e-9))
      if ((b - a) / n < minSpan && n > 1) n -= 1
      if (n === 1 && b - a > maxSpan) n = Math.max(1, Math.round((b - a) / target))
      for (let k = 1; k <= n; k++) out.push(r2(a + ((b - a) * k) / n))
    }
    return out
  }
  const xs = fp.map((p) => p[0]), ys = fp.map((p) => p[1])
  const gx = axis(xs, Math.min(...xs), Math.max(...xs)), gy = axis(ys, Math.min(...ys), Math.max(...ys))
  return { x: gx, y: gy, names_x: gx.map((_, i) => String(i + 1)), names_y: letters(gy.length) }
}

export function rectangle(w: number, d: number): Pt[] {
  return [[0, 0], [w, 0], [w, d], [0, d]]
}
