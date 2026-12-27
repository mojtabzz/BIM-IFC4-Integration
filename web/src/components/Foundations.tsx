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
  const verified = bundle.model.footings.length > 0 && bundle.model.footings.every((f) => f.verified)
  const geoBy = (id: string) => bundle.checks.filter((c) => c.element === id && c.stage === 'G2')
  const worstOf = (id: string, rule: string) => geoBy(id).filter((c) => c.rule === rule).reduce<number | null>((m, c) => (c.utilisation != null && (m == null || c.utilisation > m) ? c.utilisation : m), null)
  const csv = ['grid,B_m,L_m,t_m,depth_m,G_kN,Q_kN,ULS_N_max_kN,seismic_N_min_kN,seismic_H_max_kN,seismic_M_max_kNm,N_over_area_kPa,bearing_util,sliding_util,settlement_mm,result',
    ...rows.map(({ f, G, Q, uls, smin, H, M }) => [f.grid, f.B, f.L, f.t, f.D, G.toFixed(1), Q, uls, smin, H, M, f.q_design_kPa ?? '',
      worstOf(f.id, 'GEO-BEARING') ?? '', worstOf(f.id, 'GEO-SLIDING') ?? '', f.settlement_mm ?? '', f.verified ? f.result : 'not verified'].join(','))].join('\n')
  const u = (v: number | null) => (v == null ? '—' : <span className={v > 1 ? 'fail-t' : ''}>{v.toFixed(2)}</span>)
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
      <p className="muted small" style={{ maxWidth: 720 }}>
        {verified
          ? `Design actions at each column base (N compression) and the verification of the footings you sized against the soil profile (${bundle.geotech?.approach ?? ''}): bearing, sliding, eccentricity and settlement. Change a footing's B or L to resize it and run again.`
          : 'Design actions at each column base (N compression). There is no soil profile on the site, so the footings you sized are not verified: add one in the GIS stage, or send this table to the geotechnical engineer.'}
      </p>
      <div className="table-scroll"><table className="checks-table">
        <thead>
          <tr><th>Base</th><th>B (m)</th><th>L (m)</th><th>t · depth (m)</th>{verified && <><th>Result</th><th>Bearing</th><th>Sliding</th><th>Settlement (mm)</th></>}<th>G (kN)</th><th>Q (kN)</th><th>ULS N max</th><th>Seismic N min</th><th>Seismic H max</th><th>Seismic M max</th><th>N / area (kPa)</th></tr>
        </thead>
        <tbody>
          {rows.map(({ f, G, Q, uls, smin, H, M }) => (
            <tr key={f.id}>
              <td className="mono">{f.grid}</td>
              <td>{onChange ? <input className="cell-input" type="number" step={0.1} defaultValue={f.B} onBlur={(e) => Number(e.target.value) !== f.B && ov(f.grid, 'B', Number(e.target.value))} /> : f.B.toFixed(2)}</td>
              <td>{onChange ? <input className="cell-input" type="number" step={0.1} defaultValue={f.L} onBlur={(e) => Number(e.target.value) !== f.L && ov(f.grid, 'L', Number(e.target.value))} /> : f.L.toFixed(2)}</td>
              <td>{f.t.toFixed(2)} · {f.D.toFixed(2)}</td>
              {verified && <>
                <td><span className={`pill ${f.result}`}>{f.result}</span></td>
                <td>{u(worstOf(f.id, 'GEO-BEARING'))}</td><td>{u(worstOf(f.id, 'GEO-SLIDING'))}</td>
                <td>{f.settlement_mm?.toFixed(1) ?? '—'}</td>
              </>}
              <td>{G.toFixed(0)}</td><td>{Q.toFixed(0)}</td><td>{uls.toFixed(0)}</td><td>{smin.toFixed(0)}</td><td>{H.toFixed(0)}</td><td>{M.toFixed(0)}</td>
              <td>{f.q_design_kPa?.toFixed(0) ?? '—'}</td>
            </tr>
          ))}
        </tbody>
      </table></div>
    </div>
  )
}
