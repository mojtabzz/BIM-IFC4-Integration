// The pipeline as the app's navigation: GIS → Architecture → Structural → MEP → Render,
// drawn like boxes and arrows on a diagram canvas. Each box opens its stage.
import type { Result } from '../api/types'
export type StageId = 'gis' | 'architecture' | 'structural' | 'mep' | 'render'

export interface StageStatus {
  id: StageId
  name: string
  line: string
  result: Result | 'none'
  built: boolean
}

const W = 120, H = 60, GAP = 40, PAD = 2

export default function Pipeline({ stages, active, onOpen }: { stages: StageStatus[]; active: StageId; onOpen: (id: StageId) => void }) {
  const width = stages.length * W + (stages.length - 1) * GAP + PAD * 2
  return (
    <svg className="pipeline" viewBox={`0 0 ${width} ${H + 26}`} width={width} height={H + 26} role="img" aria-label="Design pipeline">
      <defs>
        <marker id="pipe-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0 0L10 5L0 10z" fill="#000" />
        </marker>
      </defs>
      {stages.slice(0, -1).map((s, i) => {
        const x = PAD + i * (W + GAP) + W
        return <line key={s.id} x1={x} y1={PAD + H / 2} x2={x + GAP - 1} y2={PAD + H / 2} stroke="#000" strokeWidth="1" markerEnd="url(#pipe-arrow)" />
      })}
      {stages.map((s, i) => {
        const x = PAD + i * (W + GAP)
        const on = s.id === active
        return (
          <g key={s.id} className={`stage-box${on ? ' on' : ''}${s.built ? '' : ' unbuilt'}`} onClick={() => onOpen(s.id)} role="button" tabIndex={0}
            onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onOpen(s.id)}>
            <rect x={x} y={PAD} width={W} height={H} fill={on ? '#f3f6ff' : '#fff'} stroke={on ? '#1a56db' : '#000'} strokeWidth={on ? 2 : 1}
              strokeDasharray={s.built ? undefined : '4 3'} />
            <text x={x + W / 2} y={PAD + H / 2 + 4} textAnchor="middle" fontSize="13" fill={s.built ? '#000' : '#777'}>{s.name}</text>
            {s.result !== 'none' && <circle cx={x + W - 10} cy={PAD + 10} r="4" className={`dot ${s.result}`} />}
            <text x={x + W / 2} y={PAD + H + 18} textAnchor="middle" fontSize="11" fill="#666">{s.line}</text>
          </g>
        )
      })}
    </svg>
  )
}
