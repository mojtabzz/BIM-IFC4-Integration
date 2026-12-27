import { useCallback, useEffect, useMemo, useState } from 'react'
import { ApiError, makeBackend, PreviewBackend, variantIntent } from './api/client'
import type { Backend } from './api/client'
import { diffBundles } from './api/diff'
import { canonical } from './api/hash'
import type { Bundle, Intent, RunRecord, Signature } from './api/types'
import BriefForm from './components/BriefForm'
import ChecksTable from './components/ChecksTable'
import History from './components/History'
import Inspector from './components/Inspector'
import Report from './components/Report'
import Viewer3D from './components/Viewer3D'
import { governing } from './util'

type Tab = 'model' | 'checks' | 'report' | 'history'
type Current = { record: RunRecord; bundle: Bundle; signature: Signature | null; intact: boolean }

function describeChanges(before: Intent | undefined, after: Intent): string {
  if (!before) return 'Baseline'
  const fake = (i: Intent) => ({ intent: i, checks: [], model: { footings: [], members: [] }, summary: { geotech: { total: 0, pass: 0, review: 0, fail: 0 }, structure: { total: 0, pass: 0, review: 0, fail: 0 } }, modal: { on_springs: { X: 0, Y: 0 } } }) as unknown as Bundle
  const ch = diffBundles(fake(before), fake(after)).intent
  if (!ch.length) return 'Re-run'
  const nice = (p: string) => p.replace('building.', '').replace('site.seismic.', '').replace('soil_profile.', 'soil ')
  const f = (v: unknown) => (typeof v === 'number' ? String(+v.toFixed(3)) : v == null ? '—' : String(v))
  const st = ch.find((c) => c.path.startsWith('building.storey_heights'))
  if (st || ch.length > 3) {
    const n0 = before.building.storey_heights.length, n1 = after.building.storey_heights.length
    const parts = []
    if (n0 !== n1) parts.push(`${n0} → ${n1} storeys`)
    if (before.site.seismic.ag_g !== after.site.seismic.ag_g) parts.push(`ag ${before.site.seismic.ag_g} → ${after.site.seismic.ag_g}`)
    if (JSON.stringify(before.soil_profile) !== JSON.stringify(after.soil_profile)) parts.push('soil profile changed')
    if (before.building.columns[0]?.b !== after.building.columns[0]?.b) parts.push(`columns ${before.building.columns[0]?.b} → ${after.building.columns[0]?.b} m`)
    return parts.join(', ') || `${ch.length} inputs changed`
  }
  return ch.map((c) => `${nice(c.path)} ${f(c.before)} → ${f(c.after)}`).join(', ')
}

export default function App() {
  const [backend, setBackend] = useState<Backend | null>(null)
  const [intent, setIntent] = useState<Intent | null>(null)
  const [current, setCurrent] = useState<Current | null>(null)
  const [runs, setRuns] = useState<RunRecord[]>([])
  const [selected, setSelected] = useState<string | null>(null)
  const [tab, setTab] = useState<Tab>('model')
  const [running, setRunning] = useState(false)
  const [errors, setErrors] = useState<string[]>([])
  const [message, setMessage] = useState('')
  const [author, setAuthor] = useState('You')
  const [fatal, setFatal] = useState<string | null>(null)

  useEffect(() => {
    const hot = (window as unknown as { claude?: { hot?: { snapshot: (f: () => unknown) => void } } }).claude?.hot
    hot?.snapshot(() => ({ intent, tab }))
  }, [intent, tab])

  const refreshRuns = useCallback(async (b: Backend) => setRuns(await b.runs()), [])

  const open = useCallback(async (id: string, b = backend) => {
    if (!b) return
    const r = await b.get(id)
    setCurrent(r)
    setIntent(r.bundle.intent)
    setSelected(null)
  }, [backend])

  const run = useCallback(async (b: Backend, i: Intent, parent: string | null, msg: string) => {
    setRunning(true)
    setErrors([])
    try {
      const out = await b.run(i, parent, msg, author)
      setCurrent({ ...out, signature: null, intact: true })
      setSelected(null)
      setMessage('')
      await refreshRuns(b)
    } catch (e) {
      setErrors(e instanceof ApiError ? e.errors : [String(e)])
    } finally {
      setRunning(false)
    }
  }, [author, refreshRuns])

  // Start-up: pick the backend, load the sample brief, open the latest run (or make a baseline).
  useEffect(() => {
    makeBackend()
      .then(async (b) => {
        setBackend(b)
        const ex = await b.examples()
        const base = await b.example(ex[0].id)
        const list = await b.runs()
        setRuns(list)
        if (list.length) {
          const r = await b.get(list[0].id)
          setCurrent(r)
          setIntent(r.bundle.intent)
        } else {
          setIntent(base)
          if (b.mode === 'preview') await run(b, base, null, 'Baseline: sample brief')
        }
      })
      .catch((e) => setFatal(String(e)))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const dirty = useMemo(() => !!intent && !!current && canonical(intent) !== canonical(current.bundle.intent), [intent, current])
  const suggested = useMemo(() => (intent ? describeChanges(current?.bundle.intent, intent) : ''), [intent, current])

  const previewForm = useMemo(() => {
    if (!(backend instanceof PreviewBackend) || !backend.axes) return undefined
    const m = { base: intent ?? ({} as Intent), soils: backend.soils }
    return {
      axes: backend.axes,
      soils: backend.soils,
      rebuild: (s: number, ag: number, soil: string, col: number) => variantIntent({ base: m.base, soils: m.soils }, s, ag, soil, col),
    }
  }, [backend, intent])

  if (fatal) return <div className="empty"><div><h3>Could not start</h3><p>{fatal}</p></div></div>
  if (!backend || !intent) return <div className="empty"><div><div className="spinner" /><p>Loading the engine…</p></div></div>

  const b = current?.bundle
  const gov = b ? governing(b.checks) : null
  const sum = b?.summary
  const tot = sum && {
    total: sum.geotech.total + sum.structure.total,
    fail: sum.geotech.fail + sum.structure.fail,
    review: sum.geotech.review + sum.structure.review,
    pass: sum.geotech.pass + sum.structure.pass,
  }

  const download = () => {
    if (!b || !current) return
    const blob = new Blob([b.report_md], { type: 'text/markdown' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = `${b.intent.project.name.replace(/\W+/g, '-')}-${current.record.id}.md`
    a.click()
    URL.revokeObjectURL(a.href)
  }

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand"><span className="brand-mark">BaC</span>Building-as-Code</div>
        <span className="project">{intent.project.name}</span>
        <span className="spacer" />
        {current && <span className="mono small" style={{ color: '#b9bcc2' }}>run {current.record.id}{current.signature ? ' · signed' : ''}</span>}
        <span className={`mode ${backend.mode}`}>{backend.mode === 'preview' ? 'PREVIEW · precomputed results' : 'LIVE ENGINE'}</span>
      </header>
      <div className="workspace">
        <aside className="pane left">
          <BriefForm intent={intent} onChange={setIntent} preview={previewForm} />
        </aside>
        <main className="center">
          <div className="runbar">
            <input value={message} onChange={(e) => setMessage(e.target.value)} placeholder={`Change note: ${suggested}`} />
            <input value={author} onChange={(e) => setAuthor(e.target.value)} style={{ flex: '0 0 110px' }} title="Author" />
            <button className="btn primary" disabled={running} onClick={() => run(backend, intent, current?.record.id ?? null, message || suggested)}>
              {running ? 'Running…' : dirty ? 'Run changes' : current ? 'Run again' : 'Run engine'}
            </button>
          </div>
          {errors.length > 0 && (
            <div className="errors"><strong>The engine did not run:</strong><ul>{errors.map((e) => <li key={e}>{e}</li>)}</ul></div>
          )}
          <div>
            {tot && sum && (
              <div className="tiles">
                <div className="tile"><div className="k">Checks</div><div className="v">{tot.total}</div><div className="s">{sum.geotech.total} geotechnical · {sum.structure.total} structural</div></div>
                <div className="tile"><div className="k">Fail</div><div className={`v ${tot.fail ? 'fail' : 'pass'}`}>{tot.fail}</div><div className="s">{tot.fail ? 'must be fixed before sign-off' : 'nothing failing'}</div></div>
                <div className="tile"><div className="k">Review</div><div className="v review">{tot.review}</div><div className="s">engineer judgement needed</div></div>
                <div className="tile"><div className="k">Highest utilisation</div><div className={`v ${(gov?.utilisation ?? 0) > 1 ? 'fail' : ''}`}>{gov?.utilisation?.toFixed(2) ?? '—'}</div><div className="s mono">{gov ? `${gov.rule} @ ${gov.element}` : ''}</div></div>
              </div>
            )}
            <nav className="tabs">
              {(['model', 'checks', 'report', 'history'] as Tab[]).map((t) => (
                <button key={t} className={tab === t ? 'on' : ''} onClick={() => setTab(t)}>
                  {{ model: '3D model', checks: 'Checks', report: 'Report', history: 'History & sign-off' }[t]}
                  {t === 'checks' && tot && <span className="count">{tot.total}</span>}
                  {t === 'history' && <span className="count">{runs.length}</span>}
                </button>
              ))}
            </nav>
          </div>
          <div className="tab-body">
            {!b ? (
              <div className="empty"><div>
                {running ? <><div className="spinner" /><h3>Running the engine</h3><p>Site, structure, foundations, soil–structure interaction, code checks.</p></> :
                  <><h3>No run yet</h3><p>Set up the brief on the left, then press Run engine.</p></>}
              </div></div>
            ) : (
              <>
                {tab === 'model' && <Viewer3D bundle={b} selected={selected} onSelect={setSelected} />}
                {tab === 'checks' && <ChecksTable checks={b.checks} selected={selected} onSelect={(el) => setSelected(el)} />}
                {tab === 'report' && <Report md={b.report_md} onDownload={backend.mode === 'live' ? download : undefined} />}
                {tab === 'history' && current && (
                  <History backend={backend} runs={runs} current={current} onOpen={(id) => open(id)}
                    onSigned={async () => { await open(current.record.id); await refreshRuns(backend) }} />
                )}
              </>
            )}
            {running && b && <div className="running-veil"><div className="spinner" /></div>}
          </div>
        </main>
        <aside className="pane right">
          {b ? <Inspector bundle={b} selected={selected} onSelect={setSelected} /> : <div className="insp muted">Results appear here after a run.</div>}
        </aside>
      </div>
    </div>
  )
}
