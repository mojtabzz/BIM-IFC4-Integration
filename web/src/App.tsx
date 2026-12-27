import { useCallback, useEffect, useMemo, useState } from 'react'
import { ApiError, makeBackend, PREVIEW_LIMIT, PreviewBackend, variantIntent } from './api/client'
import type { Backend } from './api/client'
import { diffBundles } from './api/diff'
import { canonical } from './api/hash'
import type { Bundle, Intent, Result, RunRecord, Signature } from './api/types'
import { archChecks, archMetrics } from './archChecks'
import ArchStage from './components/ArchStage'
import ChecksTable from './components/ChecksTable'
import ExportMenu from './components/ExportMenu'
import Foundations from './components/Foundations'
import History from './components/History'
import Inspector from './components/Inspector'
import Pipeline, { type StageId, type StageStatus } from './components/Pipeline'
import Report from './components/Report'
import SiteStage from './components/SiteStage'
import StructureForm from './components/StructureForm'
import { Icon, Sep, ToolButton } from './components/Toolbar'
import Viewer3D from './components/Viewer3D'
import { governing } from './util'

type StructTab = 'model' | 'checks' | 'foundations' | 'report'
type Current = { record: RunRecord; bundle: Bundle; signature: Signature | null; intact: boolean }
const RANK: Record<Result, number> = { pass: 0, review: 1, fail: 2 }
const worst = (rs: Result[]): Result | 'none' => (rs.length ? rs.reduce((a, b) => (RANK[b] > RANK[a] ? b : a)) : 'none')

function describeChanges(before: Intent | undefined, after: Intent): string {
  if (!before) return 'Baseline'
  const fake = (i: Intent) => ({ intent: i, checks: [], model: { footings: [], members: [] }, counts: { total: 0, pass: 0, review: 0, fail: 0 }, modal: { T1: { X: 0, Y: 0 } } }) as unknown as Bundle
  const ch = diffBundles(fake(before), fake(after)).intent.filter((c) => c.path !== 'project.type')
  if (!ch.length) return 'Re-run'
  const parts: string[] = []
  const n0 = before.architecture.storeys.length, n1 = after.architecture.storeys.length
  if (n0 !== n1) parts.push(`${n0} → ${n1} storeys`)
  if (before.site.seismic.ag_g !== after.site.seismic.ag_g) parts.push(`ag ${before.site.seismic.ag_g} → ${after.site.seismic.ag_g}`)
  if (before.site.ground_category !== after.site.ground_category) parts.push(`ground ${before.site.ground_category} → ${after.site.ground_category}`)
  if (canonical(before.site.soil) !== canonical(after.site.soil)) parts.push(before.site.soil && after.site.soil ? 'soil profile changed' : after.site.soil ? 'soil profile added' : 'soil profile removed')
  if (canonical(before.site.boundary) !== canonical(after.site.boundary)) parts.push(`new plot (${after.site.source.kind})`)
  if (canonical(before.architecture.footprint) !== canonical(after.architecture.footprint)) parts.push('footprint reshaped')
  if (canonical(before.architecture.grid) !== canonical(after.architecture.grid)) parts.push('grid moved')
  if (canonical(before.architecture.cores) !== canonical(after.architecture.cores)) parts.push('cores changed')
  if (before.structure.columns[0]?.b !== after.structure.columns[0]?.b) parts.push(`columns ${before.structure.columns[0]?.b} → ${after.structure.columns[0]?.b} m`)
  if (parts.length) return parts.join(', ')
  const f = (v: unknown) => (typeof v === 'number' ? String(+v.toFixed(3)) : v == null ? '—' : String(v))
  return ch.slice(0, 3).map((c) => `${c.path.split('.').slice(-1)[0]} ${f(c.before)} → ${f(c.after)}`).join(', ')
}

const PLANNED: Record<'mep' | 'render', { title: string; items: string[] }> = {
  mep: {
    title: 'MEP compiler: not built yet',
    items: [
      'Heating and cooling loads per room (EN 12831, ISO 52016)',
      'Ventilation rates, water supply and drainage sizing (EN 806, EN 12056)',
      'Risers and shafts reserved before the structure is drawn: spatial contracts',
      'Duct and pipe routing inside reserved ceiling zones, so clashes are avoided rather than found',
    ],
  },
  render: {
    title: 'Render stage: not built yet',
    items: [
      'IFC export with materials, for any renderer',
      'One-click hand-off to Enscape, Veras or V-Ray',
      'Material maps per element from the model\'s materials',
    ],
  },
}

export default function App() {
  const [backend, setBackend] = useState<Backend | null>(null)
  const [intent, setIntent] = useState<Intent | null>(null)
  const [current, setCurrent] = useState<Current | null>(null)
  const [runs, setRuns] = useState<RunRecord[]>([])
  const [selected, setSelected] = useState<string | null>(null)
  const [stage, setStage] = useState<StageId>('gis')
  const [view, setView] = useState<'stage' | 'runs'>('stage')
  const [tab, setTab] = useState<StructTab>('model')
  const [running, setRunning] = useState(false)
  const [errors, setErrors] = useState<string[]>([])
  const [message, setMessage] = useState('')
  const [author, setAuthor] = useState('You')
  const [fatal, setFatal] = useState<string | null>(null)

  useEffect(() => {
    const hot = (window as unknown as { claude?: { hot?: { snapshot: (f: () => unknown) => void } } }).claude?.hot
    hot?.snapshot(() => ({ intent, stage, tab }))
  }, [intent, stage, tab])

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

  /** First visit to the preview: a baseline run, and one change proposed by an AI agent over MCP. */
  const seedPreview = async (b: Backend, base: Intent) => {
    setRunning(true)
    try {
      const first = await b.run(base, null, 'Baseline: sample brief', 'You')
      const proposal: Intent = JSON.parse(JSON.stringify(base))
      proposal.site.seismic.ag_g = 0.25
      await b.run(proposal, first.record.id, `Proposed via MCP: check the design for a higher seismic zone (ag ${base.site.seismic.ag_g} → 0.25 g)`, 'Claude (MCP agent)')
      setCurrent({ ...first, signature: null, intact: true })
      await refreshRuns(b)
    } finally {
      setRunning(false)
    }
  }

  const [notice, setNotice] = useState('')
  useEffect(() => {
    if (!notice) return
    const t = setTimeout(() => setNotice(''), 6000)
    return () => clearTimeout(t)
  }, [notice])
  const [exportOpen, setExportOpen] = useState(false)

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
          if (b.mode === 'preview') await seedPreview(b, base)
        }
      })
      .catch((e) => setFatal(String(e)))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const dirty = useMemo(() => !!intent && !!current && canonical(intent) !== canonical(current.bundle.intent), [intent, current])
  const suggested = useMemo(() => (intent ? describeChanges(current?.bundle.intent, intent) : ''), [intent, current])

  // Preview: the presets rebuild the sample intent exactly as preview/make_variants.py did, so it matches a variant.
  const pv = useMemo(() => {
    if (!(backend instanceof PreviewBackend) || !backend.axes || !intent) return undefined
    const base = backend.baseIntent
    const soils = backend.soils
    const soilId = Object.keys(soils).find((k) => canonical(soils[k]) === canonical(intent.site.soil)) ?? null
    const c = { n: intent.architecture.storeys.length, ag: intent.site.seismic.ag_g, g: soilId ?? backend.axes.soil[0].id, col: intent.structure.columns[0]?.b ?? 0.5 }
    const go = (n = c.n, ag = c.ag, g = c.g, col = c.col) => setIntent(variantIntent(base, n, ag, g, col, intent.project.name, soils))
    return {
      axes: backend.axes,
      matches: !!backend.matchVariant(intent),
      site: { axes: backend.axes, pick: (ag: number, g: string) => go(c.n, ag, g), soil: soilId },
      arch: { axes: backend.axes, pick: (n: number) => go(n) },
      structure: { axes: backend.axes, pick: (col: number) => go(c.n, c.ag, c.g, col) },
      reset: () => go(),
    }
  }, [backend, intent])
  const metrics = useMemo(() => (intent ? archMetrics(intent) : null), [intent])
  const aChecks = useMemo(() => (intent && metrics ? archChecks(intent, metrics) : []), [intent, metrics])

  if (fatal) return <div className="empty"><div><h3>Could not start</h3><p>{fatal}</p></div></div>
  if (!backend || !intent) return <div className="empty"><div><div className="spinner" /><p>Loading the engine…</p></div></div>

  const b = current?.bundle
  const tot = b?.counts
  const gov = b ? governing(b.checks) : null
  const siteChecks = [...aChecks.filter((c) => ['ARCH-SETBACK', 'ARCH-COVERAGE', 'ARCH-FAR', 'ARCH-HEIGHT'].includes(c.rule)),
    ...(b ? b.checks.filter((c) => c.stage === 'G1') : [])]
  const M = metrics!

  const stages: StageStatus[] = [
    { id: 'gis', name: 'GIS', built: true, line: `${M.plot_m2 ? `${M.plot_m2.toFixed(0)} m² plot` : 'no plot'} · ground ${b?.site.ground_category ?? (intent.site.ground_category === 'auto' ? '…' : intent.site.ground_category)}`, result: worst(siteChecks.map((c) => c.result)) },
    { id: 'architecture', name: 'Architecture', built: true, line: `${M.storeys} storeys · ${M.gfa_m2.toFixed(0)} m² GFA`, result: worst(aChecks.map((c) => c.result)) },
    { id: 'structural', name: 'Structural', built: true, line: tot ? `${tot.total} checks · ${tot.fail} fail` : 'not run yet', result: b ? worst(b.checks.map((c) => c.result)) : 'none' },
    { id: 'mep', name: 'MEP', built: false, line: 'not built yet', result: 'none' },
    { id: 'render', name: 'Render', built: false, line: 'not built yet', result: 'none' },
  ]

  const download = () => {
    if (!b || !current) return
    const blob = new Blob([b.report_md], { type: 'text/markdown' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = `${b.intent.project.name.replace(/\W+/g, '-')}-${current.record.id}.md`
    a.click()
    URL.revokeObjectURL(a.href)
  }
  const setProject = (fn: (p: Intent['project']) => void) => {
    const d: Intent = JSON.parse(JSON.stringify(intent))
    fn(d.project)
    setIntent(d)
  }
  const go = (s: StageId) => { setStage(s); setView('stage') }
  const runNow = () => run(backend, intent, current?.record.id ?? null, message || suggested)
  const previewNote = pv && dirty && !pv.matches && (
    <div className="note">
      {PREVIEW_LIMIT} <button className="link-btn" onClick={pv.reset}>Back to the nearest preset</button>
    </div>
  )

  return (
    <div className="app">
      <header className="toolbar">
        <span className="brand" title="Building-as-Code">BaC</span>
        <input className="project-name" value={intent.project.name} onChange={(e) => setProject((p) => { p.name = e.target.value })} aria-label="Project name" />
        <select value={intent.project.code} disabled={!!pv} onChange={(e) => setProject((p) => { p.code = e.target.value })} aria-label="Code">
          <option value="NTC2018">NTC 2018</option>
          <option value="EC">Eurocodes</option>
        </select>
        <Sep />
        <ToolButton primary icon={Icon.play} label={running ? 'Running…' : dirty ? 'Run changes' : 'Run'} disabled={running} onClick={runNow} />
        <input className="note-input" value={message} onChange={(e) => setMessage(e.target.value)} placeholder={suggested} aria-label="Change note" title="Change note for this run" />
        <Sep />
        <ToolButton icon={Icon.pipeline} label="Pipeline" active={view === 'stage'} onClick={() => setView('stage')} />
        <ToolButton icon={Icon.history} label={`Runs and sign-off (${runs.length})`} active={view === 'runs'} onClick={() => setView('runs')} />
        <ToolButton icon={Icon.report} label="Calculation report" onClick={() => { go('structural'); setTab('report') }} disabled={!b} />
        <ToolButton icon={Icon.ifc} label="Export: IFC, BCF, Revit, DWG/DXF, PDF, 3D, schedules" active={exportOpen} onClick={() => setExportOpen((o) => !o)} disabled={!current} />
        {backend instanceof PreviewBackend && (
          <ToolButton icon={Icon.reset} label="Clear preview history" onClick={() => { backend.reset(); location.reload() }} />
        )}
        <span className="spacer" />
        {current && <span className="run-id">run {current.record.id}{current.signature ? ' · signed' : ''}</span>}
        <span className={`mode ${backend.mode}`}>{backend.mode === 'preview' ? 'Preview' : 'Live engine'}</span>
      </header>

      {exportOpen && current && <ExportMenu backend={backend} runId={current.record.id} onClose={() => setExportOpen(false)} />}
      <main className="canvas">
        <div className="page">
          <div className="pipeline-wrap">
            <Pipeline stages={stages} active={view === 'stage' ? stage : ('' as StageId)} onOpen={go} />
          </div>

          {notice && <div className="notice" role="status">{notice}<button className="link-btn" onClick={() => setNotice('')} aria-label="Dismiss">×</button></div>}
          {errors.length > 0 && <div className="errors"><b>The engine did not run.</b><ul>{errors.map((e) => <li key={e}>{e}</li>)}</ul></div>}

          {view === 'runs' && current && (
            <section className="panel wide-panel">
              <History backend={backend} runs={runs} current={current} onOpen={(id) => open(id)}
                onSigned={async () => { await open(current.record.id); await refreshRuns(backend) }} />
            </section>
          )}

          {view === 'stage' && stage !== 'mep' && stage !== 'render' && previewNote}

          {view === 'stage' && stage === 'gis' && (
            <SiteStage backend={backend} intent={intent} onChange={setIntent} bundle={b} preview={pv?.site} />
          )}

          {view === 'stage' && stage === 'architecture' && (
            <ArchStage intent={intent} onChange={setIntent} preview={pv?.arch} />
          )}

          {view === 'stage' && stage === 'structural' && (
            <div className="stage">
              <aside className="panel inputs">
                {pv && <p className="note">Preview: the presets switch between results computed in advance. Every input is editable in the live app.</p>}
                <StructureForm intent={intent} onChange={setIntent} preview={pv?.structure} />
                {dirty && <button className="btn primary wide" disabled={running} onClick={runNow}>Run changes</button>}
              </aside>
              <section className="panel out struct">
                {tot && (
                  <div className="figures">
                    <div><span>Checks</span><b>{tot.total}</b><small>{b!.summary.architecture.total} architecture · {b!.summary.geotech?.total ?? 0} geotechnical · {b!.summary.structure.total} structural</small></div>
                    <div><span>Fail</span><b className={tot.fail ? 'fail' : 'pass'}>{tot.fail}</b><small>{tot.fail ? 'must be fixed before sign-off' : 'nothing failing'}</small></div>
                    <div><span>Review</span><b className="review">{tot.review}</b><small>engineer judgement needed</small></div>
                    <div><span>Highest utilisation</span><b className={(gov?.utilisation ?? 0) > 1 ? 'fail' : ''}>{gov?.utilisation?.toFixed(2) ?? '—'}</b><small>{gov ? `${gov.title.split('(')[0].trim()} · ${gov.element}` : ''}</small></div>
                  </div>
                )}
                <nav className="tabs">
                  {(['model', 'checks', 'foundations', 'report'] as StructTab[]).map((t) => (
                    <button key={t} className={tab === t ? 'on' : ''} onClick={() => setTab(t)}>
                      {{ model: '3D model', checks: 'Checks', foundations: 'Foundations', report: 'Report' }[t]}
                      {t === 'checks' && tot && <span className="count">{tot.total}</span>}
                      {t === 'foundations' && b && <span className="count">{b.model.footings.length}</span>}
                    </button>
                  ))}
                </nav>
                <div className="struct-body">
                  <div className="struct-main">
                    {!b ? (
                      <div className="empty"><div>{running ? <><div className="spinner" /><p>Running the engine…</p></> : <p>Press Run to analyse the building.</p>}</div></div>
                    ) : (
                      <>
                        {tab === 'model' && <Viewer3D bundle={b} selected={selected} onSelect={setSelected} />}
                        {tab === 'checks' && <ChecksTable checks={b.checks} selected={selected} onSelect={setSelected} />}
                        {tab === 'foundations' && <Foundations bundle={b} intent={intent} onChange={pv ? undefined : setIntent} />}
                        {tab === 'report' && <Report md={b.report_md} onDownload={backend.mode === 'live' ? download : undefined} />}
                      </>
                    )}
                    {running && b && <div className="running-veil"><div className="spinner" /></div>}
                  </div>
                  <aside className="struct-side">
                    {b ? <Inspector bundle={b} selected={selected} onSelect={setSelected} /> : null}
                  </aside>
                </div>
              </section>
            </div>
          )}

          {view === 'stage' && (stage === 'mep' || stage === 'render') && (
            <section className="panel planned">
              <h2>{PLANNED[stage].title}</h2>
              <ul>{PLANNED[stage].items.map((i) => <li key={i}>{i}</li>)}</ul>
              <p className="muted small">It will read the same intent and the structural run, and its checks will join the same history and sign-off.</p>
            </section>
          )}

          <footer className="page-foot">
            <label>Author <input value={author} onChange={(e) => setAuthor(e.target.value)} /></label>
            <span className="muted small">Results are for review by the engineers of record.</span>
          </footer>
        </div>
      </main>
    </div>
  )
}
