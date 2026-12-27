// Two backends behind one interface:
//  - LiveBackend talks to the FastAPI server (/api), which runs the engine for any intent.
//  - PreviewBackend serves results precomputed for a grid of variants, so the app can run as a
//    static page. History, diff and sign-off then run in the browser with the same rules as the API.
import type { Bundle, Diff, GeocodeHit, Intent, RunRecord, RunResponse, Signature, SignBody, SiteApi, SiteConfig, SiteFeature, SoilProfile } from './types'
import { diffBundles } from './diff'
import { canonical, sha256 } from './hash'

export interface Example {
  id: string
  name: string
  type: string
}

export interface PreviewAxes {
  storeys: number[]
  ag_g: number[]
  soil: { id: string; name: string }[]
  column: number[]
}

export interface Backend {
  mode: 'live' | 'preview'
  examples(): Promise<Example[]>
  example(id: string): Promise<Intent>
  validate(intent: Intent): Promise<string[]>
  run(intent: Intent, parent: string | null, message: string, author: string): Promise<RunResponse>
  runs(): Promise<RunRecord[]>
  get(id: string): Promise<{ record: RunRecord; bundle: Bundle; signature: Signature | null; intact: boolean }>
  diff(a: string, b: string): Promise<Diff>
  sign(id: string, body: SignBody): Promise<Signature>
  /** Download address of the run's IFC 4.3 model; the static preview has no engine to write one. */
  ifcUrl?(id: string): string
  /** Download address of one export format of a run (live engine only). */
  exportUrl?(id: string, fmt: string): string
  exportCatalogue(): Promise<ExportFormat[]>
  siteConfig(): Promise<SiteConfig>
  geocode(address: string, country?: string, source?: SiteApi): Promise<GeocodeHit[]>
  buildings(lon: number, lat: number, radius?: number, source?: SiteApi): Promise<SiteFeature[]>
  parcels(lon: number, lat: number, radius?: number, source?: SiteApi): Promise<SiteFeature[]>
  axes?: PreviewAxes
}

export interface ExportFormat { fmt: string; label: string; group: string; ext: string; available: boolean; note: string }

// The formats the API offers (api/bac_api/exports/__init__.py); the preview lists them as live-only.
export const EXPORT_FORMATS: [string, string, string][] = [
  ['ifc', 'IFC 4.3 model', 'BIM'], ['bcf', 'BCF 2.1 issues', 'BIM'], ['revit', 'Revit import (add-in)', 'BIM'],
  ['dxf', 'DXF drawings', '2D documentation'], ['dwg', 'DWG drawings', '2D documentation'], ['pdf', 'PDF sheets (A3)', '2D documentation'],
  ['png', 'PNG sheets (zip)', '2D documentation'], ['glb', 'glTF (GLB)', '3D'], ['obj', 'OBJ + MTL (zip)', '3D'], ['fbx', 'FBX', '3D'],
  ['3ds', '3DS', '3D'], ['xlsx', 'Quantities and schedules (Excel)', 'Data'], ['csv', 'Schedules as CSV (zip)', 'Data'],
  ['json', 'Run bundle (JSON)', 'Data'], ['md', 'Calculation report (Markdown)', 'Data'], ['all', 'Everything (zip)', 'All'],
]

const q = (o: Record<string, string | number>) => new URLSearchParams(Object.entries(o).map(([k, v]) => [k, String(v)])).toString()

export class ApiError extends Error {
  errors: string[]
  constructor(errors: string[]) {
    super(errors.join('\n'))
    this.errors = errors
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...init })
  if (!r.ok) {
    let detail: unknown = r.statusText
    try {
      detail = (await r.json()).detail
    } catch {
      /* not JSON */
    }
    if (detail && typeof detail === 'object' && 'errors' in detail) throw new ApiError((detail as { errors: string[] }).errors)
    throw new ApiError([String(detail)])
  }
  return r.json() as Promise<T>
}

export class LiveBackend implements Backend {
  mode = 'live' as const
  ifcUrl(id: string) {
    return `/api/runs/${encodeURIComponent(id)}/model.ifc`
  }
  exportUrl(id: string, fmt: string) {
    return `/api/runs/${encodeURIComponent(id)}/export/${encodeURIComponent(fmt)}`
  }
  siteConfig() {
    return call<SiteConfig>('/api/site/config')
  }
  exportCatalogue() {
    return call<ExportFormat[]>('/api/exports')
  }
  geocode(address: string, country = '', source: SiteApi = 'osm') {
    return call<GeocodeHit[]>(`/api/site/geocode?${q({ address, country, source })}`)
  }
  buildings(lon: number, lat: number, radius = 80, source: SiteApi = 'osm') {
    return call<SiteFeature[]>(`/api/site/buildings?${q({ lon, lat, radius, source })}`)
  }
  parcels(lon: number, lat: number, radius = 40, source: SiteApi = 'osm') {
    return call<SiteFeature[]>(`/api/site/parcels?${q({ lon, lat, radius, source })}`)
  }
  examples() {
    return call<Example[]>('/api/examples')
  }
  example(id: string) {
    return call<Intent>(`/api/examples/${encodeURIComponent(id)}`)
  }
  async validate(intent: Intent) {
    return (await call<{ errors: string[] }>('/api/validate', { method: 'POST', body: JSON.stringify(intent) })).errors
  }
  run(intent: Intent, parent: string | null, message: string, author: string) {
    return call<RunResponse>('/api/runs', { method: 'POST', body: JSON.stringify({ intent, parent, message, author }) })
  }
  runs() {
    return call<RunRecord[]>('/api/runs')
  }
  get(id: string) {
    return call<{ record: RunRecord; bundle: Bundle; signature: Signature | null; intact: boolean }>(`/api/runs/${id}`)
  }
  diff(a: string, b: string) {
    return call<Diff>(`/api/diff?a=${a}&b=${b}`)
  }
  sign(id: string, body: SignBody) {
    return call<Signature>(`/api/runs/${id}/sign`, { method: 'POST', body: JSON.stringify(body) })
  }
}

// ---------------------------------------------------------------------------------- preview

interface Manifest {
  base: Intent
  axes: PreviewAxes
  soils: Record<string, SoilProfile>
  variants: Record<string, string> // key -> file
}

export function variantKey(storeys: number, ag: number, soil: string, column: number) {
  return `s${storeys}-a${ag.toFixed(2)}-${soil}-c${column.toFixed(2)}`
}

// Rebuild an intent from the preview axes, the same way preview/make_variants.py does.
export function variantIntent(base: Intent, storeys: number, ag: number, soil: string, column: number, name?: string, soils?: Record<string, SoilProfile>): Intent {
  const P: Intent = JSON.parse(JSON.stringify(base))
  const lower = Math.ceil(storeys / 2)
  P.project.name = name ?? P.project.name
  P.architecture.storeys = Array.from({ length: storeys }, (_, k) => (k === 0
    ? { name: 'Ground', height: 3.6, use: 'residential' as const }
    : { name: `Level ${k}`, height: 3.2, use: 'residential' as const }))
  P.structure.columns = [{ storeys: [1, lower], b: column, h: column }]
  if (storeys > lower) P.structure.columns.push({ storeys: [lower + 1, storeys], b: +(column - 0.1).toFixed(2), h: +(column - 0.1).toFixed(2) })
  P.site.seismic.ag_g = ag
  if (soils?.[soil]) P.site.soil = JSON.parse(JSON.stringify(soils[soil]))
  P.site.ground_category = 'auto'
  P.project.type = `${storeys}-storey RC moment frame, residential`
  return P
}

export const PREVIEW_LIMIT = 'The preview has engine results for the presets only: storeys, seismic zone, soil profile and column size. ' +
  'Edits to the site, footprint, grid, cores or other inputs need the live engine; the planning checks still update as you edit.'
const CARTO_LIVE = 'OpenStreetMap and CARTO lookups run on the live API. In the preview, draw the plot or upload a file.'

async function inflate(buf: ArrayBuffer): Promise<string> {
  const ds = new DecompressionStream('gzip')
  const stream = new Blob([buf]).stream().pipeThrough(ds)
  return new Response(stream).text()
}

const LS_KEY = 'bac-preview-history-v3'

interface Stored {
  records: RunRecord[]
  bundles: Record<string, string> // id -> variant key (bundles are re-read from files)
  intents: Record<string, Intent>
  signatures: Record<string, Signature>
}

export class PreviewBackend implements Backend {
  mode = 'preview' as const
  axes?: PreviewAxes
  private manifest!: Manifest
  private cache = new Map<string, Bundle>()
  private groups = new Map<string, Promise<Record<string, { gz: string }>>>()
  private st: Stored = { records: [], bundles: {}, intents: {}, signatures: {} }
  private base: string

  constructor(base = './data/') {
    this.base = base
    try {
      const raw = localStorage.getItem(LS_KEY)
      if (raw) this.st = JSON.parse(raw)
    } catch {
      /* storage unavailable: history lives in memory */
    }
  }

  async init() {
    this.manifest = await (await fetch(this.base + 'manifest.json')).json()
    this.axes = this.manifest.axes
    return this
  }

  /** The sample intent the preset variants are built from. */
  get baseIntent(): Intent {
    return this.manifest.base
  }

  private save() {
    try {
      localStorage.setItem(LS_KEY, JSON.stringify(this.st))
    } catch {
      /* ignore */
    }
  }

  // Which precomputed variant does this intent correspond to? null if the intent differs elsewhere.
  matchVariant(intent: Intent): string | null {
    const m = this.manifest
    const n = intent.architecture.storeys.length
    const ag = intent.site.seismic.ag_g
    const col = intent.structure.columns[0]?.b ?? 0
    const soil = Object.keys(m.soils ?? {}).find((k) => canonical(m.soils[k]) === canonical(intent.site.soil))
    if (!soil) return null
    const key = variantKey(n, ag, soil, col)
    if (!m.variants[key]) return null
    const expect = variantIntent(m.base, n, ag, soil, col, intent.project.name, m.soils)
    return canonical(expect) === canonical(intent) ? key : null
  }

  private async load(key: string): Promise<Bundle> {
    const hit = this.cache.get(key)
    if (hit) return hit
    const file = this.manifest.variants[key]
    let buf: ArrayBuffer
    if (file.includes('#')) {
      // published preview: variants grouped per file, {key: {"gz": base64 of the gzip bytes}}
      const [path, k] = file.split('#')
      let group = this.groups.get(path)
      if (!group) {
        group = fetch(this.base + path).then((r) => r.json() as Promise<Record<string, { gz: string }>>)
        this.groups.set(path, group)
      }
      const bin = atob((await group)[k].gz)
      const bytes = new Uint8Array(bin.length)
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i)
      buf = bytes.buffer
    } else if (file.endsWith('.json')) {
      const res = await fetch(this.base + file)
      const bin = atob(((await res.json()) as { gz: string }).gz)
      const bytes = new Uint8Array(bin.length)
      for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i)
      buf = bytes.buffer
    } else {
      buf = await (await fetch(this.base + file)).arrayBuffer()
    }
    const b = JSON.parse(await inflate(buf)) as Bundle
    this.cache.set(key, b)
    return b
  }

  async examples() {
    return [{ id: 'riverside', name: this.manifest.base.project.name, type: this.manifest.base.project.type ?? '' }]
  }
  async example() {
    return JSON.parse(JSON.stringify(this.manifest.base)) as Intent
  }
  async validate(intent: Intent) {
    return this.matchVariant(intent) ? [] : [PREVIEW_LIMIT]
  }
  async exportCatalogue(): Promise<ExportFormat[]> {
    return EXPORT_FORMATS.map(([fmt, label, group]) => ({ fmt, label, group, ext: '', available: false, note: 'runs on the live engine' }))
  }
  async siteConfig(): Promise<SiteConfig> {
    return {
      osm: { configured: false, nominatim: '', overpass: '', contact_set: false, attribution: '© OpenStreetMap contributors (ODbL)' },
      carto: { configured: false, connection: '', buildings_table: null, parcels: false },
    }
  }
  async geocode(): Promise<GeocodeHit[]> {
    throw new ApiError([CARTO_LIVE])
  }
  async buildings(): Promise<SiteFeature[]> {
    throw new ApiError([CARTO_LIVE])
  }
  async parcels(): Promise<SiteFeature[]> {
    throw new ApiError([CARTO_LIVE])
  }

  /** The soil profiles the preset variants use. */
  get soils(): Record<string, SoilProfile> {
    return this.manifest.soils ?? {}
  }

  async run(intent: Intent, parent: string | null, message: string, author: string): Promise<RunResponse> {
    const key = this.matchVariant(intent)
    if (!key) throw new ApiError(await this.validate(intent))
    const raw = await this.load(key)
    const bundle: Bundle = { ...raw, intent }
    const created = new Date().toISOString().replace(/\.\d+Z$/, '+00:00')
    const intent_hash = await sha256(intent)
    const bundle_hash = await sha256(bundle)
    const id = (await sha256({ intent: intent_hash, bundle: bundle_hash, parent, created })).slice(0, 10)
    const record: RunRecord = {
      id, parent, created, message: message || 'Run', author: author || 'unknown', intent_hash, bundle_hash,
      project: intent.project.name, summary: bundle.summary, counts: bundle.counts,
    }
    this.st.records.unshift(record)
    this.st.bundles[id] = key
    this.st.intents[id] = intent
    this.save()
    this.cache.set('run:' + id, bundle)
    await new Promise((r) => setTimeout(r, 700)) // the engine takes a few seconds live
    return { record, bundle }
  }

  async runs() {
    return this.st.records.map((r) => ({ ...r, signed: !!this.st.signatures[r.id] }))
  }

  private async bundleOf(id: string): Promise<Bundle> {
    const hit = this.cache.get('run:' + id)
    if (hit) return hit
    const key = this.st.bundles[id]
    if (!key) throw new ApiError([`run ${id} not found`])
    const b = { ...(await this.load(key)), intent: this.st.intents[id] }
    this.cache.set('run:' + id, b)
    return b
  }

  async get(id: string) {
    const record = this.st.records.find((r) => r.id === id)
    if (!record) throw new ApiError([`run ${id} not found`])
    const bundle = await this.bundleOf(id)
    return { record, bundle, signature: this.st.signatures[id] ?? null, intact: (await sha256(bundle)) === record.bundle_hash }
  }

  async diff(a: string, b: string) {
    return diffBundles(await this.bundleOf(a), await this.bundleOf(b))
  }

  async sign(id: string, body: SignBody): Promise<Signature> {
    const { record, bundle, intact } = await this.get(id)
    if (this.st.signatures[id]) throw new ApiError(['run is already signed'])
    if (!intact) throw new ApiError(['bundle does not match its recorded hash'])
    if (!body.engineer.trim() || !body.registration.trim()) throw new ApiError(['engineer name and registration number are required'])
    const fails = bundle.checks.filter((c) => c.result === 'fail')
    if (fails.length) throw new ApiError([`${fails.length} failing checks: a run with failures cannot be signed`])
    const reviews = bundle.checks.filter((c) => c.result === 'review').map((c) => c.id)
    const missing = reviews.filter((cid) => !(body.acknowledged[cid] ?? '').trim())
    if (missing.length) throw new ApiError([`${missing.length} review items need an acknowledgement note`])
    const sig: Omit<Signature, 'seal'> = {
      run_id: id, bundle_hash: record.bundle_hash, intent_hash: record.intent_hash, engineer: body.engineer.trim(),
      registration: body.registration.trim(), statement: body.statement.trim(),
      acknowledged: Object.fromEntries(reviews.map((k) => [k, body.acknowledged[k].trim()])),
      signed_at: new Date().toISOString().replace(/\.\d+Z$/, '+00:00'),
    }
    const full: Signature = { ...sig, seal: await sha256(sig) }
    this.st.signatures[id] = full
    this.save()
    return full
  }

  reset() {
    this.st = { records: [], bundles: {}, intents: {}, signatures: {} }
    this.cache.clear()
    this.save()
  }
}

export async function makeBackend(): Promise<Backend> {
  if (import.meta.env.VITE_BAC_MODE === 'preview') return new PreviewBackend().init()
  return new LiveBackend()
}
