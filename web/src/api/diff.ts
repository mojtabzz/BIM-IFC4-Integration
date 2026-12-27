// Browser port of api/bac_api/diff.py, used by the static preview.
import type { Bundle, Diff } from './types'

const UTIL_STEP = 0.05

function flatten(obj: unknown, prefix = '', out: Record<string, unknown> = {}): Record<string, unknown> {
  if (obj && typeof obj === 'object' && !Array.isArray(obj)) {
    for (const [k, v] of Object.entries(obj)) flatten(v, prefix ? `${prefix}.${k}` : k, out)
  } else if (Array.isArray(obj) && obj.length && obj.every((v) => v && typeof v === 'object' && !Array.isArray(v))) {
    obj.forEach((v, i) => flatten(v, `${prefix}[${i}]`, out))
  } else {
    out[prefix] = obj
  }
  return out
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b)

export function diffBundles(a: Bundle, b: Bundle): Diff {
  const fa = flatten(a.intent)
  const fb = flatten(b.intent)
  const intent = [...new Set([...Object.keys(fa), ...Object.keys(fb)])]
    .sort()
    .filter((k) => !same(fa[k], fb[k]))
    .map((path) => ({ path, before: fa[path] ?? null, after: fb[path] ?? null }))

  const ca = new Map(a.checks.map((c) => [c.id, c]))
  const cb = new Map(b.checks.map((c) => [c.id, c]))
  const result_changes: Diff['result_changes'] = []
  const utilisation_changes: Diff['utilisation_changes'] = []
  for (const id of [...ca.keys()].filter((k) => cb.has(k)).sort()) {
    const x = ca.get(id)!
    const y = cb.get(id)!
    if (x.result !== y.result) {
      result_changes.push({ id, element: y.element, title: y.title, before: x.result, after: y.result, util_before: x.utilisation, util_after: y.utilisation })
    } else if (x.utilisation != null && y.utilisation != null && Math.abs(y.utilisation - x.utilisation) >= UTIL_STEP) {
      utilisation_changes.push({ id, element: y.element, title: y.title, before: x.utilisation, after: y.utilisation })
    }
  }
  utilisation_changes.sort((p, q) => Math.abs(q.after - q.before) - Math.abs(p.after - p.before))
  // what a reviewer must see first: new failures, then fixed failures, then the rest (stable sort keeps id order)
  const urgency = (r: { before: string; after: string }) => (r.after === 'fail' ? 0 : r.before === 'fail' ? 1 : 2)
  result_changes.sort((p, q) => urgency(p) - urgency(q))

  const fA = new Map(a.model.footings.map((f) => [f.id, f]))
  const footing_changes = b.model.footings
    .filter((f) => fA.has(f.id) && (fA.get(f.id)!.B !== f.B || fA.get(f.id)!.L !== f.L))
    .map((f) => {
      const o = fA.get(f.id)!
      return { id: f.id, before: `${o.B.toFixed(2)} × ${o.L.toFixed(2)}`, after: `${f.B.toFixed(2)} × ${f.L.toFixed(2)}`, settlement_before: o.settlement_mm, settlement_after: f.settlement_mm }
    })
    .sort((p, q) => p.id.localeCompare(q.id))

  const counts = (bd: Bundle) => {
    const s = bd.summary
    return { total: s.geotech.total + s.structure.total, pass: s.geotech.pass + s.structure.pass, review: s.geotech.review + s.structure.review, fail: s.geotech.fail + s.structure.fail }
  }
  return {
    intent,
    counts: { before: counts(a), after: counts(b) },
    periods: { before: a.modal.on_springs, after: b.modal.on_springs },
    members: { before: a.model.members.length, after: b.model.members.length },
    checks_added: [...cb.keys()].filter((k) => !ca.has(k)).sort(),
    checks_removed: [...ca.keys()].filter((k) => !cb.has(k)).sort(),
    result_changes,
    utilisation_changes: utilisation_changes.slice(0, 100),
    footing_changes,
  }
}
