// GIS stage: find or draw the plot, set setbacks and planning limits, the ground (soil profile, ground
// category, design approach) and the seismic data of the site. OpenStreetMap needs no key; CARTO needs
// the server's token. Both are called by the live API.
import { useEffect, useMemo, useState } from 'react'
import { ApiError, type Backend, type PreviewAxes } from '../api/client'
import type { Bundle, Check, GeocodeHit, Intent, SiteApi, SiteConfig, SiteFeature } from '../api/types'
import { archChecks, archMetrics } from '../archChecks'
import { autoGrid, buildable, centroid, frameToEnu, lonlatToEnu, outlineToFootprint, placeOnSite, selfIntersects, type Pt } from '../geo'
import { parseSiteFile } from '../upload'
import { clone, Num, Seg } from './fields'
import SitePlan, { type Basemap, type Candidate } from './SitePlan'
import { DEFAULT_LAYER, SoilColumn, SoilEditor } from './Soil'
import Spectrum from './Spectrum'

type Source = SiteApi | 'draw' | 'upload'
type Kind = 'buildings' | 'plots'
const GROUND = ['A', 'B', 'C', 'D', 'E']
const TOPO = ['T1', 'T2', 'T3', 'T4']
const APPROACHES = ['NTC2018', 'EC7-DA1', 'EC7-DA2', 'EC7-DA3', 'ASD']
const SOURCE_LABEL: Record<Intent['site']['source']['kind'], string> = {
  drawn: 'drawn by hand', 'osm-building': 'an OpenStreetMap building outline', 'osm-area': 'an OpenStreetMap land area',
  'carto-building': 'a CARTO building footprint (Overture Maps)', 'carto-parcel': 'a CARTO parcel', upload: 'an uploaded file',
}

interface Props {
  backend: Backend
  intent: Intent
  onChange: (i: Intent) => void
  bundle?: Bundle
  preview?: { axes: PreviewAxes; pick: (ag: number, soil: string) => void; soil: string | null }
}

function CheckList({ checks, empty }: { checks: Check[]; empty: string }) {
  if (!checks.length) return <p className="muted small">{empty}</p>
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
  const [source, setSource] = useState<Source>('osm')
  const [kind, setKind] = useState<Kind>('buildings')
  const [cfg, setCfg] = useState<SiteConfig | null>(null)
  const [basemap, setBasemap] = useState<Basemap>('osm')
  const [address, setAddress] = useState(P.site.address ?? '')
  const [country, setCountry] = useState('IT')
  const [hits, setHits] = useState<GeocodeHit[]>([])
  const [hit, setHit] = useState<GeocodeHit | null>(null)
  const [radius, setRadius] = useState(80)
  const [found, setFound] = useState<SiteFeature[]>([])
  const [picked, setPicked] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [info, setInfo] = useState('')
  const [drawing, setDrawing] = useState<Pt[] | null>(null)
  const [edge, setEdge] = useState<number | null>(null)
  const [upload, setUpload] = useState<{ ring: Pt[]; kind: 'lonlat' | 'local'; note: string } | null>(null)

  useEffect(() => { backend.siteConfig().then(setCfg).catch(() => setCfg(null)) }, [backend])

  const set = (fn: (d: Intent) => void) => { const d = clone(P); fn(d); onChange(d) }
  const S = P.site
  const origin = S.origin
  const api: SiteApi | null = source === 'osm' || source === 'carto' ? source : null
  const live = api === 'osm' ? !!cfg?.osm.configured : api === 'carto' ? !!cfg?.carto.configured : false
  const bl = useMemo(() => (S.boundary ? buildable(S.boundary, S.setbacks) : []), [S.boundary, S.setbacks])
  const fpEnu = useMemo(() => frameToEnu(P.architecture.footprint, P.architecture.frame), [P.architecture])
  const M = useMemo(() => archMetrics(P), [P])
  const planning = useMemo(() => archChecks(P, M).filter((c) => ['ARCH-SETBACK', 'ARCH-COVERAGE', 'ARCH-FAR', 'ARCH-HEIGHT'].includes(c.rule)), [P, M])
  const siteGeo = bundle ? bundle.checks.filter((c) => c.stage === 'G1') : []
  const footingDepth = P.structure.footings?.depth ?? 1.5

  const isBuilding = (f: SiteFeature) => f.source === 'osm' || f.source === 'overture'
  const candidates: Candidate[] = found.map((f) => ({
    id: f.id, kind: isBuilding(f) ? 'building' : 'parcel', ring: lonlatToEnu(f.polygon, origin.lon, origin.lat),
    label: isBuilding(f)
      ? `${f.name ? `${f.name}: ` : ''}${f.class ?? 'building'}${f.floors ? `, ${f.floors} floors` : ''}${f.height ? `, ${f.height} m` : ''} · ${f.distance_m} m away`
      : `${f.name ? `${f.name}: ` : ''}${f.class ?? 'parcel'}${f.area_m2 ? `, ${f.area_m2} m²` : ''} · ${f.distance_m ? `${f.distance_m} m away` : 'contains the address'}`,
  }))
  const pickedF = found.find((f) => f.id === picked)
  const kindOf = (f: SiteFeature): Intent['site']['source']['kind'] =>
    f.source === 'osm' ? 'osm-building' : f.source === 'osm-area' ? 'osm-area' : f.source === 'overture' ? 'carto-building' : 'carto-parcel'

  const fail = (e: unknown) => setErr(e instanceof ApiError ? e.errors.join(' ') : String(e))
  const lookup = (h: GeocodeHit, k: Kind) => (k === 'plots' ? backend.parcels(h.lon, h.lat, Math.min(radius, 60), api!) : backend.buildings(h.lon, h.lat, radius, api!))
  const search = async () => {
    setErr(''); setInfo(''); setBusy(true)
    try {
      const h = await backend.geocode(address, country, api!)
      setHits(h)
      if (!h.length) setErr('No location found for this address.')
      else await around(h[0], kind)
    } catch (e) { fail(e) } finally { setBusy(false) }
  }
  const around = async (h: GeocodeHit, k: Kind) => {
    setHit(h); setBusy(true); setErr(''); setPicked(null)
    try {
      const f = await lookup(h, k)
      setFound(f)
      setInfo(f.length ? `${f.length} ${k === 'plots' ? 'plots' : 'buildings'} around ${h.address.split(',')[0]}. Pick one on the map or in the list.` : `Nothing within ${radius} m; widen the radius.`)
      if (!S.boundary?.length) set((d) => { d.site.origin = { lon: h.lon, lat: h.lat }; d.site.address = h.address })
    } catch (e) { fail(e) } finally { setBusy(false) }
  }

  /** Set a new plot (site metres around a new origin) and keep the building, centred in the buildable area. */
  const applyPlot = (ringLonLat: Pt[] | null, ringEnu: Pt[] | null, sk: Intent['site']['source']['kind'], ref = '') => {
    set((d) => {
      let enu: Pt[]
      let context: Pt[][] = []
      if (ringLonLat) {
        const [lon, lat] = centroid(ringLonLat)
        d.site.origin = { lon: +lon.toFixed(7), lat: +lat.toFixed(7) }
        enu = lonlatToEnu(ringLonLat, lon, lat)
        context = found.filter((f) => f.id !== ref && isBuilding(f)).map((f) => lonlatToEnu(f.polygon, lon, lat))
      } else {
        enu = ringEnu!
      }
      if (selfIntersects(enu)) throw new Error('the outline crosses itself')
      d.site.boundary = enu.map(([x, y]) => [+x.toFixed(3), +y.toFixed(3)] as Pt)
      d.site.source = { kind: sk, ref, fetched: new Date().toISOString().slice(0, 10) }
      d.site.context = context.map((r, i) => ({ id: `ctx-${i}`, footprint: r }))
      if (hit && ringLonLat) d.site.address = hit.address
      d.site.setbacks = { default: d.site.setbacks?.default || 3, edges: {} }
      d.architecture.frame = placeOnSite(d.architecture.footprint, d.site.boundary, d.site.setbacks)
    })
    setEdge(null)
    setInfo('Plot set. The building keeps its footprint, grid and cores, and is centred in the buildable area.')
  }

  /** Use an existing outline as the project footprint, with a grid fitted to it. */
  const applyFootprint = (ringLonLat: Pt[], sk: Intent['site']['source']['kind'], ref: string, floors?: number | null) => {
    set((d) => {
      const [lon, lat] = centroid(ringLonLat)
      d.site.origin = { lon: +lon.toFixed(7), lat: +lat.toFixed(7) }
      const enu = lonlatToEnu(ringLonLat, lon, lat)
      d.site.boundary = enu
      d.site.setbacks = { default: 0, edges: {} }
      d.site.source = { kind: sk, ref, fetched: new Date().toISOString().slice(0, 10) }
      d.site.context = found.filter((f) => f.id !== ref && isBuilding(f)).map((f, i) => ({ id: `ctx-${i}`, footprint: lonlatToEnu(f.polygon, lon, lat), height: f.height }))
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
  const offline = backend.mode === 'preview'
    ? 'OpenStreetMap and CARTO lookups run on the live API. In the preview, draw the plot or upload a file.'
    : api === 'carto' ? 'CARTO is not configured on this server: set CARTO_API_BASE_URL and CARTO_API_TOKEN (see the README).'
      : 'Cannot reach the site service.'

  return (
    <div className="stage">
      <aside className="panel inputs">
        <div className="form">
          <h3>Plot</h3>
          <div className="seg wide">
            {(['osm', 'carto', 'draw', 'upload'] as Source[]).map((s) => (
              <button key={s} className={source === s ? 'on' : ''} onClick={() => { setSource(s); setFound([]); setPicked(null); setErr(''); setInfo(''); setDrawing(null) }}>
                {{ osm: 'OpenStreetMap', carto: 'CARTO', draw: 'Draw', upload: 'Upload' }[s]}
              </button>
            ))}
          </div>

          {api && (
            <>
              {!live && <p className="note">{offline}</p>}
              {api === 'osm' && live && <p className="muted small">Nominatim finds the address; Overpass returns the outlines around it. Data © OpenStreetMap contributors (ODbL).</p>}
              {api === 'carto' && live && kind === 'plots' && !cfg?.carto.parcels && <p className="note">No parcel table configured: set CARTO_PARCELS_TABLE on the API server.</p>}
              <div className="seg">
                <button className={kind === 'buildings' ? 'on' : ''} onClick={() => { setKind('buildings'); if (hit) around(hit, 'buildings') }}>Building outlines</button>
                <button className={kind === 'plots' ? 'on' : ''} onClick={() => { setKind('plots'); if (hit) around(hit, 'plots') }}>{api === 'osm' ? 'Land areas' : 'Parcels'}</button>
              </div>
              <div className="field">
                <label>Address</label>
                <input value={address} placeholder="Via Rizzoli 1, Bologna" onChange={(e) => setAddress(e.target.value)}
                  onKeyDown={(e) => e.key === 'Enter' && live && search()} />
              </div>
              <div className="row2">
                <div className="field"><label>Country</label><input value={country} maxLength={2} onChange={(e) => setCountry(e.target.value.toUpperCase())} /></div>
                <Num label="Radius" unit="m" value={radius} step={10} onChange={(v) => setRadius(Math.max(10, Math.min(300, v)))} />
              </div>
              <button className="btn primary" disabled={!live || busy || address.trim().length < 3} onClick={search}>
                {busy ? 'Searching…' : api === 'osm' ? 'Find on OpenStreetMap' : 'Find with CARTO'}
              </button>
              {hits.length > 1 && (
                <div className="field">
                  <label>Matches</label>
                  <select value={hit ? hits.indexOf(hit) : 0} onChange={(e) => around(hits[Number(e.target.value)], kind)}>
                    {hits.map((h, i) => <option key={i} value={i}>{h.address}</option>)}
                  </select>
                </div>
              )}
              {found.length > 0 && (
                <ul className="cand-list">
                  {candidates.slice(0, 15).map((c) => (
                    <li key={c.id} className={picked === c.id ? 'on' : ''}><button className="link-btn" onClick={() => setPicked(c.id)}>{c.label}</button></li>
                  ))}
                </ul>
              )}
              {pickedF && (
                <div className="row2">
                  <button className="btn" onClick={() => safely(() => applyPlot(pickedF.polygon, null, kindOf(pickedF), pickedF.id))}>Use as plot</button>
                  {isBuilding(pickedF) && <button className="btn" onClick={() => safely(() => applyFootprint(pickedF.polygon, kindOf(pickedF), pickedF.id, pickedF.floors))}>Use as footprint</button>}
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

          <h3>Ground</h3>
          {preview && (
            <div className="field">
              <label>Soil profile <span className="unit">preview presets</span></label>
              <Seg options={preview.axes.soil.map((s) => s.id)} value={preview.soil ?? ''} label={(id) => preview.axes.soil.find((s) => s.id === id)?.name ?? id}
                onPick={(id) => preview.pick(S.seismic.ag_g, id)} />
            </div>
          )}
          {S.soil ? (
            <>
              <Num label="Groundwater depth" unit="m" step={0.5} value={S.soil.groundwater_depth} onChange={(v) => set((d) => { d.site.soil!.groundwater_depth = v })} />
              <p className="muted small">{S.soil.layers.length} layers, {S.soil.layers.reduce((a, l) => a + l.thickness, 0).toFixed(1)} m: edit them next to the soil column.</p>
              <div className="row2">
                <div className="field">
                  <label>Design approach</label>
                  <select value={S.geotech?.approach ?? 'NTC2018'} onChange={(e) => set((d) => { d.site.geotech = { ...(d.site.geotech ?? {}), approach: e.target.value } })}>
                    {APPROACHES.map((a) => <option key={a}>{a}</option>)}
                  </select>
                </div>
                <Num label="Settlement limit" unit="mm" step={5} value={(S.geotech?.settlement_limit ?? 0.025) * 1000}
                  onChange={(v) => set((d) => { d.site.geotech = { approach: d.site.geotech?.approach ?? 'NTC2018', settlement_limit: v / 1000 } })} />
              </div>
              <button className="link-btn" onClick={() => set((d) => { delete d.site.soil; if (d.site.ground_category === 'auto') d.site.ground_category = 'C' })}>Remove the soil profile (footings then go unverified)</button>
            </>
          ) : (
            <>
              <p className="muted small">With a soil profile, the run verifies your footings (bearing, sliding, eccentricity, settlement) and screens the site for liquefaction.</p>
              <button className="btn" onClick={() => set((d) => { d.site.soil = { groundwater_depth: 3, layers: [{ ...DEFAULT_LAYER, name: 'Made ground', thickness: 1.2, kind: 'fill', phi: 28, E: 8000, Vs: 150 }, { ...DEFAULT_LAYER, name: 'Dense sand', thickness: 20, phi: 35, E: 50000, Vs: 350 }] }; d.site.geotech = { approach: 'NTC2018', settlement_limit: 0.025 } })}>Add a soil profile</button>
            </>
          )}
          <div className="field">
            <label>Ground category</label>
            <Seg options={S.soil ? ['auto', ...GROUND] : GROUND} value={S.ground_category} label={(g) => (g === 'auto' ? 'From soil' : g)}
              onPick={(g) => set((d) => { d.site.ground_category = g })} />
          </div>

          <h3>Seismic action</h3>
          {preview ? (
            <div className="field">
              <label>Peak ground acceleration ag <span className="unit">g</span></label>
              <Seg options={preview.axes.ag_g} value={S.seismic.ag_g} label={(a) => a.toFixed(2)} onPick={(a) => preview.pick(a, preview.soil ?? preview.axes.soil[0].id)} />
            </div>
          ) : (
            <div className="row3">
              <Num label="ag" unit="g" value={S.seismic.ag_g} onChange={(v) => set((d) => { d.site.seismic.ag_g = v })} />
              <Num label="F0" step={0.05} value={S.seismic.F0} onChange={(v) => set((d) => { d.site.seismic.F0 = v })} />
              <Num label="Tc*" unit="s" value={S.seismic.Tc_star} onChange={(v) => set((d) => { d.site.seismic.Tc_star = v })} />
            </div>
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
        <div className="editor-head">
          <h2>Site</h2>
          <div className="seg">
            {(['osm', 'carto', 'none'] as Basemap[]).map((b) => (
              <button key={b} className={basemap === b ? 'on' : ''} onClick={() => setBasemap(b)}>{{ osm: 'OSM map', carto: 'CARTO map', none: 'No map' }[b]}</button>
            ))}
          </div>
        </div>
        <p className="muted small">
          {S.address || 'No address'} · plot from {SOURCE_LABEL[S.source?.kind ?? 'drawn']}{S.source?.ref && S.source.ref !== 'sample' ? ` (${S.source.ref})` : ''}
        </p>
        <SitePlan origin={origin} boundary={S.boundary} buildable={bl} footprint={fpEnu}
          context={(S.context ?? []).map((c) => c.footprint)} candidates={candidates} picked={picked} onPick={setPicked}
          setbacks={S.setbacks} edge={edge} onEdge={setEdge} basemap={backend.mode === 'live' ? basemap : 'none'}
          drawing={drawing} onDraw={(p) => setDrawing((d) => (d ? [...d, p] : d))}
          onFinish={() => { if (drawing && drawing.length >= 3) { safely(() => applyPlot(null, drawing, 'drawn')); setDrawing(null) } }} />
        <div className="figures">
          <div><span>Plot</span><b>{M.plot_m2?.toFixed(0) ?? '—'}</b><small>m², buildable {M.buildable_m2?.toFixed(0) ?? '—'} m²</small></div>
          <div><span>Footprint</span><b>{M.footprint_m2.toFixed(0)}</b><small>m², coverage {M.coverage != null ? `${(M.coverage * 100).toFixed(0)} %` : '—'}</small></div>
          <div><span>Ground</span><b>{bundle?.site.ground_category ?? (S.ground_category === 'auto' ? '…' : S.ground_category)}</b><small>{bundle?.site.ground?.vs_eq ? `Vs,eq ${bundle.site.ground.vs_eq} m/s` : S.ground_category === 'auto' ? 'from the soil profile' : 'input'}</small></div>
          <div><span>Height</span><b>{M.height_m.toFixed(1)}</b><small>m, {M.storeys} storeys</small></div>
        </div>
        <div className="site-grid three">
          <div>
            <h4>Planning checks <span className="muted small">update as you edit</span></h4>
            <CheckList checks={planning} empty="No planning limits set." />
            <h4 style={{ marginTop: 12 }}>Site geotechnics{bundle ? ' (last run)' : ''}</h4>
            <CheckList checks={siteGeo} empty={S.soil ? 'Run the engine to classify the ground and screen for liquefaction.' : 'No soil profile.'} />
          </div>
          <figure>
            <figcaption>Soil profile</figcaption>
            {S.soil ? <SoilColumn soil={S.soil} footingDepth={footingDepth} /> : <p className="muted small">No soil profile: add one under Ground.</p>}
          </figure>
          <figure>
            <figcaption>Design spectrum, ground {bundle?.site.ground_category ?? S.ground_category}{bundle ? ' (last run)' : ''}</figcaption>
            {bundle ? <Spectrum bundle={bundle} /> : <p className="muted small">Run the engine to draw the spectrum with the building's periods.</p>}
          </figure>
        </div>
        {S.soil && (
          <div className="soil-edit">
            <h4>Soil layers <span className="muted small">γ kN/m³ · φ′ ° · c′ and cu kPa · E MPa · Vs m/s · N60 blows (from the geotechnical investigation)</span></h4>
            <SoilEditor soil={S.soil} onChange={(s) => set((d) => { d.site.soil = s })} />
          </div>
        )}
      </section>
    </div>
  )
}
