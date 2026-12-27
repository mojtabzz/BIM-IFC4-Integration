// Planning and coordination checks on the architecture, in the browser (mirror of
// aecpipe.architecture.metrics / architecture_checks). They update as you edit; the engine run is the record.
import type { Check, Intent, Metrics, Result } from './api/types'
import { area, baysInFootprint, buildable, covers, differenceArea, frameToEnu, gridNames, inside, nodesOf, type Pt } from './geo'

const rect = (c: { x: number; y: number; w: number; d: number }): Pt[] => [[c.x, c.y], [c.x + c.w, c.y], [c.x + c.w, c.y + c.d], [c.x, c.y + c.d]]

export function archMetrics(P: Intent): Metrics {
  const A = P.architecture
  const fp = A.footprint
  const bays = baysInFootprint(A.grid.x, A.grid.y, fp)
  const fa = area(fp)
  const coreA = A.cores.reduce((s, c) => s + c.w * c.d, 0)
  const n = A.storeys.length
  const bayRects: Pt[][] = bays.map(([ix, iy]) => [[A.grid.x[ix], A.grid.y[iy]], [A.grid.x[ix + 1], A.grid.y[iy]], [A.grid.x[ix + 1], A.grid.y[iy + 1]], [A.grid.x[ix], A.grid.y[iy + 1]]])
  // footprint area outside the bays: subtract each bay in turn (bays don't overlap)
  let outside = fa
  for (const r of bayRects) outside -= fa - differenceArea(fp, r)
  const m: Metrics = {
    footprint_m2: +fa.toFixed(1), perimeter_m: +fp.reduce((s, p, i) => s + Math.hypot(fp[(i + 1) % fp.length][0] - p[0], fp[(i + 1) % fp.length][1] - p[1]), 0).toFixed(1),
    storeys: n, height_m: +A.storeys.reduce((s, x) => s + x.height, 0).toFixed(2), gfa_m2: +(fa * n).toFixed(1),
    core_m2: +(coreA * n).toFixed(1), net_m2: +((fa - coreA) * n).toFixed(1), bays: bays.length,
    grid_covered_m2: +(fa - outside).toFixed(1), outside_grid_m2: +Math.max(0, outside).toFixed(2), by_use: {},
  }
  for (const s of A.storeys) m.by_use[s.use ?? 'residential'] = +((m.by_use[s.use ?? 'residential'] ?? 0) + fa - coreA).toFixed(1)
  const B = P.site.boundary
  if (B && B.length > 2) {
    const plot = area(B)
    m.plot_m2 = +plot.toFixed(1)
    m.buildable_m2 = +area(buildable(B, P.site.setbacks)).toFixed(1)
    m.coverage = plot ? +(fa / plot).toFixed(3) : null
    m.far = plot ? +((fa * n) / plot).toFixed(3) : null
  }
  return m
}

function chk(id: string, rule: string, title: string, element: string, measured: string, required: string, result: Result, clause: string, utilisation: number | null = null): Check {
  return { id, rule, title, element, measured, required, result, severity: result === 'fail' ? 'major' : 'minor', clause, utilisation, stage: 'A1' }
}

export function archChecks(P: Intent, M = archMetrics(P)): Check[] {
  const A = P.architecture, S = P.site, rules = S.rules ?? {}
  const out: Check[] = []
  if (S.boundary && S.boundary.length > 2) {
    const fpE = frameToEnu(A.footprint, A.frame)
    const bl = buildable(S.boundary, S.setbacks)
    const off = differenceArea(fpE, bl)
    const worst = Math.max(0, ...fpE.filter((p) => !covers(bl, p, 0.01)).map((p) => Math.min(...bl.map((a, i) => {
      const b = bl[(i + 1) % bl.length], dx = b[0] - a[0], dy = b[1] - a[1], L = dx * dx + dy * dy
      const t = L ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L)) : 0
      return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)
    }))))
    const ok = off < 0.05
    out.push(chk('ARCH-SETBACK', 'ARCH-SETBACK', 'Footprint within the setback lines', 'Building', ok ? 'inside' : `${off.toFixed(1)} m² outside, up to ${worst.toFixed(2)} m`, 'inside the buildable area', ok ? 'pass' : 'fail', 'Local planning rules (setbacks from the plot boundary)'))
    if (rules.max_coverage && M.coverage != null) out.push(chk('ARCH-COVERAGE', 'ARCH-COVERAGE', 'Site coverage', 'Building', M.coverage.toFixed(2), `≤ ${rules.max_coverage.toFixed(2)}`, M.coverage <= rules.max_coverage ? 'pass' : 'fail', 'Local planning rules', +(M.coverage / rules.max_coverage).toFixed(3)))
    if (rules.max_far && M.far != null) out.push(chk('ARCH-FAR', 'ARCH-FAR', 'Floor area ratio', 'Building', M.far.toFixed(2), `≤ ${rules.max_far.toFixed(2)}`, M.far <= rules.max_far ? 'pass' : 'fail', 'Local planning rules', +(M.far / rules.max_far).toFixed(3)))
  }
  if (rules.max_height) out.push(chk('ARCH-HEIGHT', 'ARCH-HEIGHT', 'Building height', 'Building', `${M.height_m.toFixed(2)} m`, `≤ ${rules.max_height.toFixed(2)} m`, M.height_m <= rules.max_height ? 'pass' : 'fail', 'Local planning rules', +(M.height_m / rules.max_height).toFixed(3)))
  if (M.outside_grid_m2 > 0.5) out.push(chk('ARCH-GRID-COVER', 'ARCH-GRID-COVER', 'Footprint covered by structural bays', 'Building', `${M.outside_grid_m2.toFixed(1)} m² outside the bays`, 'all floor area on bays', 'review', 'Coordination: the slab overhangs the frame there; add grid lines, check the cantilever, or trim the footprint'))
  const bays = baysInFootprint(A.grid.x, A.grid.y, A.footprint)
  const nodes = nodesOf(bays)
  const [nx, ny] = gridNames(A.grid)
  for (const c of A.cores) {
    const r = rect(c)
    const hits = [...nodes].map((k) => k.split(',').map(Number)).filter(([ix, iy]) => {
      const x = A.grid.x[ix], y = A.grid.y[iy]
      return x > c.x + 0.01 && x < c.x + c.w - 0.01 && y > c.y + 0.01 && y < c.y + c.d - 0.01
    }).map(([ix, iy]) => `${ny[iy]}${nx[ix]}`)
    const within = r.every((p) => covers(A.footprint, p, 0.01)) && inside([c.x + c.w / 2, c.y + c.d / 2], A.footprint)
    const ok = !hits.length && within
    out.push(chk(`ARCH-CORE-${c.id}`, 'ARCH-CORE', `${c.kind[0].toUpperCase()}${c.kind.slice(1)} core placement`, c.id, ok ? 'clear' : hits.length ? `columns ${hits.join(', ')} inside the core` : 'outside the footprint', 'inside the footprint, no column inside', ok ? 'pass' : 'review', 'Coordination: cores are architectural in this model (not shear walls)'))
  }
  return out
}
