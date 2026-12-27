import { useEffect, useState } from 'react'
import type { PreviewAxes } from '../api/client'
import type { Intent, SoilLayer } from '../api/types'
import { parseList } from '../util'

export type StageId = 'gis' | 'architecture' | 'structural' | 'mep' | 'render'

export interface PreviewForm {
  axes: PreviewAxes
  soils: Record<string, Intent['soil_profile']>
  rebuild: (s: number, ag: number, soil: string, col: number) => Intent
}

interface Props {
  stage: StageId
  intent: Intent
  onChange: (next: Intent) => void
  preview?: PreviewForm
}

const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v))

// A text input for a list of numbers that only commits when the text parses.
function ListInput({ value, onCommit, disabled }: { value: number[]; onCommit: (v: number[]) => void; disabled?: boolean }) {
  const [text, setText] = useState(value.join(', '))
  useEffect(() => setText(value.join(', ')), [value])
  return (
    <input value={text} disabled={disabled} onChange={(e) => setText(e.target.value)}
      onBlur={() => {
        const v = parseList(text)
        if (v.length && v.every(Number.isFinite)) onCommit(v)
        else setText(value.join(', '))
      }} />
  )
}

function Num({ label, unit, value, onChange, step = 0.01, disabled }: {
  label: string; unit?: string; value: number | undefined; onChange: (v: number) => void; step?: number; disabled?: boolean
}) {
  return (
    <div className="field">
      <label>{label}{unit && <span className="unit">{unit}</span>}</label>
      <input type="number" step={step} value={value ?? ''} disabled={disabled}
        onChange={(e) => e.target.value !== '' && onChange(Number(e.target.value))} />
    </div>
  )
}

function Seg<T extends number | string>({ options, value, label, onPick }: { options: T[]; value: T; label: (v: T) => string; onPick: (v: T) => void }) {
  return (
    <div className="seg">
      {options.map((o) => (
        <button key={String(o)} className={o === value || (typeof o === 'number' && Math.abs((o as number) - (value as number)) < 1e-6) ? 'on' : ''} onClick={() => onPick(o)}>
          {label(o)}
        </button>
      ))}
    </div>
  )
}

function soilKey(soils: Record<string, Intent['soil_profile']>, sp: Intent['soil_profile']) {
  const t = JSON.stringify(sp)
  return Object.keys(soils).find((k) => JSON.stringify(soils[k]) === t) ?? ''
}

export default function BriefForm({ stage, intent: P, onChange, preview }: Props) {
  const set = (fn: (d: Intent) => void) => {
    const d = clone(P)
    fn(d)
    onChange(d)
  }
  const locked = !!preview
  const n = P.building.storey_heights.length
  const ag = P.site.seismic.ag_g
  const col = P.building.columns[0]?.b ?? 0.5
  const soil = preview ? soilKey(preview.soils, P.soil_profile) : ''
  const pv = (s = n, a = ag, so = soil, c = col) => {
    if (!preview) return
    const next = preview.rebuild(s, a, so, c)
    next.project = clone(P.project)
    onChange(next)
  }

  if (stage === 'gis') {
    return (
      <div className="form">
        <h3>Seismic action</h3>
        {preview ? (
          <div className="field">
            <label>Peak ground acceleration ag <span className="unit">g</span></label>
            <Seg options={preview.axes.ag_g} value={ag} label={(a) => a.toFixed(2)} onPick={(a) => pv(n, a)} />
          </div>
        ) : (
          <div className="row3">
            <Num label="ag" unit="g" value={ag} onChange={(v) => set((d) => { d.site.seismic.ag_g = v })} />
            <Num label="F0" value={P.site.seismic.F0} step={0.05} onChange={(v) => set((d) => { d.site.seismic.F0 = v })} />
            <Num label="Tc*" unit="s" value={P.site.seismic.Tc_star} onChange={(v) => set((d) => { d.site.seismic.Tc_star = v })} />
          </div>
        )}
        <div className="row2">
          <Num label="Behaviour factor q" value={P.site.seismic.q} disabled={locked} step={0.1} onChange={(v) => set((d) => { d.site.seismic.q = v })} />
          <Num label="Ground slope" unit="°" value={P.site.slope_deg} disabled={locked} step={1} onChange={(v) => set((d) => { d.site.slope_deg = v })} />
        </div>
        <h3>Soil profile</h3>
        {preview && (
          <div className="field">
            <label>Profile</label>
            <select value={soil} onChange={(e) => pv(n, ag, e.target.value)}>
              {preview.axes.soil.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          </div>
        )}
        <table className="mini-table">
          <thead><tr><th>Layer</th><th>t (m)</th><th>φ′ (°)</th><th>cu (kPa)</th><th>Vs (m/s)</th></tr></thead>
          <tbody>
            {P.soil_profile.layers.map((L: SoilLayer, i) => (
              <tr key={i}>
                <td><input value={L.name} disabled={locked} onChange={(e) => set((d) => { d.soil_profile.layers[i].name = e.target.value })} /></td>
                <td><input type="number" step={0.1} value={L.thickness} disabled={locked} onChange={(e) => set((d) => { d.soil_profile.layers[i].thickness = Number(e.target.value) })} /></td>
                <td><input type="number" step={1} value={L.phi} disabled={locked} onChange={(e) => set((d) => { d.soil_profile.layers[i].phi = Number(e.target.value) })} /></td>
                <td><input type="number" step={5} value={L.cu ?? ''} disabled={locked || L.kind !== 'cohesive'} onChange={(e) => set((d) => { d.soil_profile.layers[i].cu = Number(e.target.value) })} /></td>
                <td><input type="number" step={10} value={L.Vs} disabled={locked} onChange={(e) => set((d) => { d.soil_profile.layers[i].Vs = Number(e.target.value) })} /></td>
              </tr>
            ))}
          </tbody>
        </table>
        <Num label="Groundwater depth" unit="m" value={P.soil_profile.groundwater_depth} disabled={locked} step={0.5} onChange={(v) => set((d) => { d.soil_profile.groundwater_depth = v })} />
      </div>
    )
  }

  if (stage === 'architecture') {
    return (
      <div className="form">
        <h3>Massing</h3>
        {preview ? (
          <div className="field">
            <label>Storeys</label>
            <Seg options={preview.axes.storeys} value={n} label={(s) => String(s)} onPick={(s) => pv(s)} />
          </div>
        ) : (
          <div className="field">
            <label>Storey heights <span className="unit">m, ground floor first</span></label>
            <ListInput value={P.building.storey_heights} onCommit={(v) => set((d) => {
              d.building.storey_heights = v
              d.building.wind_level_forces = {
                X: v.map((_, i) => d.building.wind_level_forces?.X[i] ?? 28),
                Y: v.map((_, i) => d.building.wind_level_forces?.Y[i] ?? 46),
              }
            })} />
          </div>
        )}
        <div className="field">
          <label>Grid X <span className="unit">m</span></label>
          <ListInput value={P.building.grid_x} disabled={locked} onCommit={(v) => set((d) => { d.building.grid_x = v; delete d.building.grid_names_x })} />
        </div>
        <div className="field">
          <label>Grid Y <span className="unit">m</span></label>
          <ListInput value={P.building.grid_y} disabled={locked} onCommit={(v) => set((d) => { d.building.grid_y = v; delete d.building.grid_names_y })} />
        </div>
        <h3>Use and loads</h3>
        <div className="row2">
          <Num label="Finishes G2" unit="kN/m²" value={P.building.loads.G2_floor} disabled={locked} step={0.1} onChange={(v) => set((d) => { d.building.loads.G2_floor = v })} />
          <Num label="Imposed Q" unit="kN/m²" value={P.building.loads.Q_floor} disabled={locked} step={0.5} onChange={(v) => set((d) => { d.building.loads.Q_floor = v })} />
        </div>
      </div>
    )
  }

  // structural
  return (
    <div className="form">
      <h3>Frame</h3>
      {preview ? (
        <div className="field">
          <label>Columns, lower storeys <span className="unit">upper storeys 0.10 m smaller</span></label>
          <Seg options={preview.axes.column} value={col} label={(c) => `${(c * 100).toFixed(0)}×${(c * 100).toFixed(0)}`} onPick={(c) => pv(n, ag, soil, c)} />
        </div>
      ) : (
        <div className="field">
          <label>Columns <span className="unit">storeys · b × h (m)</span></label>
          <table className="mini-table">
            <thead><tr><th>From</th><th>To</th><th>b</th><th>h</th><th /></tr></thead>
            <tbody>
              {P.building.columns.map((c, i) => (
                <tr key={i}>
                  {([0, 1] as const).map((j) => (
                    <td key={j}><input type="number" value={c.storeys[j]} onChange={(e) => set((d) => { d.building.columns[i].storeys[j] = Number(e.target.value) })} /></td>
                  ))}
                  <td><input type="number" step={0.05} value={c.b} onChange={(e) => set((d) => { d.building.columns[i].b = Number(e.target.value) })} /></td>
                  <td><input type="number" step={0.05} value={c.h} onChange={(e) => set((d) => { d.building.columns[i].h = Number(e.target.value) })} /></td>
                  <td>{P.building.columns.length > 1 && <button className="link-btn" onClick={() => set((d) => { d.building.columns.splice(i, 1) })}>×</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <button className="link-btn" onClick={() => set((d) => { d.building.columns.push({ storeys: [n, n], b: 0.4, h: 0.4 }) })}>+ Add range</button>
        </div>
      )}
      <div className="row3">
        <Num label="Beam b" unit="m" value={P.building.beams.b} disabled={locked} step={0.05} onChange={(v) => set((d) => { d.building.beams.b = v })} />
        <Num label="Beam h" unit="m" value={P.building.beams.h} disabled={locked} step={0.05} onChange={(v) => set((d) => { d.building.beams.h = v })} />
        <Num label="Slab" unit="m" value={P.building.slab_thickness} disabled={locked} onChange={(v) => set((d) => { d.building.slab_thickness = v })} />
      </div>
      <div className="row2">
        <div className="field">
          <label>Concrete</label>
          <select value={P.building.concrete} disabled={locked} onChange={(e) => set((d) => { d.building.concrete = e.target.value })}>
            {['C25/30', 'C28/35', 'C30/37', 'C32/40', 'C35/45', 'C40/50'].map((g) => <option key={g}>{g}</option>)}
          </select>
        </div>
        <div className="field">
          <label>Reinforcement</label>
          <select value={P.building.rebar} disabled={locked} onChange={(e) => set((d) => { d.building.rebar = e.target.value })}>
            {['B450C', 'B500B', 'B500C'].map((g) => <option key={g}>{g}</option>)}
          </select>
        </div>
      </div>
      <h3>Foundations</h3>
      <div className="row2">
        <Num label="Footing depth" unit="m" value={P.foundations.depth} disabled={locked} step={0.1} onChange={(v) => set((d) => { d.foundations.depth = v })} />
        <Num label="Settlement limit" unit="mm" value={(P.foundations.settlement_limit ?? 0.025) * 1000} disabled={locked} step={5} onChange={(v) => set((d) => { d.foundations.settlement_limit = v / 1000 })} />
      </div>
    </div>
  )
}
