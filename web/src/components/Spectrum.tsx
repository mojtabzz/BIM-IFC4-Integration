// Design response spectrum with the building's first-mode periods on it.
import type { Bundle } from '../api/types'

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

export default function Spectrum({ bundle }: { bundle: Bundle }) {
  const sp = bundle.site.spectrum
  const f = designSpectrum(sp, bundle.intent.site.seismic.q)
  const w = 460, h = 200, l = 44, b = 30, t = 14, r = 12
  const Tmax = 4
  const pts = Array.from({ length: 201 }, (_, i) => (i / 200) * Tmax)
  const ymax = Math.max(...pts.map(f)) * 1.15
  const X = (T: number) => l + (T / Tmax) * (w - l - r)
  const Y = (v: number) => h - b - (v / ymax) * (h - b - t)
  const path = pts.map((T, i) => `${i ? 'L' : 'M'}${X(T).toFixed(1)} ${Y(f(T)).toFixed(1)}`).join('')
  const T1 = bundle.modal.T1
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
