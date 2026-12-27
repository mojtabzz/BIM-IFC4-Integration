// Architecture stage: shape the building (footprint, storeys, grid, cores) on its plot, with live areas
// and planning checks. What you edit here is the intent; the structure is generated from it.
import { useMemo, useState } from 'react'
import type { PreviewAxes } from '../api/client'
import type { Core, Intent, Use } from '../api/types'
import { archChecks, archMetrics } from '../archChecks'
import { autoGrid, buildable, ccw, enuToFrame, fitFrame, gridNames, placeOnSite, rectangle, selfIntersects, simplify, type Pt } from '../geo'
import { clone, ListInput, Num, Seg } from './fields'
import Massing3D from './Massing3D'
import PlanEditor, { type Tool } from './PlanEditor'

const USES: Use[] = ['residential', 'office', 'retail', 'assembly', 'storage', 'parking']

interface Props {
  intent: Intent
  onChange: (i: Intent) => void
  preview?: { axes: PreviewAxes; pick: (storeys: number) => void }
}

const shapes: Record<string, (w: number, d: number) => Pt[]> = {
  Rectangle: (w, d) => rectangle(w, d),
  'L-shape': (w, d) => [[0, 0], [w, 0], [w, d * 0.5], [w * 0.4, d * 0.5], [w * 0.4, d], [0, d]],
  'U-shape': (w, d) => [[0, 0], [w, 0], [w, d], [w * 0.68, d], [w * 0.68, d * 0.45], [w * 0.32, d * 0.45], [w * 0.32, d], [0, d]],
  'T-shape': (w, d) => [[w * 0.3, 0], [w * 0.7, 0], [w * 0.7, d * 0.55], [w, d * 0.55], [w, d], [0, d], [0, d * 0.55], [w * 0.3, d * 0.55]],
}
const r2 = (v: number) => Math.round(v * 100) / 100

export default function ArchStage({ intent: P, onChange, preview }: Props) {
  const [tool, setTool] = useState<Tool>('footprint')
  const [view, setView] = useState<'plan' | '3d'>('plan')
  const [core, setCore] = useState<string | null>(null)
  const [w, setW] = useState(24)
  const [d, setD] = useState(14)
  const A = P.architecture
  const set = (fn: (q: Intent) => void) => { const q = clone(P); fn(q); onChange(q) }
  const M = useMemo(() => archMetrics(P), [P])
  const checks = useMemo(() => archChecks(P, M), [P, M])
  const crosses = selfIntersects(A.footprint)
  const [nx, ny] = gridNames(A.grid)

  const newShape = (pts: Pt[]) => set((q) => {
    q.architecture.footprint = pts.map(([x, y]) => [r2(x), r2(y)])
    q.architecture.grid = autoGrid(q.architecture.footprint)
    q.architecture.cores = q.architecture.cores.filter((c) => c.x + c.w <= Math.max(...pts.map((p) => p[0])) && c.y + c.d <= Math.max(...pts.map((p) => p[1])))
    if (q.site.boundary) q.architecture.frame = placeOnSite(q.architecture.footprint, q.site.boundary, q.site.setbacks)
    if (q.structure.footings) q.structure.footings.overrides = {}
  })
  const fillBuildable = () => {
    if (!P.site.boundary) return
    const bl = buildable(P.site.boundary, P.site.setbacks)
    if (bl.length < 3) return
    const fr = fitFrame(bl)
    set((q) => {
      const loc = ccw(simplify(enuToFrame(bl, fr), 0.3)).map(([x, y]) => [r2(x), r2(y)] as Pt)
      q.architecture.frame = fr
      q.architecture.footprint = loc
      q.architecture.grid = autoGrid(loc)
      q.architecture.cores = []
      if (q.structure.footings) q.structure.footings.overrides = {}
    })
  }
  const setStoreys = (n: number) => set((q) => {
    const st = q.architecture.storeys
    while (st.length < n) st.push({ name: `Level ${st.length}`, height: 3.2, use: st[st.length - 1]?.use ?? 'residential' })
    st.length = n
    const lower = Math.ceil(n / 2)
    const c = q.structure.columns[0] ?? { b: 0.5, h: 0.5 }
    const up = q.structure.columns[1] ?? { b: +(c.b - 0.1).toFixed(2), h: +(c.h - 0.1).toFixed(2) }
    q.structure.columns = [{ storeys: [1, lower], b: c.b, h: c.h }]
    if (n > lower) q.structure.columns.push({ storeys: [lower + 1, n], b: up.b, h: up.h })
  })
  const addCore = (kind: Core['kind']) => set((q) => {
    const xs = A.footprint.map((p) => p[0]), ys = A.footprint.map((p) => p[1])
    const n = q.architecture.cores.length + 1
    const [cw, cd] = kind === 'stair' ? [2.8, 4.6] : kind === 'lift' ? [2.0, 2.2] : [1.2, 1.2]
    const id = `K${n}`
    q.architecture.cores.push({ id, kind, x: r2((Math.min(...xs) + Math.max(...xs)) / 2 - cw / 2 + 0.3), y: r2((Math.min(...ys) + Math.max(...ys)) / 2 - cd / 2 + 0.25), w: cw, d: cd })
    setCore(id)
    setTool('cores')
  })
  const sel = A.cores.find((c) => c.id === core)

  return (
    <div className="stage">
      <aside className="panel inputs">
        <div className="form">
          <h3>Footprint</h3>
          <div className="row2">
            <Num label="Width" unit="m" step={0.5} value={w} onChange={setW} />
            <Num label="Depth" unit="m" step={0.5} value={d} onChange={setD} />
          </div>
          <div className="seg">
            {Object.keys(shapes).map((k) => <button key={k} onClick={() => newShape(shapes[k](w, d))}>{k}</button>)}
            <button disabled={!P.site.boundary} onClick={fillBuildable} title="Fill the buildable area of the plot">Fill buildable area</button>
          </div>
          <p className="muted small">Then drag the corners on the plan. A new shape refits the grid and centres the building on the plot.</p>
          <div className="row2">
            <Num label="Rotation" unit="°" step={1} value={A.frame.angle_deg} onChange={(v) => set((q) => { q.architecture.frame.angle_deg = v })} />
            <button className="btn" style={{ alignSelf: 'end' }} disabled={!P.site.boundary} onClick={() => set((q) => { q.architecture.frame = placeOnSite(q.architecture.footprint, q.site.boundary!, q.site.setbacks) })}>Align and centre on plot</button>
          </div>
          <div className="row2">
            <Num label="Move east" unit="m" step={0.5} value={A.frame.x} onChange={(v) => set((q) => { q.architecture.frame.x = v })} />
            <Num label="Move north" unit="m" step={0.5} value={A.frame.y} onChange={(v) => set((q) => { q.architecture.frame.y = v })} />
          </div>

          <h3>Storeys</h3>
          {preview ? (
            <div className="field">
              <label>Storeys <span className="unit">preview presets</span></label>
              <Seg options={preview.axes.storeys} value={A.storeys.length} label={(s) => String(s)} onPick={preview.pick} />
            </div>
          ) : (
            <Num label="Number of storeys" step={1} value={A.storeys.length} onChange={(v) => setStoreys(Math.max(1, Math.min(12, Math.round(v))))} />
          )}
          <table className="mini-table">
            <colgroup><col style={{ width: '34%' }} /><col style={{ width: '22%' }} /><col style={{ width: '44%' }} /></colgroup>
            <thead><tr><th>Storey</th><th>Height (m)</th><th>Use</th></tr></thead>
            <tbody>
              {A.storeys.map((s, i) => (
                <tr key={i}>
                  <td><input value={s.name} onChange={(e) => set((q) => { q.architecture.storeys[i].name = e.target.value })} /></td>
                  <td><input type="number" step={0.1} value={s.height} onChange={(e) => set((q) => { q.architecture.storeys[i].height = Number(e.target.value) })} /></td>
                  <td>
                    <select value={s.use ?? 'residential'} onChange={(e) => set((q) => { q.architecture.storeys[i].use = e.target.value as Use })}>
                      {USES.map((u) => <option key={u}>{u}</option>)}
                    </select>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          <h3>Grid</h3>
          <div className="field"><label>Lines along X ({nx.join(' ')}) <span className="unit">m</span></label><ListInput value={A.grid.x} onCommit={(v) => set((q) => { q.architecture.grid = { ...q.architecture.grid, x: [...v].sort((a, b) => a - b), names_x: v.map((_, i) => String(i + 1)) } })} /></div>
          <div className="field"><label>Lines along Y ({ny.join(' ')}) <span className="unit">m</span></label><ListInput value={A.grid.y} onCommit={(v) => set((q) => { q.architecture.grid = { ...q.architecture.grid, y: [...v].sort((a, b) => a - b), names_y: v.map((_, i) => String.fromCharCode(65 + i)) } })} /></div>
          <button className="btn" onClick={() => set((q) => { q.architecture.grid = autoGrid(q.architecture.footprint); if (q.structure.footings) q.structure.footings.overrides = {} })}>Fit grid to footprint</button>

          <h3>Cores</h3>
          <div className="seg">
            <button onClick={() => addCore('stair')}>+ Stair</button>
            <button onClick={() => addCore('lift')}>+ Lift</button>
            <button onClick={() => addCore('shaft')}>+ Shaft</button>
          </div>
          {A.cores.length > 0 && (
            <table className="mini-table">
              <thead><tr><th>Core</th><th>Kind</th><th>W</th><th>D</th><th /></tr></thead>
              <tbody>
                {A.cores.map((c, i) => (
                  <tr key={c.id} className={core === c.id ? 'sel' : ''} onClick={() => { setCore(c.id); setTool('cores') }}>
                    <td className="mono">{c.id}</td>
                    <td>
                      <select value={c.kind} onChange={(e) => set((q) => { q.architecture.cores[i].kind = e.target.value as Core['kind'] })}>
                        <option value="stair">stair</option><option value="lift">lift</option><option value="shaft">shaft</option>
                      </select>
                    </td>
                    <td><input type="number" step={0.1} value={c.w} onChange={(e) => set((q) => { q.architecture.cores[i].w = Number(e.target.value) })} /></td>
                    <td><input type="number" step={0.1} value={c.d} onChange={(e) => set((q) => { q.architecture.cores[i].d = Number(e.target.value) })} /></td>
                    <td><button className="link-btn" onClick={(e) => { e.stopPropagation(); set((q) => { q.architecture.cores.splice(i, 1) }) }} aria-label={`Remove ${c.id}`}>×</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {sel && <p className="muted small">{sel.id}: drag it on the plan; drag the blue square to resize.</p>}
        </div>
      </aside>

      <section className="panel out">
        <div className="editor-head">
          <h2>Architecture</h2>
          <div className="seg">
            <button className={view === 'plan' ? 'on' : ''} onClick={() => setView('plan')}>Plan</button>
            <button className={view === '3d' ? 'on' : ''} onClick={() => setView('3d')}>3D massing</button>
          </div>
          {view === 'plan' && (
            <div className="seg">
              {(['footprint', 'grid', 'cores'] as Tool[]).map((t) => <button key={t} className={tool === t ? 'on' : ''} onClick={() => setTool(t)}>{{ footprint: 'Edit footprint', grid: 'Move grid lines', cores: 'Move cores' }[t]}</button>)}
            </div>
          )}
        </div>
        {crosses && <p className="blocked">The footprint outline crosses itself: move a corner back.</p>}
        <div className="editor-body">
          {view === 'plan'
            ? <PlanEditor intent={P} onChange={onChange} tool={tool} selectedCore={core} onSelectCore={setCore} />
            : <Massing3D intent={P} />}
        </div>
        <div className="figures five">
          <div><span>Footprint</span><b>{M.footprint_m2.toFixed(0)}</b><small>m², perimeter {M.perimeter_m.toFixed(0)} m</small></div>
          <div><span>GFA</span><b>{M.gfa_m2.toFixed(0)}</b><small>m², net {M.net_m2.toFixed(0)} m²</small></div>
          <div><span>Height</span><b>{M.height_m.toFixed(1)}</b><small>m, {M.storeys} storeys</small></div>
          <div><span>Structural bays</span><b>{M.bays}</b><small>{M.outside_grid_m2 > 0.5 ? `${M.outside_grid_m2.toFixed(1)} m² outside the bays` : 'footprint fully on bays'}</small></div>
          <div><span>Coverage · FAR</span><b>{M.coverage != null ? `${(M.coverage * 100).toFixed(0)} %` : '—'}</b><small>FAR {M.far?.toFixed(2) ?? '—'}</small></div>
        </div>
        <h4>Checks on the architecture <span className="muted small">update as you edit</span></h4>
        <div className="check-grid">
          {checks.map((c) => (
            <div key={c.id} className="check-card">
              <div className="t"><span>{c.title}{c.rule === 'ARCH-CORE' ? ` ${c.element}` : ''}</span><span className={`pill ${c.result}`}>{c.result}</span></div>
              <div className="m">{c.measured}</div>
            </div>
          ))}
        </div>
      </section>
    </div>
  )
}
