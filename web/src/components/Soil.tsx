// Soil profile: an editable table of layers and a column chart with groundwater and the footing level.
import type { SoilKind, SoilLayer, SoilProfile } from '../api/types'

const KINDS: SoilKind[] = ['fill', 'granular', 'cohesive', 'rock']
const FILL: Record<string, string> = { fill: '#efe9de', granular: '#f6efd7', cohesive: '#e3e7ee', rock: '#dcdcdc' }

export const DEFAULT_LAYER: SoilLayer = { name: 'New layer', thickness: 3, kind: 'granular', gamma: 18.5, gamma_sat: 20, phi: 32, c: 0, E: 30000, nu: 0.3, Vs: 250 }

export function SoilColumn({ soil, footingDepth }: { soil: SoilProfile; footingDepth: number }) {
  const layers = soil.layers
  const total = layers.reduce((s, L) => s + L.thickness, 0)
  const show = Math.min(total, 20)
  const w = 340, h = 250, x0 = 84, cw = 64, top = 8
  const Y = (z: number) => top + (Math.min(z, show) / show) * (h - top - 12)
  let z = 0
  const gw = soil.groundwater_depth
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="soil" role="img" aria-label="Soil profile">
      {layers.map((L, i) => {
        const z0 = z
        z += L.thickness
        if (z0 >= show) return null
        return (
          <g key={i}>
            <rect x={x0} y={Y(z0)} width={cw} height={Y(z) - Y(z0)} fill={FILL[L.kind] ?? '#eee'} stroke="#000" strokeWidth="0.8" />
            <text x={x0 + cw + 8} y={(Y(z0) + Y(z)) / 2 - 2} fontSize="11" fill="#000">{L.name}</text>
            <text x={x0 + cw + 8} y={(Y(z0) + Y(z)) / 2 + 11} fontSize="10" fill="#666">
              {L.thickness} m{L.Vs ? ` · Vs ${L.Vs} m/s` : ''}{L.kind === 'cohesive' && L.cu ? ` · cu ${L.cu} kPa` : L.phi != null ? ` · φ′ ${L.phi}°` : ''}
            </text>
          </g>
        )
      })}
      {gw < show && <>
        <line x1={x0 - 4} x2={x0 + cw} y1={Y(gw)} y2={Y(gw)} stroke="#1a56db" strokeDasharray="4 3" />
        <text x={x0 - 8} y={Y(gw) + 3} textAnchor="end" fontSize="10" fill="#1a56db">water {gw} m</text>
      </>}
      <rect x={x0 + cw / 2 - 12} y={Y(footingDepth) - 6} width="24" height="6" fill="#000" />
      <text x={x0 - 8} y={Y(footingDepth) - 1} textAnchor="end" fontSize="10" fill="#000">footing {footingDepth} m</text>
      {total > show && <text x={x0} y={h - 1} fontSize="9" fill="#666">first {show} m of {total} m shown</text>}
    </svg>
  )
}

const num = (v: string) => (v.trim() === '' ? null : Number(v))

export function SoilEditor({ soil, onChange, disabled }: { soil: SoilProfile; onChange: (s: SoilProfile) => void; disabled?: boolean }) {
  const set = (fn: (s: SoilProfile) => void) => { const d: SoilProfile = JSON.parse(JSON.stringify(soil)); fn(d); onChange(d) }
  const cell = (i: number, k: keyof SoilLayer, step = 1) => (
    <input type="number" step={step} disabled={disabled} value={(soil.layers[i][k] as number | null | undefined) ?? ''}
      onChange={(e) => set((d) => { (d.layers[i] as unknown as Record<string, unknown>)[k] = num(e.target.value) })} />
  )
  return (
    <>
      <table className="mini-table soil-table">
        <thead>
          <tr><th>Layer</th><th>t (m)</th><th>Kind</th><th>γ</th><th>φ′</th><th>c′</th><th>cu</th><th>E (MPa)</th><th>Vs</th><th>N60</th><th /></tr>
        </thead>
        <tbody>
          {soil.layers.map((L, i) => (
            <tr key={i}>
              <td><input value={L.name} disabled={disabled} onChange={(e) => set((d) => { d.layers[i].name = e.target.value })} /></td>
              <td>{cell(i, 'thickness', 0.1)}</td>
              <td>
                <select value={L.kind} disabled={disabled} onChange={(e) => set((d) => { d.layers[i].kind = e.target.value as SoilKind })}>
                  {KINDS.map((k) => <option key={k}>{k}</option>)}
                </select>
              </td>
              <td>{cell(i, 'gamma', 0.5)}</td><td>{cell(i, 'phi')}</td><td>{cell(i, 'c')}</td><td>{cell(i, 'cu', 5)}</td>
              <td>
                <input type="number" step={1} disabled={disabled} value={L.E != null ? L.E / 1000 : ''}
                  onChange={(e) => set((d) => { d.layers[i].E = Number(e.target.value) * 1000 })} />
              </td>
              <td>{cell(i, 'Vs', 10)}</td><td>{cell(i, 'N60')}</td>
              <td>{!disabled && soil.layers.length > 1 && <button className="link-btn" aria-label={`Remove ${L.name}`} onClick={() => set((d) => { d.layers.splice(i, 1) })}>×</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {!disabled && <button className="link-btn" onClick={() => set((d) => { d.layers.push({ ...DEFAULT_LAYER }) })}>+ Add a layer</button>}
    </>
  )
}
