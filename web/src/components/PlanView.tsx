// Architecture stage output: the structural grid in plan and the storeys in section, drawn from the
// intent (and the run, for column sizes and footing outlines).
import type { Bundle, Intent } from '../api/types'

export function Plan({ intent, bundle }: { intent: Intent; bundle?: Bundle }) {
  const gx = intent.building.grid_x, gy = intent.building.grid_y
  const nx = intent.building.grid_names_x ?? gx.map((_, i) => String(i + 1))
  const ny = intent.building.grid_names_y ?? gy.map((_, i) => String.fromCharCode(65 + i))
  const W = Math.max(...gx) - Math.min(...gx), D = Math.max(...gy) - Math.min(...gy)
  const pad = 48, scale = Math.min(520 / Math.max(W, 1), 300 / Math.max(D, 1))
  const w = W * scale + pad * 2, h = D * scale + pad * 2
  const X = (x: number) => pad + (x - Math.min(...gx)) * scale
  const Y = (y: number) => h - pad - (y - Math.min(...gy)) * scale // y up
  const col = intent.building.columns[0]
  const fnd = new Map(bundle?.model.footings.map((f) => [f.grid, f]) ?? [])
  return (
    <svg viewBox={`0 0 ${w} ${h + 20}`} className="plan" role="img" aria-label="Ground floor plan">
      {gx.map((x, i) => gy.map((y, j) => {
        const f = fnd.get(`${ny[j]}${nx[i]}`)
        return f ? <rect key={`f${i}${j}`} x={X(x) - (f.B * scale) / 2} y={Y(y) - (f.L * scale) / 2} width={f.B * scale} height={f.L * scale} fill="none" stroke="#999" strokeDasharray="3 2" /> : null
      }))}
      {gx.map((x, i) => (
        <g key={`x${i}`}>
          <line x1={X(x)} x2={X(x)} y1={pad - 22} y2={h - pad + 10} stroke="#888" strokeDasharray="6 3 1 3" strokeWidth="0.8" />
          <circle cx={X(x)} cy={pad - 32} r="10" fill="#fff" stroke="#000" />
          <text x={X(x)} y={pad - 28} textAnchor="middle" fontSize="11">{nx[i]}</text>
        </g>
      ))}
      {gy.map((y, j) => (
        <g key={`y${j}`}>
          <line x1={pad - 22} x2={w - pad + 10} y1={Y(y)} y2={Y(y)} stroke="#888" strokeDasharray="6 3 1 3" strokeWidth="0.8" />
          <circle cx={pad - 32} cy={Y(y)} r="10" fill="#fff" stroke="#000" />
          <text x={pad - 32} y={Y(y) + 4} textAnchor="middle" fontSize="11">{ny[j]}</text>
        </g>
      ))}
      {gy.map((y, j) => <line key={`by${j}`} x1={X(Math.min(...gx))} x2={X(Math.max(...gx))} y1={Y(y)} y2={Y(y)} stroke="#000" strokeWidth={Math.max(intent.building.beams.b * scale, 1.5)} strokeOpacity="0.18" />)}
      {gx.map((x, i) => <line key={`bx${i}`} x1={X(x)} x2={X(x)} y1={Y(Math.min(...gy))} y2={Y(Math.max(...gy))} stroke="#000" strokeWidth={Math.max(intent.building.beams.b * scale, 1.5)} strokeOpacity="0.18" />)}
      {col && gx.map((x, i) => gy.map((y, j) => (
        <rect key={`c${i}${j}`} x={X(x) - (col.b * scale) / 2} y={Y(y) - (col.h * scale) / 2} width={col.b * scale} height={col.h * scale} fill="#000" />
      )))}
      {gx.slice(0, -1).map((x, i) => (
        <text key={`dx${i}`} x={(X(x) + X(gx[i + 1])) / 2} y={h - pad + 26} textAnchor="middle" fontSize="11" fill="#444">{(gx[i + 1] - x).toFixed(2)}</text>
      ))}
      {gy.slice(0, -1).map((y, j) => (
        <text key={`dy${j}`} x={w - pad + 18} y={(Y(y) + Y(gy[j + 1])) / 2 + 4} fontSize="11" fill="#444">{(gy[j + 1] - y).toFixed(2)}</text>
      ))}
      <text x={pad} y={h + 14} fontSize="10" fill="#666">Ground floor · columns {col ? `${col.b * 1000}×${col.h * 1000} mm` : ''} · footings dashed (last run) · m</text>
    </svg>
  )
}

export function Section({ intent }: { intent: Intent }) {
  const hs = intent.building.storey_heights
  const H = hs.reduce((a, b) => a + b, 0)
  const scale = 300 / Math.max(H, 1)
  const w = 220, h = H * scale + 40
  let z = 0
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="section" role="img" aria-label="Storey section">
      <line x1={10} x2={w - 10} y1={h - 20} y2={h - 20} stroke="#000" />
      {hs.map((s, i) => {
        z += s
        const y = h - 20 - z * scale
        return (
          <g key={i}>
            <line x1={40} x2={150} y1={y} y2={y} stroke="#000" strokeWidth="1.5" />
            <text x={156} y={y + 4} fontSize="10" fill="#444">{i === hs.length - 1 ? 'Roof' : `L${i + 1}`} +{z.toFixed(1)}</text>
            <text x={34} y={y + (s * scale) / 2 + 4} textAnchor="end" fontSize="10" fill="#666">{s}</text>
          </g>
        )
      })}
      <line x1={40} x2={40} y1={h - 20} y2={h - 20 - H * scale} stroke="#000" />
      <line x1={150} x2={150} y1={h - 20} y2={h - 20 - H * scale} stroke="#000" />
      <line x1={95} x2={95} y1={h - 20} y2={h - 20 - H * scale} stroke="#000" strokeOpacity="0.4" />
      <text x={10} y={h - 6} fontSize="10" fill="#666">Section · storey heights in m · total {H.toFixed(1)} m</text>
    </svg>
  )
}
