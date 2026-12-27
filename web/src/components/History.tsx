import { useEffect, useMemo, useState } from 'react'
import type { Backend } from '../api/client'
import { ApiError } from '../api/client'
import type { Bundle, Diff, RunRecord, Signature } from '../api/types'
import { fmtUtil, RESULT_LABEL, timeAgo } from '../util'

interface Props {
  backend: Backend
  runs: RunRecord[]
  current: { record: RunRecord; bundle: Bundle; signature: Signature | null; intact: boolean } | null
  onOpen: (id: string) => void
  onSigned: () => void
}

function counts(r: RunRecord) {
  const s = r.summary
  return { fail: s.geotech.fail + s.structure.fail, review: s.geotech.review + s.structure.review, total: s.geotech.total + s.structure.total }
}

// Arrays are shown run-length encoded: [3.6, 3.2, 3.2, 3.2] → "3.6, 3.2 ×3"
const fmt = (v: unknown): string => {
  if (v == null) return '—'
  if (typeof v === 'number') return String(+v.toFixed(3))
  if (Array.isArray(v)) {
    const out: string[] = []
    for (let i = 0; i < v.length;) {
      let j = i
      while (j + 1 < v.length && v[j + 1] === v[i]) j++
      out.push(j > i ? `${fmt(v[i])} ×${j - i + 1}` : fmt(v[i]))
      i = j + 1
    }
    return out.join(', ')
  }
  return String(v)
}

export default function History({ backend, runs, current, onOpen, onSigned }: Props) {
  const [a, setA] = useState<string | null>(null)
  const [b, setB] = useState<string | null>(null)
  const [diff, setDiff] = useState<Diff | null>(null)

  // Default comparison: the open run against its parent.
  useEffect(() => {
    if (current?.record.parent) {
      setA(current.record.parent)
      setB(current.record.id)
    }
  }, [current?.record.id, current?.record.parent])

  useEffect(() => {
    setDiff(null)
    if (a && b && a !== b) backend.diff(a, b).then(setDiff).catch(() => setDiff(null))
  }, [a, b, backend])

  return (
    <div className="history">
      <section className="runs-col">
        <h3>Runs <span className="muted small">newest first · each run is a commit</span></h3>
        {runs.length === 0 && <p className="muted">No runs yet.</p>}
        <ol className="runs">
          {runs.map((r) => {
            const c = counts(r)
            const open = current?.record.id === r.id
            return (
              <li key={r.id} className={open ? 'open' : ''}>
                <div className="run-top">
                  <button className="link-btn mono" onClick={() => onOpen(r.id)}>{r.id}</button>
                  <span className="muted small">{timeAgo(r.created)} · {r.author}</span>
                </div>
                <div className="run-msg">{r.message}</div>
                <div className="run-meta">
                  {c.fail > 0 ? <span className="pill fail">{c.fail} fail</span> : <span className="pill pass">0 fail</span>}
                  <span className="pill review">{c.review} review</span>
                  {r.signed && <span className="pill signed">signed</span>}
                  {isAgent(r.author) && <span className="pill agent" title="Run made by an AI agent through the MCP server. Agents cannot sign.">AI agent</span>}
                  <span className="cmp">
                    <label><input type="radio" name="a" checked={a === r.id} onChange={() => setA(r.id)} /> A</label>
                    <label><input type="radio" name="b" checked={b === r.id} onChange={() => setB(r.id)} /> B</label>
                  </span>
                </div>
                {r.parent && <div className="muted small mono">parent {r.parent}</div>}
              </li>
            )
          })}
        </ol>
      </section>
      <section className="diff-col">
        <h3>Compare {a && b ? <span className="mono small">{a} → {b}</span> : <span className="muted small">pick A and B</span>}</h3>
        {diff ? <DiffView d={diff} /> : <p className="muted small">Choose two runs with the A and B buttons to see what changed in the intent and in the results.</p>}
        {current && <SignPanel key={current.record.id} backend={backend} current={current} onSigned={onSigned} />}
      </section>
    </div>
  )
}

function DiffView({ d }: { d: Diff }) {
  const delta = (k: 'fail' | 'review' | 'pass') => d.counts.after[k] - d.counts.before[k]
  const sign = (n: number) => (n > 0 ? `+${n}` : String(n))
  return (
    <div className="diff">
      <h4>Intent changes ({d.intent.length})</h4>
      {d.intent.length === 0 ? <p className="muted small">Same intent.</p> : (
        <table className="mini-table diff-table">
          <tbody>
            {d.intent.slice(0, 30).map((r) => (
              <tr key={r.path}><td className="mono">{r.path}</td><td className="mono before">{fmt(r.before)}</td><td>→</td><td className="mono after">{fmt(r.after)}</td></tr>
            ))}
          </tbody>
        </table>
      )}
      <h4>Effect on the checks</h4>
      <div className="delta-row">
        <span className="pill fail">fail {d.counts.before.fail} → {d.counts.after.fail} ({sign(delta('fail'))})</span>
        <span className="pill review">review {d.counts.before.review} → {d.counts.after.review} ({sign(delta('review'))})</span>
        <span className="mono small">T1 X {d.periods.before.X.toFixed(2)} → {d.periods.after.X.toFixed(2)} s</span>
        <span className="mono small">members {d.members.before} → {d.members.after}</span>
      </div>
      {d.result_changes.length > 0 && (
        <>
          <h4>Result changes ({d.result_changes.length})</h4>
          <table className="mini-table diff-table">
            <tbody>
              {d.result_changes.slice(0, 20).map((r) => (
                <tr key={r.id}><td className="mono">{r.element}</td><td>{r.title}</td>
                  <td><span className={`pill ${r.before}`}>{RESULT_LABEL[r.before]}</span> → <span className={`pill ${r.after}`}>{RESULT_LABEL[r.after]}</span></td></tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      {d.footing_changes.length > 0 && (
        <>
          <h4>Footings resized ({d.footing_changes.length})</h4>
          <table className="mini-table diff-table">
            <tbody>
              {d.footing_changes.map((f) => (
                <tr key={f.id}><td className="mono">{f.id}</td><td className="mono">{f.before} → {f.after} m</td><td className="mono">{f.settlement_before} → {f.settlement_after} mm</td></tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      {d.utilisation_changes.length > 0 && (
        <>
          <h4>Largest utilisation changes</h4>
          <table className="mini-table diff-table">
            <tbody>
              {d.utilisation_changes.slice(0, 12).map((r) => (
                <tr key={r.id}><td className="mono">{r.element}</td><td>{r.title}</td><td className="mono">{fmtUtil(r.before)} → {fmtUtil(r.after)}</td></tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      {(d.checks_added.length > 0 || d.checks_removed.length > 0) && (
        <p className="muted small">{d.checks_added.length} checks added, {d.checks_removed.length} removed (the building changed shape).</p>
      )}
    </div>
  )
}

function SignPanel({ backend, current, onSigned }: { backend: Backend; current: NonNullable<Props['current']>; onSigned: () => void }) {
  const { bundle, record, signature } = current
  const reviews = useMemo(() => bundle.checks.filter((c) => c.result === 'review'), [bundle])
  const fails = bundle.checks.filter((c) => c.result === 'fail').length
  const groups = useMemo(() => {
    const g = new Map<string, typeof reviews>()
    for (const c of reviews) g.set(c.rule, [...(g.get(c.rule) ?? []), c])
    return [...g.entries()]
  }, [reviews])
  const [notes, setNotes] = useState<Record<string, string>>({})
  const [engineer, setEngineer] = useState('')
  const [registration, setRegistration] = useState('')
  const [statement, setStatement] = useState('I have reviewed this run and accept the design as verified.')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const acked = reviews.filter((c) => (notes[c.rule] ?? '').trim()).length

  if (signature) {
    return (
      <div className="sign done">
        <h3>Signed</h3>
        <dl className="kv">
          <dt>Engineer</dt><dd>{signature.engineer}</dd>
          <dt>Registration</dt><dd>{signature.registration}</dd>
          <dt>Signed</dt><dd>{new Date(signature.signed_at).toLocaleString()}</dd>
          <dt>Bundle hash</dt><dd className="hash">{signature.bundle_hash.slice(0, 16)}…</dd>
          <dt>Seal</dt><dd className="hash">{signature.seal.slice(0, 16)}…</dd>
        </dl>
        <p className="muted small">The seal is a SHA-256 of the sign-off record, which includes the hash of everything in this run. Changing any input or result breaks the match.</p>
      </div>
    )
  }

  const submit = async () => {
    setBusy(true)
    setError(null)
    const acknowledged: Record<string, string> = {}
    for (const c of reviews) acknowledged[c.id] = notes[c.rule] ?? ''
    try {
      await backend.sign(record.id, { engineer, registration, statement, acknowledged })
      onSigned()
    } catch (e) {
      setError(e instanceof ApiError ? e.errors.join(' ') : String(e))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="sign">
      <h3>Engineer sign-off <span className="mono small muted">run {record.id}</span></h3>
      {fails > 0 ? (
        <p className="blocked">{fails} checks fail. A run with failures cannot be signed: change the intent and run again.</p>
      ) : (
        <>
          <p className="muted small">
            {reviews.length} items need your judgement. Write one note per group; it is stored against every check in it.
          </p>
          {groups.map(([rule, cs]) => (
            <div key={rule} className="ack">
              <div className="ack-head"><span>{cs[0].title.replace(/\(.*\)/, '').trim()}</span><span className="pill review">{cs.length}</span></div>
              <div className="muted small mono">{cs[0].clause}</div>
              <textarea rows={2} placeholder="How you resolved it (e.g. second-order effects checked with 1/(1−θ))" value={notes[rule] ?? ''}
                onChange={(e) => setNotes({ ...notes, [rule]: e.target.value })} />
            </div>
          ))}
          <div className="row2">
            <div className="field"><label>Engineer</label><input value={engineer} onChange={(e) => setEngineer(e.target.value)} placeholder="Ing. Name Surname" /></div>
            <div className="field"><label>Registration no.</label><input value={registration} onChange={(e) => setRegistration(e.target.value)} placeholder="Ordine, number" /></div>
          </div>
          <div className="field"><label>Statement</label><textarea rows={2} value={statement} onChange={(e) => setStatement(e.target.value)} /></div>
          {error && <p className="blocked">{error}</p>}
          <button className="btn primary" disabled={busy} onClick={submit}>
            Sign run {record.id} ({acked}/{reviews.length} acknowledged)
          </button>
        </>
      )}
    </div>
  )
}

const isAgent = (author: string) => /\b(agent|mcp)\b/i.test(author)
