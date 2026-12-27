// Read a site boundary from a file: GeoJSON or KML (longitude/latitude) or DXF (local metres).
import { area, type Pt } from './geo'

export interface Parsed { kind: 'lonlat' | 'local'; ring: Pt[]; note: string }

const largest = (rings: Pt[][]) => rings.reduce((a, b) => (area(b) > area(a) ? b : a))
const open = (r: Pt[]): Pt[] => (r.length > 3 && r[0][0] === r[r.length - 1][0] && r[0][1] === r[r.length - 1][1] ? r.slice(0, -1) : r)

function fromGeoJSON(g: unknown): Pt[][] {
  if (!g || typeof g !== 'object') return []
  const o = g as { type?: string; coordinates?: unknown; geometry?: unknown; features?: unknown[]; geometries?: unknown[] }
  switch (o.type) {
    case 'FeatureCollection': return (o.features ?? []).flatMap(fromGeoJSON)
    case 'Feature': return fromGeoJSON(o.geometry)
    case 'GeometryCollection': return (o.geometries ?? []).flatMap(fromGeoJSON)
    case 'Polygon': return [open(((o.coordinates as number[][][])[0]).map(([x, y]) => [x, y] as Pt))]
    case 'MultiPolygon': return (o.coordinates as number[][][][]).map((p) => open(p[0].map(([x, y]) => [x, y] as Pt)))
    default: return []
  }
}

function fromKML(text: string): Pt[][] {
  const doc = new DOMParser().parseFromString(text, 'application/xml')
  const outer = [...doc.getElementsByTagName('outerBoundaryIs')]
  const nodes = outer.length ? outer.map((o) => o.getElementsByTagName('coordinates')[0]).filter(Boolean) : [...doc.getElementsByTagName('coordinates')]
  return nodes.map((c) => open(c.textContent!.trim().split(/\s+/).map((t) => t.split(',').map(Number)).filter((v) => v.length >= 2 && v.every(Number.isFinite)).map(([x, y]) => [x, y] as Pt))).filter((r) => r.length >= 3)
}

function fromDXF(text: string): Pt[][] {
  const lines = text.split(/\r?\n/)
  const pairs: [number, string][] = []
  for (let i = 0; i + 1 < lines.length; i += 2) pairs.push([parseInt(lines[i].trim(), 10), lines[i + 1].trim()])
  const rings: Pt[][] = []
  let cur: Pt[] | null = null, closed = false, x = NaN, inPoly = false
  const flush = () => { if (cur && cur.length >= 3 && closed) rings.push(open(cur)); cur = null; closed = false }
  for (const [code, val] of pairs) {
    if (code === 0) {
      if (val === 'LWPOLYLINE') { flush(); cur = []; inPoly = false }
      else if (val === 'POLYLINE') { flush(); cur = []; inPoly = true }
      else if (val === 'VERTEX' && inPoly) { /* vertices follow */ }
      else if (val === 'SEQEND') { flush(); inPoly = false }
      else if (!inPoly) flush()
      continue
    }
    if (!cur) continue
    if (code === 70) closed = closed || (parseInt(val, 10) & 1) === 1
    else if (code === 10) x = parseFloat(val)
    else if (code === 20 && Number.isFinite(x)) { cur.push([x, parseFloat(val)]); x = NaN }
  }
  flush()
  return rings
}

export async function parseSiteFile(file: File): Promise<Parsed> {
  const text = await file.text()
  const name = file.name.toLowerCase()
  if (name.endsWith('.dxf')) {
    const rings = fromDXF(text)
    if (!rings.length) throw new Error('No closed polyline in this DXF. Draw the plot as one closed polyline, in metres.')
    const r = largest(rings)
    const [cx, cy] = [r.reduce((s, p) => s + p[0], 0) / r.length, r.reduce((s, p) => s + p[1], 0) / r.length]
    return { kind: 'local', ring: r.map(([a, b]) => [a - cx, b - cy]), note: `Closed polyline with ${r.length} vertices, in metres. A DXF has no geographic position: the plot is placed at the site origin; set its longitude and latitude.` }
  }
  const rings = name.endsWith('.kml') ? fromKML(text) : fromGeoJSON(JSON.parse(text))
  if (!rings.length) throw new Error('No polygon in this file. GeoJSON (Polygon or MultiPolygon) and KML polygons are read.')
  const r = largest(rings)
  if (!r.every(([lon, lat]) => Math.abs(lon) <= 180 && Math.abs(lat) <= 90)) throw new Error('These coordinates are not longitude/latitude (WGS84). Export the file in EPSG:4326.')
  return { kind: 'lonlat', ring: r, note: `Polygon with ${r.length} vertices${rings.length > 1 ? ` (the largest of ${rings.length})` : ''}.` }
}
