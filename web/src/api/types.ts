import type { Frame, Grid, Pt, Setbacks } from '../geo'

// Shapes returned by the Building-as-Code API (see api/bac_api/bundle.py).

export type Result = 'pass' | 'review' | 'fail'

export interface Check {
  id: string
  rule: string
  title: string
  element: string
  measured: string
  required: string
  result: Result
  severity: string
  clause: string
  utilisation: number | null
  stage: string
}

export interface Member {
  id: string
  kind: 'column' | 'beam'
  storey: number
  p1: [number, number, number]
  p2: [number, number, number]
  b: number
  h: number
  section: string
  grid: string
  util: number | null
  result: Result
}

export interface Footing {
  id: string
  grid: string
  x: number
  y: number
  B: number
  L: number
  t: number
  D: number
  concrete: string
  N_design: number
  q_design_kPa: number | null
  settlement_mm?: number
  q_char?: number
  verified?: boolean
  util: number | null
  result: Result
}

export interface Slab {
  id: string
  level: number
  z: number
  x0: number
  x1: number
  y0: number
  y1: number
  t: number
}

export interface StageSummary {
  total: number
  pass: number
  fail: number
  review: number
  max_utilisation: number | null
  governing: string | null
}

export interface Counts {
  total: number
  pass: number
  review: number
  fail: number
}

export interface Metrics {
  footprint_m2: number
  perimeter_m: number
  storeys: number
  height_m: number
  gfa_m2: number
  core_m2: number
  net_m2: number
  bays: number
  grid_covered_m2: number
  outside_grid_m2: number
  by_use: Record<string, number>
  plot_m2?: number
  buildable_m2?: number
  coverage?: number | null
  far?: number | null
}

export interface Reaction {
  characteristic: Record<string, { N: number; Hx: number; Hy: number; Mx: number; My: number }>
  uls?: { N_max: number; combo_N_max: string; N_min: number; combo_N_min: string; H_max: number; M_max: number }
  seismic?: { N_max: number; combo_N_max: string; N_min: number; combo_N_min: string; H_max: number; M_max: number }
}

export interface Bundle {
  schema: string
  intent: Intent
  summary: { architecture: StageSummary; geotech?: StageSummary; structure: StageSummary }
  counts: Counts
  site: {
    ground_category: string
    topography: string
    ST: number
    spectrum: Record<string, number | string>
    origin: { lon: number; lat: number }
    address: string
    source: SiteSource
    boundary?: Pt[]
    buildable?: Pt[]
    ground?: { category: string | null; vs_eq: number | null; clause?: string; note?: string } | null
  }
  architecture: {
    frame: Frame
    footprint: Pt[]
    footprint_enu: Pt[]
    storeys: Storey[]
    levels: { name: string; z: number }[]
    cores: Core[]
    bays: [number, number][]
    metrics: Metrics
  }
  modal: { T1: { X: number; Y: number } }
  seismic: Record<'X' | 'Y', { T1: number; Sd_g: number; W: number; Fb: number }>
  model: {
    grid: { x: number[]; y: number[]; names_x: string[]; names_y: string[] }
    levels: { name: string; z: number }[]
    members: Member[]
    footings: Footing[]
    slabs: Slab[]
    storeys: Record<string, { util: number | null; result: Result }>
  }
  reactions: Record<string, Reaction>
  geotech?: { approach: string; footings: Record<string, { q_char: number; Vk_max: number; settlement_mm: number; ks_kN_m3: number; governing: Record<string, { util: number; combination: string }> }> } | null
  design: {
    beams: Record<string, Record<string, string | number>>
    columns: Record<string, Record<string, string | number>>
  }
  checks: Check[]
  report_md: string
}

export interface RunRecord {
  id: string
  parent: string | null
  created: string
  message: string
  author: string
  intent_hash: string
  bundle_hash: string
  project: string
  summary: Bundle['summary']
  counts: Counts
  signed?: boolean
}

export interface Signature {
  run_id: string
  bundle_hash: string
  intent_hash: string
  engineer: string
  registration: string
  statement: string
  acknowledged: Record<string, string>
  signed_at: string
  seal: string
}

export interface Diff {
  intent: { path: string; before: unknown; after: unknown }[]
  counts: { before: Counts; after: Counts }
  periods: { before: { X: number; Y: number }; after: { X: number; Y: number } }
  members: { before: number; after: number }
  checks_added: string[]
  checks_removed: string[]
  result_changes: {
    id: string
    element: string
    title: string
    before: Result
    after: Result
    util_before: number | null
    util_after: number | null
  }[]
  utilisation_changes: { id: string; element: string; title: string; before: number; after: number }[]
  footing_changes: {
    id: string
    before: string
    after: string
    N_before: number | null
    N_after: number | null
  }[]
}

// The design intent (schema bac.intent/2): the source code of the building.
export type Use = 'residential' | 'office' | 'assembly' | 'retail' | 'storage' | 'parking'
export interface Storey { name: string; height: number; use?: Use }
export interface Core { id: string; kind: 'stair' | 'lift' | 'shaft'; x: number; y: number; w: number; d: number }
export interface SiteSource { kind: 'drawn' | 'osm-building' | 'osm-area' | 'carto-building' | 'carto-parcel' | 'upload'; ref?: string; fetched?: string }
export type SoilKind = 'fill' | 'granular' | 'cohesive' | 'rock'
export interface SoilLayer { name: string; thickness: number; kind: SoilKind; gamma?: number; gamma_sat?: number; phi?: number; c?: number; cu?: number | null; E?: number; nu?: number; Vs?: number | null; N60?: number | null; fines?: number | null; Cc?: number; Cr?: number; e0?: number; ocr?: number; cv?: number; psi?: number }
export interface SoilProfile { groundwater_depth: number; layers: SoilLayer[] }
export interface ContextBuilding { id: string; footprint: Pt[]; height?: number | null }

export interface Intent {
  schema: 'bac.intent/2'
  project: { name: string; type?: string; jurisdiction?: string; code: string }
  site: {
    address?: string
    source: SiteSource
    origin: { lon: number; lat: number }
    boundary?: Pt[]
    setbacks?: Setbacks
    rules?: { max_height?: number | null; max_coverage?: number | null; max_far?: number | null }
    context?: ContextBuilding[]
    seismic: { ag_g: number; F0?: number; Tc_star?: number; q: number }
    ground_category: string            // A–E, or 'auto' from the soil profile
    topography: string
    soil?: SoilProfile
    geotech?: { approach: string; settlement_limit?: number }
  }
  architecture: {
    frame: Frame
    footprint: Pt[]
    storeys: Storey[]
    grid: Grid
    cores: Core[]
  }
  structure: {
    concrete?: string
    rebar?: string
    columns: { storeys: [number, number]; b: number; h: number }[]
    beams: { b: number; h: number }
    slab_thickness: number
    beam_segments?: number
    stiffness_modifiers?: { beam: number; column: number }
    loads: Record<string, number>
    wind?: { qp: number; cf: number }
    footings?: { B: number; L: number; t: number; depth: number; concrete?: string; overrides?: Record<string, Partial<{ B: number; L: number; t: number; depth: number }>> }
  }
}

// CARTO answers relayed by the API (/api/site/*)
export interface GeocodeHit { address: string; lon: number; lat: number; city?: string | null; country?: string | null; provider?: string | null }
export interface SiteFeature { id: string; polygon: Pt[]; height?: number | null; floors?: number | null; class?: string | null; name?: string | null; distance_m: number; area_m2?: number; source: 'osm' | 'osm-area' | 'overture' | 'parcels' }
export type CartoFeature = SiteFeature
export type SiteApi = 'osm' | 'carto'
export interface SiteConfig {
  osm: { configured: boolean; nominatim: string; overpass: string; contact_set: boolean; attribution: string }
  carto: { configured: boolean; connection: string; buildings_table: string | null; parcels: boolean }
}

export interface RunResponse {
  record: RunRecord
  bundle: Bundle
}

export interface SignBody {
  engineer: string
  registration: string
  statement: string
  acknowledged: Record<string, string>
}
