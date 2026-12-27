// Structural inputs: materials, sections, loads, wind, and the footings you size.
import type { PreviewAxes } from '../api/client'
import type { Intent } from '../api/types'
import { clone, Num, Seg } from './fields'

const CONCRETE = ['C25/30', 'C28/35', 'C30/37', 'C32/40', 'C35/45', 'C40/50']
const REBAR = ['B450C', 'B500B', 'B500C']
const LOADS: [string, string, string][] = [
  ['G2_floor', 'Finishes and partitions', 'kN/m²'], ['G2_roof', 'Roof finishes', 'kN/m²'],
  ['facade_line', 'Facade', 'kN/m'], ['parapet_line', 'Parapet', 'kN/m'], ['Q_roof', 'Roof imposed', 'kN/m²'], ['snow', 'Snow', 'kN/m²'],
]

interface Props {
  intent: Intent
  onChange: (i: Intent) => void
  preview?: { axes: PreviewAxes; pick: (col: number) => void }
}

export default function StructureForm({ intent: P, onChange, preview }: Props) {
  const set = (fn: (d: Intent) => void) => { const d = clone(P); fn(d); onChange(d) }
  const St = P.structure
  const n = P.architecture.storeys.length
  const locked = !!preview
  const F = St.footings ?? { B: 1.8, L: 1.8, t: 0.5, depth: 1.5, concrete: 'C25/30', overrides: {} }
  return (
    <div className="form">
      <h3>Materials</h3>
      <div className="row2">
        <div className="field"><label>Concrete</label>
          <select value={St.concrete ?? 'C30/37'} disabled={locked} onChange={(e) => set((d) => { d.structure.concrete = e.target.value })}>{CONCRETE.map((c) => <option key={c}>{c}</option>)}</select></div>
        <div className="field"><label>Reinforcement</label>
          <select value={St.rebar ?? 'B450C'} disabled={locked} onChange={(e) => set((d) => { d.structure.rebar = e.target.value })}>{REBAR.map((c) => <option key={c}>{c}</option>)}</select></div>
      </div>

      <h3>Columns</h3>
      {preview && (
        <div className="field">
          <label>Lower columns <span className="unit">preview presets, upper 0.10 m smaller</span></label>
          <Seg options={preview.axes.column} value={St.columns[0]?.b ?? 0.5} label={(c) => `${c * 100}×${c * 100}`} onPick={preview.pick} />
        </div>
      )}
      <table className="mini-table">
        <thead><tr><th>From</th><th>To</th><th>b (m)</th><th>h (m)</th><th /></tr></thead>
        <tbody>
          {St.columns.map((c, i) => (
            <tr key={i}>
              <td><input type="number" min={1} max={n} value={c.storeys[0]} disabled={locked} onChange={(e) => set((d) => { d.structure.columns[i].storeys[0] = Number(e.target.value) })} /></td>
              <td><input type="number" min={1} max={n} value={c.storeys[1]} disabled={locked} onChange={(e) => set((d) => { d.structure.columns[i].storeys[1] = Number(e.target.value) })} /></td>
              <td><input type="number" step={0.05} value={c.b} disabled={locked} onChange={(e) => set((d) => { d.structure.columns[i].b = Number(e.target.value) })} /></td>
              <td><input type="number" step={0.05} value={c.h} disabled={locked} onChange={(e) => set((d) => { d.structure.columns[i].h = Number(e.target.value) })} /></td>
              <td>{!locked && St.columns.length > 1 && <button className="link-btn" onClick={() => set((d) => { d.structure.columns.splice(i, 1) })} aria-label="Remove range">×</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {!locked && <button className="link-btn" onClick={() => set((d) => { const last = d.structure.columns[d.structure.columns.length - 1]; d.structure.columns.push({ storeys: [Math.min(n, last.storeys[1] + 1), n], b: last.b, h: last.h }) })}>+ Add a size range</button>}

      <h3>Beams and slabs</h3>
      <div className="row3">
        <Num label="Beam b" unit="m" value={St.beams.b} disabled={locked} step={0.05} onChange={(v) => set((d) => { d.structure.beams.b = v })} />
        <Num label="Beam h" unit="m" value={St.beams.h} disabled={locked} step={0.05} onChange={(v) => set((d) => { d.structure.beams.h = v })} />
        <Num label="Slab" unit="m" value={St.slab_thickness} disabled={locked} step={0.01} onChange={(v) => set((d) => { d.structure.slab_thickness = v })} />
      </div>

      <h3>Loads</h3>
      <p className="muted small">Imposed floor load follows the storey uses (residential 2.0, office 3.0, retail 4.0 kN/m² …).</p>
      <div className="row2">
        {LOADS.map(([k, label, unit]) => (
          <Num key={k} label={label} unit={unit} step={0.1} value={St.loads[k]} disabled={locked} onChange={(v) => set((d) => { d.structure.loads[k] = v })} />
        ))}
      </div>
      <div className="row2">
        <Num label="Wind peak pressure qp" unit="kN/m²" step={0.05} value={St.wind?.qp ?? 0} disabled={locked} onChange={(v) => set((d) => { d.structure.wind = { cf: d.structure.wind?.cf ?? 1.3, qp: v } })} />
        <Num label="Force coefficient cf" step={0.05} value={St.wind?.cf ?? 1.3} disabled={locked} onChange={(v) => set((d) => { d.structure.wind = { qp: d.structure.wind?.qp ?? 0, cf: v } })} />
      </div>

      <h3>Footings <span className="unit muted">sized by you</span></h3>
      <p className="muted small">{P.site.soil
        ? 'Verified against the soil profile of the GIS stage (bearing, sliding, eccentricity, settlement). Resize single footings in the Foundations tab.'
        : 'No soil profile on the site, so they are modelled and exported but not verified. Add a profile in the GIS stage, or send the Foundations table to your geotechnical engineer.'}</p>
      <div className="row2">
        <Num label="B" unit="m" step={0.1} value={F.B} disabled={locked} onChange={(v) => set((d) => { d.structure.footings = { ...F, ...d.structure.footings, B: v } })} />
        <Num label="L" unit="m" step={0.1} value={F.L} disabled={locked} onChange={(v) => set((d) => { d.structure.footings = { ...F, ...d.structure.footings, L: v } })} />
        <Num label="Thickness" unit="m" step={0.05} value={F.t} disabled={locked} onChange={(v) => set((d) => { d.structure.footings = { ...F, ...d.structure.footings, t: v } })} />
        <Num label="Founding depth" unit="m" step={0.1} value={F.depth} disabled={locked} onChange={(v) => set((d) => { d.structure.footings = { ...F, ...d.structure.footings, depth: v } })} />
      </div>
      <div className="field"><label>Footing concrete</label>
        <select value={F.concrete ?? 'C25/30'} disabled={locked} onChange={(e) => set((d) => { d.structure.footings = { ...F, ...d.structure.footings, concrete: e.target.value } })}>{CONCRETE.map((c) => <option key={c}>{c}</option>)}</select></div>
    </div>
  )
}
