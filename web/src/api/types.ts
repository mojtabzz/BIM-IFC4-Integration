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
  settlement_mm: number
  q_char: number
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

export interface Bundle {
  schema: string
  intent: Intent
  summary: { geotech: StageSummary; structure: StageSummary }
  site: {
    ground_category: string
    vs_eq: number
    topography: string
    spectrum: Record<string, number | string>
    alpha_S: number
  }
  modal: { fixed_base: { X: number; Y: number }; on_springs: { X: number; Y: number } }
  seismic: Record<'X' | 'Y', { T1: number; Sd_g: number; W: number; Fb: number }>
  model: {
    grid: { x: number[]; y: number[]; names_x: string[]; names_y: string[] }
    levels: { name: string; z: number }[]
    members: Member[]
    footings: Footing[]
    slabs: Slab[]
    storeys: Record<string, { util: number | null; result: Result }>
  }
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
    settlement_before: number
    settlement_after: number
  }[]
}

export interface Counts {
  total: number
  pass: number
  review: number
  fail: number
}

// The design intent: the engine's project JSON.
export interface SoilLayer {
  name: string
  thickness: number
  kind: 'granular' | 'cohesive' | 'fill' | 'rock'
  gamma: number
  gamma_sat?: number
  phi: number
  c?: number
  cu?: number
  E: number
  nu?: number
  Vs: number
  [k: string]: unknown
}

export interface Intent {
  project: { name: string; type?: string; jurisdiction?: string; code: string }
  site: {
    slope_deg?: number
    ridge?: boolean
    seismic: { ag_g: number; F0?: number; Tc_star?: number; q: number }
    ground_category?: string
  }
  soil_profile: { groundwater_depth: number; layers: SoilLayer[] }
  geotech: { approach: string }
  foundations: {
    type?: string
    depth: number
    settlement_limit?: number
    B_max?: number
    pile?: { diameter: number; length: number }
  }
  materials: { foundation_concrete?: string; revit_library?: string }
  building: {
    grid_x: number[]
    grid_y: number[]
    grid_names_x?: string[]
    grid_names_y?: string[]
    storey_heights: number[]
    use?: string
    concrete?: string
    rebar?: string
    columns: { storeys: [number, number]; b: number; h: number }[]
    beams: { b: number; h: number }
    slab_thickness: number
    beam_segments?: number
    stiffness_modifiers?: { beam: number; column: number }
    loads: Record<string, number>
    wind_level_forces?: { X: number[]; Y: number[] }
  }
  revit?: Record<string, unknown>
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
