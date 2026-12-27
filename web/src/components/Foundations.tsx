// Foundation actions at every column base, for the geotechnical engineer, and the footings you sized.
import { useState } from 'react'
import type { Bundle, Intent } from '../api/types'
import { clone } from './fields'

interface Props { bundle: Bundle; intent: Intent; onChange?: (i: Intent) => void }

export default function Foundations({ bundle, intent, onChange }: Props) {
  const [copied, setCopied] = useState(false)
  const rows = bundle.model.footings.map((f) => {
    const r = bundle.reactions[f.grid]
    const ch = r?.characteristic ?? {}
    return {
      f, G: (ch.G1?.N ?? 0) + (ch.G2?.N ?? 0), Q: ch.Q?.N ?? 0, uls: r?.uls?.N_max ?? 0, smin: r?.seismic?.N_min ?? 0,
      H: r?.seismic?.H_max ?? 0, M: r?.seismic?.M_max ?? 0,
    }
  })
  const csv = ['grid,B_m,L_m,t_m,depth_m,G_kN,Q_kN,ULS_N_max_kN,seismic_N_min_kN,seismic_H_max_kN,seismic_M_max_kNm,N_over_area_kPa',
    ...rows.map(({ f, G, Q, uls, smin, H, M }) => [f.grid, f.B, f.L, f.t, f.D, G.toFixed(1), Q, uls, smin, H, M, f.q_design_kPa ?? ''].join(','))].join('\n')
  const ov = (grid: string, key: 'B' | 'L', v: number) => onChange?.((() => {
    const d = clone(intent)
    const F = d.structure.footings!
    F.overrides = { ...(F.overrides ?? {}), [grid]: { ...(F.overrides?.[grid] ?? {}), [key]: v } }
    return d
  })())
  return (
    <div className="foundations">
      <div className="report-tools">
        <button className="btn" onClick={() => navigator.clipboard.writeText(csv).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500) }).catch(() => setCopied(false))}>{copied ? 'Copied' : 'Copy table (CSV)'}</button>
      </div>
      <p className="muted small" style={{ maxWidth: 640 }}>Design actions at each column base from this run (N compression). The footings are sized by you and not verified by the platform: send this table to the geotechnical engineer for bearing, sliding and settlement. Change a footing's B or L to resize it; the next run models and exports it.</p>
      <table className="checks-table">
        <thead>
          <tr><th>Base</th><th>B (m)</th><th>L (m)</th><th>t · depth (m)</th><th>G (kN)</th><th>Q (kN)</th><th>ULS N max</th><th>Seismic N min</th><th>Seismic H max</th><th>Seismic M max</th><th>N / area (kPa)</th></tr>
        </thead>
        <tbody>
          {rows.map(({ f, G, Q, uls, smin, H, M }) => (
            <tr key={f.id}>
              <td className="mono">{f.grid}</td>
              <td>{onChange ? <input className="cell-input" type="number" step={0.1} defaultValue={f.B} onBlur={(e) => Number(e.target.value) !== f.B && ov(f.grid, 'B', Number(e.target.value))} /> : f.B.toFixed(2)}</td>
              <td>{onChange ? <input className="cell-input" type="number" step={0.1} defaultValue={f.L} onBlur={(e) => Number(e.target.value) !== f.L && ov(f.grid, 'L', Number(e.target.value))} /> : f.L.toFixed(2)}</td>
              <td>{f.t.toFixed(2)} · {f.D.toFixed(2)}</td>
              <td>{G.toFixed(0)}</td><td>{Q.toFixed(0)}</td><td>{uls.toFixed(0)}</td><td>{smin.toFixed(0)}</td><td>{H.toFixed(0)}</td><td>{M.toFixed(0)}</td>
              <td>{f.q_design_kPa?.toFixed(0) ?? '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
