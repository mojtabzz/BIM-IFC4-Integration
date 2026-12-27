// GIS stage: find or draw the plot, set setbacks and planning limits, and the seismic data of the site.
// CARTO supplies building footprints (Overture Maps) and parcels through the live API, which keeps the token.
import { useEffect, useMemo, useState } from 'react'
import { ApiError, type Backend, type PreviewAxes } from '../api/client'
import type { Bundle, CartoFeature, Check, GeocodeHit, Intent } from '../api/types'
import { archChecks, archMetrics } from '../archChecks'
import { autoGrid, buildable, centroid, frameToEnu, lonlatToEnu, outlineToFootprint, placeOnSite, selfIntersects, type Pt } from '../geo'
import { parseSiteFile } from '../upload'
import { clone, Num, Seg } from './fields'
import SitePlan, { type Candidate } from './SitePlan'
import Spectrum from './Spectrum'

type Source = 'carto' | 'parcels' | 'draw' | 'upload'
const GROUND = ['A', 'B', 'C', 'D', 'E']
const TOPO = ['T1', 'T2', 'T3', 'T4']
const SOURCE_LABEL: Record<Intent['site']['source']['kind'], string> = {
  drawn: 'drawn by hand', 'carto-building': 'a CARTO building footprint (Overture Maps)',
  'carto-parcel': 'a CARTO parcel', upload: 'an uploaded file',
}

interface Props {
  backend: Backend
  intent: Intent
  onChange: (i: Intent) => void
  bundle?: Bundle
  preview?: { axes: PreviewAxes; pick: (ag: number, ground: string) => void }
}

function CheckList({ checks }: { checks: Check[] }) {
  if (!checks.length) return <p className="muted small">No planning limits set.</p>
  return (
    <div className="check-list">
      {checks.map((c) => (
        <div key={c.id} className="check-card">
          <div className="t"><span>{c.title}</span><span className={`pill ${c.result}`}>{c.result}</span></div>
          <div className="m">{c.measured} · required {c.required}</div>
        </div>
      ))}
    </div>
  )
}

export default function SiteStage({ backend, intent: P, onChange, bundle, preview }: Props) {
  const [source, setSource] = useState<Source>('carto')
  const [live, setLive] = useState(false)
  const [parcelsOn, setParcelsOn] = useState(false)
  const [address, setAddress] = useState(P.site.address ?? '')
  const [country, setCountry] = useState('IT')
  const [hits, setHits] = useState<GeocodeHit[]>([])
  const [hit, setHit] = useState<GeocodeHit | null>(null)
  const [radius, setRadius] = useState(80)
  const [found, setFound] = useState<CartoFeature[]>([])
  const [picked, setPicked] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [info, setInfo] = useState('')
  const [drawing, setDrawing] = useState<Pt[] | null>(null)
  const [edge, setEdge] = useState<number | null>(null)
  const [upload, setUpload] = useState<{ ring: Pt[]; kind: 'lonlat' | 'local'; note: string } | null>(null)

  useEffect(() => {
    backend.siteConfig().then((c) => { setLive(c.carto.configured); setParcelsOn(c.carto.parcels) }).catch(() => setLive(false))
  }, [backend])

  const set = (fn: (d: Intent) => void) => { const d = clone(P); fn(d); onChange(d) }
  const S = P.site
  const origin = S.origin
  const bl = useMemo(() => (S.boundary ? buildable(S.boundary, S.setbacks) : []), [S.boundary, S.setbacks])
  const fpEnu = useMemo(() => frameToEnu(P.architecture.footprint, P.architecture.frame), [P.architecture])
  const M = useMemo(() => archMetrics(P), [P])
  const planning = useMemo(() => archChecks(P, M).filter((c) => ['ARCH-SETBACK', 'ARCH-COVERAGE', 'ARCH-FAR', 'ARCH-HEIGHT'].includes(c.rule)), [P, M])

  // CARTO features are [lon, lat]; the plan works in site metres around the current origin
  const candidates: Candidate[] = found.map((f) => ({
    id: f.id, kind: f.source === 'parcels' ? 'parcel' : 'building', ring: lonlatToEnu(f.polygon, origin.lon, origin.lat),
    label: f.source === 'parcels' ? `Parcel ${f.id}` : `${f.class ?? 'building'}${f.floors ? `, ${f.floors} floors` : ''}${f.height ? `, ${f.height} m` : ''} · ${f.distance_m} m away`,
  }))
  const pickedF = found.find((f) => f.id === picked)

  const fail = (e: unknown) => setErr(e instanceof ApiError ? e.errors.join(' ') : String(e))
  const search = async () => {
    setErr(''); setInfo(''); setBusy(true)
    try {
      const h = await backend.geocode(address, country)
      setHits(h)
      if (!h.length) setErr('CARTO found no location for this address.')
      else await around(h[0])
    } catch (e) { fail(e) } finally { setBusy(false) }
  }
  const around = async (h: GeocodeHit, kind: Source = source) => {
    setHit(h); setBusy(true); setErr(''); setPicked(null)
    try {
      const f = kind === 'parcels' ? await backend.parcels(h.lon, h.lat, Math.min(radius, 60)) : await backend.buildings(h.lon, h.lat, radius)
      setFound(f)
      setInfo(f.length ? `${f.length} ${kind === 'parcels' ? 'parcels' : 'buildings'} within ${radius} m. Pick one on the map or in the list.` : `Nothing within ${radius} m; widen the radius.`)
      // re-centre the site on the search point so the plan shows the neighbourhood
      if (!S.boundary?.length) set((d) => { d.site.origin = { lon: h.lon, lat: h.lat }; d.site.address = h.address })
    } catch (e) { fail(e) } finally { setBusy(false) }
  }

  /** Set a new plot (site metres around a new origin) and keep the building, centred in the buildable area. */
  const applyPlot = (ringLonLat: Pt[] | null, ringEnu: Pt[] | null, kind: Intent['site']['source']['kind'], ref = '', context: Pt[][] = []) => {
    set((d) => {
      let enu: Pt[]
      if (ringLonLat) {
        const [lon, lat] = centroid(ringLonLat)
        d.site.origin = { lon: +lon.toFixed(7), lat: +lat.toFixed(7) }
        enu = lonlatToEnu(ringLonLat, lon, lat)
        context = found.filter((f) => f.id !== ref && f.source === 'overture').map((f) => lonlatToEnu(f.polygon, lon, lat))
      } else {
        enu = ringEnu!
      }
      if (selfIntersects(enu)) throw new Error('the outline crosses itself')
      d.site.boundary = enu.map(([x, y]) => [+x.toFixed(3), +y.toFixed(3)] as Pt)
      d.site.source = { kind, ref, fetched: new Date().toISOString().slice(0, 10) }
      d.site.context = context.map((r, i) => ({ id: `ctx-${i}`, footprint: r }))
      if (hit && kind.startsWith('carto')) d.site.address = hit.address
      d.site.setbacks = { default: d.site.setbacks?.default ?? 3, edges: {} }
      d.architecture.frame = placeOnSite(d.architecture.footprint, d.site.boundary, d.site.setbacks)
    })
    setEdge(null)
    setInfo('Plot set. The building keeps its footprint, grid and cores, and is centred in the buildable area.')
  }

  /** Use an existing outline as the project footprint, with a grid fitted to it. */
  const applyFootprint = (ringLonLat: Pt[], kind: Intent['site']['source']['kind'], ref: string, floors?: number | null) => {
    set((d) => {
      const [lon, lat] = centroid(ringLonLat)
      d.site.origin = { lon: +lon.toFixed(7), lat: +lat.toFixed(7) }
      const enu = lonlatToEnu(ringLonLat, lon, lat)
      d.site.boundary = enu
      d.site.setbacks = { default: 0, edges: {} }
      d.site.source = { kind, ref, fetched: new Date().toISOString().slice(0, 10) }
      d.site.context = found.filter((f) => f.id !== ref && f.source === 'overture').map((f, i) => ({ id: `ctx-${i}`, footprint: lonlatToEnu(f.polygon, lon, lat), height: f.height }))
      if (hit) d.site.address = hit.address
      const { frame, footprint } = outlineToFootprint(enu)
      d.architecture.frame = frame
      d.architecture.footprint = footprint
      d.architecture.grid = autoGrid(footprint)
      d.architecture.cores = []
      if (floors && floors >= 1 && floors <= 12 && floors !== d.architecture.storeys.length) {
        d.architecture.storeys = Array.from({ length: floors }, (_, k) => ({ name: k ? `Level ${k}` : 'Ground', height: k ? 3.2 : 3.6, use: 'residential' as const }))
        const lower = Math.ceil(floors / 2)
        const c = d.structure.columns[0] ?? { b: 0.5, h: 0.5 }
        d.structure.columns = [{ storeys: [1, lower], b: c.b, h: c.h }]
        if (floors > lower) d.structure.columns.push({ storeys: [lower + 1, floors], b: +(c.b - 0.1).toFixed(2), h: +(c.h - 0.1).toFixed(2) })
      }
      if (d.structure.footings) d.structure.footings.overrides = {}
    })
    setInfo('Footprint set from the outline, with a grid fitted to it. Refine it in the Architecture stage.')
  }

  const safely = (f: () => void) => { try { setErr(''); f() } catch (e) { setErr(`Could not use this outline: ${(e as Error).message}`) } }
  const sbFor = (i: number) => S.setbacks?.edges?.[String(i)] ?? S.setbacks?.default ?? 0

  return (
    <div className="stage">
      <aside className="panel inputs">
        <div className="form">
          <h3>Plot</h3>
          <div className="seg wide">
            {(['carto', 'parcels', 'draw', 'upload'] as Source[]).map((s) => (
              <button key={s} className={source === s ? 'on' : ''} onClick={() => { setSource(s); setFound([]); setPicked(null); setErr(''); setInfo(''); setDrawing(null) }}>
                {{ carto: 'CARTO buildings', parcels: 'Parcels', draw: 'Draw', upload: 'Upload' }[s]}
              </button>
            ))}
          </div>

          {(source === 'carto' || source === 'parcels') && (
            <>
              {!live && <p className="note">{backend.mode === 'preview'
                ? 'CARTO lookups run on the live API, which holds your CARTO token. In the preview, draw the plot or upload a file.'
                : 'CARTO is not configured on this server: set CARTO_API_BASE_URL and CARTO_API_TOKEN (see the README).'}</p>}
              {source === 'parcels' && live && !parcelsOn && <p className="note">No parcel table configured: set CARTO_PARCELS_TABLE on the API server to search your parcels.</p>}
              <div className="field">
                <label>Address</label>
                <input value={address} placeholder="Via Rizzoli 1, Bologna" onChange={(e) => setAddress(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && live && search()} />
              </div>
              <div className="row2">
                <div className="field"><label>Country</label><input value={country} maxLength={2} onChange={(e) => setCountry(e.target.value.toUpperCase())} /></div>
                <Num label="Radius" unit="m" value={radius} step={10} onChange={(v) => setRadius(Math.max(10, Math.min(300, v)))} />
              </div>
              <button className="btn primary" disabled={!live || busy || address.trim().length < 3} onClick={search}>{busy ? 'Searching…' : 'Find with CARTO'}</button>
              {hits.length > 1 && (
                <div className="field">
                  <label>Matches</label>
                  <select value={hit ? hits.indexOf(hit) : 0} onChange={(e) => around(hits[Number(e.target.value)])}>
                    {hits.map((h, i) => <option key={i} value={i}>{h.address}</option>)}
                  </select>
                </div>
              )}
              {found.length > 0 && (
                <ul className="cand-list">
                  {candidates.slice(0, 12).map((c) => (
                    <li key={c.id} className={picked === c.id ? 'on' : ''}><button className="link-btn" onClick={() => setPicked(c.id)}>{c.label}</button></li>
                  ))}
                </ul>
              )}
              {pickedF && (
                <div className="row2">
                  <button className="btn" onClick={() => safely(() => applyPlot(pickedF.polygon, null, pickedF.source === 'parcels' ? 'carto-parcel' : 'carto-building', pickedF.id))}>Use as plot</button>
                  {pickedF.source === 'overture' && <button className="btn" onClick={() => safely(() => applyFootprint(pickedF.polygon, 'carto-building', pickedF.id, pickedF.floors))}>Use as footprint</button>}
                </div>
              )}
            </>
          )}

          {source === 'draw' && (
            <>
              <p className="muted small">Click the plot corners on the map, then Finish (or double-click). The map is centred on the site origin.</p>
              <div className="row2">
                <Num label="Origin longitude" unit="°" step={0.0001} value={origin.lon} onChange={(v) => set((d) => { d.site.origin.lon = v })} />
                <Num label="Origin latitude" unit="°" step={0.0001} value={origin.lat} onChange={(v) => set((d) => { d.site.origin.lat = v })} />
              </div>
              {!drawing ? <button className="btn primary" onClick={() => { setDrawing([]); setInfo('Click the first corner.') }}>Start drawing</button> : (
                <div className="row2">
                  <button className="btn primary" disabled={drawing.length < 3} onClick={() => { safely(() => applyPlot(null, drawing, 'drawn')); setDrawing(null) }}>Finish ({drawing.length})</button>
                  <button className="btn" onClick={() => setDrawing(null)}>Cancel</button>
                </div>
              )}
            </>
          )}

          {source === 'upload' && (
            <>
              <div className="field">
                <label>GeoJSON, KML or DXF</label>
                <input type="file" accept=".geojson,.json,.kml,.dxf" onChange={async (e) => {
                  const f = e.target.files?.[0]
                  if (!f) return
                  setErr(''); setInfo('')
                  try { const r = await parseSiteFile(f); setUpload(r); setInfo(r.note) } catch (x) { setErr((x as Error).message); setUpload(null) }
                }} />
              </div>
              {upload && (
                <div className="row2">
                  <button className="btn" onClick={() => safely(() => upload.kind === 'lonlat' ? applyPlot(upload.ring, null, 'upload') : applyPlot(null, upload.ring, 'upload'))}>Use as plot</button>
                  {upload.kind === 'lonlat' && <button className="btn" onClick={() => safely(() => applyFootprint(upload.ring, 'upload', ''))}>Use as footprint</button>}
                </div>
              )}
            </>
          )}
          {err && <p className="blocked">{err}</p>}
          {info && !err && <p className="muted small">{info}</p>}

          <h3>Setbacks</h3>
          <Num label="All edges" unit="m" step={0.5} value={S.setbacks?.default ?? 0} onChange={(v) => set((d) => { d.site.setbacks = { ...(d.site.setbacks ?? {}), default: Math.max(0, v) } })} />
          {edge != null && S.boundary && (
            <div className="row2">
              <Num label={`Edge ${edge + 1} (selected)`} unit="m" step={0.5} value={sbFor(edge)} onChange={(v) => set((d) => { d.site.setbacks = { ...(d.site.setbacks ?? {}), edges: { ...(d.site.setbacks?.edges ?? {}), [String(edge)]: Math.max(0, v) } } })} />
              <button className="btn" style={{ alignSelf: 'end' }} onClick={() => set((d) => { const e = { ...(d.site.setbacks?.edges ?? {}) }; delete e[String(edge)]; d.site.setbacks = { ...(d.site.setbacks ?? {}), edges: e } })}>Use all-edges value</button>
            </div>
          )}
          {S.boundary && <p className="muted small">Click an edge of the plot to give it its own setback (for example the street front).</p>}

          <h3>Planning limits</h3>
          <div className="row3">
            <Num label="Height" unit="m" step={0.5} value={S.rules?.max_height ?? undefined} onChange={(v) => set((d) => { d.site.rules = { ...(d.site.rules ?? {}), max_height: v || null } })} />
            <Num label="Coverage" step={0.05} value={S.rules?.max_coverage ?? undefined} onChange={(v) => set((d) => { d.site.rules = { ...(d.site.rules ?? {}), max_coverage: v || null } })} />
            <Num label="FAR" step={0.1} value={S.rules?.max_far ?? undefined} onChange={(v) => set((d) => { d.site.rules = { ...(d.site.rules ?? {}), max_far: v || null } })} />
          </div>

          <h3>Seismic action</h3>
          {preview ? (
            <>
              <div className="field">
                <label>Peak ground acceleration ag <span className="unit">g</span></label>
                <Seg options={preview.axes.ag_g} value={S.seismic.ag_g} label={(a) => a.toFixed(2)} onPick={(a) => preview.pick(a, S.ground_category)} />
              </div>
              <div className="field">
                <label>Ground category</label>
                <Seg options={preview.axes.ground} value={S.ground_category} label={(g) => g} onPick={(g) => preview.pick(S.seismic.ag_g, g)} />
              </div>
            </>
          ) : (
            <>
              <div className="row3">
                <Num label="ag" unit="g" value={S.seismic.ag_g} onChange={(v) => set((d) => { d.site.seismic.ag_g = v })} />
                <Num label="F0" step={0.05} value={S.seismic.F0} onChange={(v) => set((d) => { d.site.seismic.F0 = v })} />
                <Num label="Tc*" unit="s" value={S.seismic.Tc_star} onChange={(v) => set((d) => { d.site.seismic.Tc_star = v })} />
              </div>
              <div className="field">
                <label>Ground category <span className="unit">from the geotechnical report</span></label>
                <Seg options={GROUND} value={S.ground_category} label={(g) => g} onPick={(g) => set((d) => { d.site.ground_category = g })} />
              </div>
            </>
          )}
          <div className="row2">
            <Num label="Behaviour factor q" step={0.1} value={S.seismic.q} disabled={!!preview} onChange={(v) => set((d) => { d.site.seismic.q = v })} />
            <div className="field">
              <label>Topography</label>
              <select value={S.topography} disabled={!!preview} onChange={(e) => set((d) => { d.site.topography = e.target.value })}>
                {TOPO.map((t) => <option key={t}>{t}</option>)}
              </select>
            </div>
          </div>
        </div>
      </aside>

      <section className="panel out">
        <h2>Site</h2>
        <p className="muted small">
          {S.address || 'No address'} · plot from {SOURCE_LABEL[S.source?.kind ?? 'drawn']}{S.source?.ref && S.source.ref !== 'sample' ? ` (${S.source.ref})` : ''}
        </p>
        <SitePlan origin={origin} boundary={S.boundary} buildable={bl} footprint={fpEnu}
          context={(S.context ?? []).map((c) => c.footprint)} candidates={candidates} picked={picked} onPick={setPicked}
          setbacks={S.setbacks} edge={edge} onEdge={setEdge} basemap={backend.mode === 'live'}
          drawing={drawing} onDraw={(p) => setDrawing((d) => (d ? [...d, p] : d))}
          onFinish={() => { if (drawing && drawing.length >= 3) { safely(() => applyPlot(null, drawing, 'drawn')); setDrawing(null) } }} />
        <div className="figures">
          <div><span>Plot</span><b>{M.plot_m2?.toFixed(0) ?? '—'}</b><small>m², buildable {M.buildable_m2?.toFixed(0) ?? '—'} m²</small></div>
          <div><span>Footprint</span><b>{M.footprint_m2.toFixed(0)}</b><small>m², coverage {M.coverage != null ? `${(M.coverage * 100).toFixed(0)} %` : '—'}</small></div>
          <div><span>GFA</span><b>{M.gfa_m2.toFixed(0)}</b><small>m², FAR {M.far?.toFixed(2) ?? '—'}</small></div>
          <div><span>Height</span><b>{M.height_m.toFixed(1)}</b><small>m, {M.storeys} storeys</small></div>
        </div>
        <div className="site-grid">
          <div>
            <h4>Planning checks <span className="muted small">update as you edit</span></h4>
            <CheckList checks={planning} />
          </div>
          <figure>
            <figcaption>Design spectrum, ground {bundle?.site.ground_category ?? S.ground_category}{bundle ? ' (last run)' : ''}</figcaption>
            {bundle ? <Spectrum bundle={bundle} /> : <p className="muted small">Run the engine to draw the spectrum with the building's periods.</p>}
          </figure>
        </div>
      </section>
    </div>
  )
}
