// GIS stage output: ground category, the design spectrum with the building's periods on it,
// the soil column, and the site-level checks.
import type { Bundle, Intent } from '../api/types'
import { RESULT_LABEL } from '../util'

function designSpectrum(sp: Record<string, number | string>, q: number) {
  const ag = Number(sp.ag), S = Number(sp.S), F0 = Number(sp.F0 ?? 2.5)
  const TB = Number(sp.TB), TC = Number(sp.TC), TD = Number(sp.TD)
  const eta = 1 / q
  return (T: number) => {
    let v: number
    if (T < TB) v = ag * S * eta * F0 * (T / TB + (1 / (eta * F0)) * (1 - T / TB))
    else if (T < TC) v = ag * S * eta * F0
    else if (T < TD) v = ag * S * eta * F0 * (TC / T)
    else v = ag * S * eta * F0 * ((TC * TD) / (T * T))
    return T >= TB ? Math.max(v, 0.2 * ag) : v
  }
}

function Spectrum({ bundle }: { bundle: Bundle }) {
  const sp = bundle.site.spectrum
  const f = designSpectrum(sp, bundle.intent.site.seismic.q)
  const w = 460, h = 200, l = 44, b = 30, t = 14, r = 12
  const Tmax = 4
  const pts = Array.from({ length: 201 }, (_, i) => (i / 200) * Tmax)
  const ymax = Math.max(...pts.map(f)) * 1.15
  const X = (T: number) => l + (T / Tmax) * (w - l - r)
  const Y = (v: number) => h - b - (v / ymax) * (h - b - t)
  const path = pts.map((T, i) => `${i ? 'L' : 'M'}${X(T).toFixed(1)} ${Y(f(T)).toFixed(1)}`).join('')
  const T1 = bundle.modal.on_springs
  const yt = [0, ymax / 3, (2 * ymax) / 3].map((v) => +v.toFixed(3))
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="spectrum" role="img" aria-label="Design response spectrum">
      {yt.map((v) => (
        <g key={v}>
          <line x1={l} x2={w - r} y1={Y(v)} y2={Y(v)} stroke="#e5e5e5" />
          <text x={l - 6} y={Y(v) + 4} textAnchor="end" fontSize="10" fill="#666">{v.toFixed(2)}</text>
        </g>
      ))}
      {[0, 1, 2, 3, 4].map((T) => <text key={T} x={X(T)} y={h - b + 14} textAnchor="middle" fontSize="10" fill="#666">{T}</text>)}
      <line x1={l} x2={w - r} y1={h - b} y2={h - b} stroke="#000" />
      <text x={(l + w) / 2} y={h - 3} textAnchor="middle" fontSize="10" fill="#666">Period T (s)</text>
      <text x={10} y={t + 4} fontSize="10" fill="#666">Sd (g)</text>
      <path d={path} fill="none" stroke="#000" strokeWidth="1.5" />
      {(['X', 'Y'] as const).map((d, i) => (
        <g key={d}>
          <line x1={X(T1[d])} x2={X(T1[d])} y1={Y(f(T1[d]))} y2={h - b} stroke="#1a56db" strokeDasharray="3 3" />
          <circle cx={X(T1[d])} cy={Y(f(T1[d]))} r="3.5" fill="#1a56db" />
          <text x={X(T1[d]) + 6} y={Y(f(T1[d])) - 6 - i * 12} fontSize="10" fill="#1a56db">T1,{d} = {T1[d].toFixed(2)} s</text>
        </g>
      ))}
    </svg>
  )
}

function SoilColumn({ intent }: { intent: Intent }) {
  const layers = intent.soil_profile.layers
  const total = layers.reduce((s, L) => s + L.thickness, 0)
  const show = Math.min(total, 20)
  const w = 330, h = 260, x0 = 78, cw = 64, top = 10
  const Y = (z: number) => top + (Math.min(z, show) / show) * (h - top - 10)
  const fill: Record<string, string> = { fill: '#efe9de', granular: '#f6efd7', cohesive: '#e3e7ee', rock: '#dcdcdc' }
  let z = 0
  const gw = intent.soil_profile.groundwater_depth
  const D = intent.foundations.depth
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="soil" role="img" aria-label="Soil profile">
      {layers.map((L, i) => {
        const z0 = z
        z += L.thickness
        if (z0 >= show) return null
        return (
          <g key={i}>
            <rect x={x0} y={Y(z0)} width={cw} height={Y(z) - Y(z0)} fill={fill[L.kind] ?? '#eee'} stroke="#000" strokeWidth="0.8" />
            <text x={x0 + cw + 8} y={(Y(z0) + Y(z)) / 2 - 2} fontSize="11" fill="#000">{L.name}</text>
            <text x={x0 + cw + 8} y={(Y(z0) + Y(z)) / 2 + 11} fontSize="10" fill="#666">
              {L.thickness} m · Vs {L.Vs} m/s{L.kind === 'cohesive' && L.cu ? ` · cu ${L.cu} kPa` : ` · φ′ ${L.phi}°`}
            </text>
          </g>
        )
      })}
      <line x1={x0 - 4} x2={x0 + cw} y1={Y(gw)} y2={Y(gw)} stroke="#1a56db" strokeDasharray="4 3" />
      <text x={x0 - 8} y={Y(gw) + 3} textAnchor="end" fontSize="10" fill="#1a56db">GWT {gw} m</text>
      <rect x={x0 + cw / 2 - 12} y={Y(D) - 6} width="24" height="6" fill="#000" />
      <line x1={x0 - 4} x2={x0 + cw / 2 - 12} y1={Y(D) - 3} y2={Y(D) - 3} stroke="#000" strokeWidth="0.6" />
      <text x={x0 - 8} y={Y(D)} textAnchor="end" fontSize="10" fill="#000">footing {D} m</text>
      {total > show && <text x={x0} y={h - 1} fontSize="9" fill="#666">first {show} m of {total} m shown</text>}
    </svg>
  )
}

export default function SiteView({ bundle }: { bundle: Bundle }) {
  const s = bundle.site
  const site = bundle.checks.filter((c) => c.element === 'Site' || c.rule === 'GEO-WEAK-LAYER' || c.rule === 'GEO-LIQUEFACTION-SCREEN')
  return (
    <div className="site-view">
      <div className="figures">
        <div><span>Ground category</span><b>{s.ground_category}</b><small>Vs,eq {s.vs_eq} m/s</small></div>
        <div><span>Topography</span><b>{s.topography}</b><small>slope {bundle.intent.site.slope_deg ?? 0}°</small></div>
        <div><span>Soil factor S</span><b>{Number(s.spectrum.S).toFixed(2)}</b><small>TC {Number(s.spectrum.TC).toFixed(2)} s</small></div>
        <div><span>Base shear X</span><b>{bundle.seismic.X.Fb.toFixed(0)} kN</b><small>Sd {bundle.seismic.X.Sd_g.toFixed(3)} g</small></div>
      </div>
      <div className="site-grid">
        <figure>
          <figcaption>Design spectrum ({String(s.spectrum.code)}, q = {bundle.intent.site.seismic.q}) with the first periods on soil springs</figcaption>
          <Spectrum bundle={bundle} />
        </figure>
        <figure>
          <figcaption>Soil profile</figcaption>
          <SoilColumn intent={bundle.intent} />
        </figure>
      </div>
      <h4>Site checks</h4>
      <table className="plain-table">
        <tbody>
          {site.map((c) => (
            <tr key={c.id}>
              <td><span className={`pill ${c.result}`}>{RESULT_LABEL[c.result]}</span></td>
              <td>{c.title}<div className="muted small">{c.element} · {c.measured}</div></td>
              <td className="muted small">{c.clause}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
