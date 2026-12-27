import type { Bundle, Check } from '../api/types'
import { elementStatus, fmtUtil, RESULT_LABEL, utilColor } from '../util'

interface Props {
  bundle: Bundle
  selected: string | null
  onSelect: (id: string | null) => void
}

function CheckCard({ c }: { c: Check }) {
  return (
    <div className="check-card">
      <div className="t"><span>{c.title}</span><span className={`pill ${c.result}`}>{RESULT_LABEL[c.result]}</span></div>
      <div className="m">{c.measured} · required {c.required}</div>
      <div className="bar"><span style={{ width: `${Math.min((c.utilisation ?? 0) * 100, 100)}%`, background: utilColor(c.utilisation) }} /></div>
      <div className="c">{c.clause} · util {fmtUtil(c.utilisation)}</div>
    </div>
  )
}

const byUtil = (a: Check, b: Check) => {
  const r = { fail: 0, review: 1, pass: 2 }
  return r[a.result] - r[b.result] || (b.utilisation ?? 0) - (a.utilisation ?? 0)
}

export default function Inspector({ bundle, selected, onSelect }: Props) {
  if (!selected) return <Overview bundle={bundle} onSelect={onSelect} />
  const checks = bundle.checks.filter((c) => c.element === selected).sort(byUtil)
  const mem = bundle.model.members.find((m) => m.id === selected)
  const fnd = bundle.model.footings.find((f) => f.id === selected)
  const design = mem ? (mem.kind === 'column' ? bundle.design.columns[mem.id] : bundle.design.beams[mem.id]) : undefined

  return (
    <div className="insp">
      <button className="link-btn" onClick={() => onSelect(null)}>← Run overview</button>
      <h3 className="mono" style={{ marginTop: 8 }}>{selected}</h3>
      {mem && (
        <>
          <div className="sub">{mem.kind === 'column' ? `Column, storey ${mem.storey}, grid ${mem.grid}` : `Beam, level ${mem.storey}`}</div>
          <dl className="kv">
            <dt>Section</dt><dd>{(mem.b * 1000).toFixed(0)} × {(mem.h * 1000).toFixed(0)} mm</dd>
            <dt>Length</dt><dd>{Math.hypot(mem.p2[0] - mem.p1[0], mem.p2[1] - mem.p1[1], mem.p2[2] - mem.p1[2]).toFixed(2)} m</dd>
            <dt>Highest utilisation</dt><dd>{fmtUtil(elementStatus(checks).get(mem.id)?.util)}</dd>
            {design && Object.entries(design).map(([k, v]) => (
              <Frag key={k} k={k} v={v} />
            ))}
          </dl>
        </>
      )}
      {fnd && (
        <>
          <div className="sub">Pad footing under grid {fnd.grid}: sized by you, {fnd.verified ? 'verified against the soil profile' : 'not verified (no soil profile)'}</div>
          <dl className="kv">
            <dt>Plan</dt><dd>{fnd.B.toFixed(2)} × {fnd.L.toFixed(2)} m</dd>
            <dt>Thickness</dt><dd>{fnd.t.toFixed(2)} m</dd>
            <dt>Founding depth</dt><dd>{fnd.D.toFixed(2)} m</dd>
            <dt>Design N (max)</dt><dd>{fnd.N_design.toFixed(0)} kN</dd>
            <dt>N / area</dt><dd>{fnd.q_design_kPa?.toFixed(0) ?? '—'} kPa</dd>
            <dt>Concrete</dt><dd>{fnd.concrete}</dd>
            {fnd.verified && <><dt>Settlement</dt><dd>{fnd.settlement_mm?.toFixed(1)} mm</dd><dt>q characteristic</dt><dd>{fnd.q_char?.toFixed(0)} kPa</dd></>}
          </dl>
        </>
      )}
      {!mem && !fnd && <div className="sub">{checks.length} checks on this item</div>}
      <h4>Checks ({checks.length})</h4>
      {checks.map((c) => <CheckCard key={c.id} c={c} />)}
    </div>
  )
}

const DESIGN_LABEL: Record<string, string> = {
  bars: 'Longitudinal bars', rho: 'Steel ratio', As_mm2: 'As (mm²)', N_max: 'N max (kN)', N_seis: 'N seismic (kN)',
  bottom: 'Bottom bars', top: 'Top bars', stirrups: 'Stirrups', stirrups_critical_zone: 'Critical zone',
  As_bot: 'As bottom (mm²)', As_top: 'As top (mm²)', M_pos: 'M+ (kNm)', M_neg: 'M− (kNm)', V: 'V (kN)',
}

function Frag({ k, v }: { k: string; v: string | number }) {
  if (!(k in DESIGN_LABEL)) return null
  return (
    <>
      <dt>{DESIGN_LABEL[k]}</dt>
      <dd>{typeof v === 'number' ? (Math.abs(v) < 1 ? v.toFixed(3) : v.toFixed(1)) : v}</dd>
    </>
  )
}

function Overview({ bundle, onSelect }: { bundle: Bundle; onSelect: (id: string) => void }) {
  const s = bundle.site
  const attention = bundle.checks.filter((c) => c.result !== 'pass').sort(byUtil)
  const groups = new Map<string, Check[]>()
  for (const c of attention) groups.set(c.rule, [...(groups.get(c.rule) ?? []), c])
  return (
    <div className="insp">
      <h3>Run overview</h3>
      <div className="sub">{bundle.intent.project.type}</div>
      <dl className="kv">
        <dt>Ground category</dt><dd>{s.ground_category} {s.ground?.vs_eq && s.ground.category === s.ground_category ? `(soil, Vs,eq ${s.ground.vs_eq})` : '(input)'}</dd>
        <dt>Topography</dt><dd>{s.topography} · ST {s.ST}</dd>
        <dt>Spectrum S · TC</dt><dd>{Number(s.spectrum.S).toFixed(2)} · {Number(s.spectrum.TC).toFixed(2)} s</dd>
        <dt>T1, fixed supports</dt><dd>X {bundle.modal.T1.X.toFixed(2)} s · Y {bundle.modal.T1.Y.toFixed(2)} s</dd>
        <dt>GFA · storeys</dt><dd>{bundle.architecture.metrics.gfa_m2.toFixed(0)} m² · {bundle.architecture.metrics.storeys}</dd>
        <dt>Base shear X · Y</dt><dd>{bundle.seismic.X.Fb.toFixed(0)} · {bundle.seismic.Y.Fb.toFixed(0)} kN</dd>
        <dt>Seismic weight</dt><dd>{bundle.seismic.X.W.toFixed(0)} kN</dd>
      </dl>
      <h4>Needs attention ({attention.length})</h4>
      {attention.length === 0 && <p className="muted small">Every check passes.</p>}
      {[...groups.entries()].map(([rule, cs]) => (
        <div key={rule} className="check-card group" onClick={() => onSelect(cs[0].element)}>
          <div className="t">
            <span>{cs[0].title.replace(/\(.*\)/, '').trim()}</span>
            <span className={`pill ${cs[0].result}`}>{cs.length} · {RESULT_LABEL[cs[0].result]}</span>
          </div>
          <div className="m">worst: {cs[0].element} · {cs[0].measured}</div>
          <div className="c">{cs[0].clause}</div>
        </div>
      ))}
    </div>
  )
}
