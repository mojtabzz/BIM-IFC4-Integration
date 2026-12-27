import type { Result } from './api/types'

export const RESULT_LABEL: Record<Result, string> = { pass: 'Pass', review: 'Review', fail: 'Fail' }

// Utilisation colour ramp, shared by the 3D view, bars and legend.
export const UTIL_STOPS: { at: number; color: string; label: string }[] = [
  { at: 0, color: '#9aa7b8', label: '< 0.50' },
  { at: 0.5, color: '#3f8f6b', label: '0.50–0.80' },
  { at: 0.8, color: '#d39a2c', label: '0.80–1.00' },
  { at: 1.0, color: '#c0392b', label: '> 1.00' },
]

export function utilColor(u: number | null | undefined): string {
  if (u == null || !Number.isFinite(u)) return '#c9ccd2'
  let c = UTIL_STOPS[0].color
  for (const s of UTIL_STOPS) if (u >= s.at) c = s.color
  if (u > 1.0) c = UTIL_STOPS[3].color
  return c
}

export const RESULT_COLOR: Record<Result, string> = { pass: '#2e7d4f', review: '#b7791f', fail: '#c0392b' }

export function fmtUtil(u: number | null | undefined) {
  if (u == null) return '—'
  if (!Number.isFinite(u)) return '∞'
  return u.toFixed(2)
}

export function timeAgo(iso: string) {
  const d = new Date(iso)
  const s = (Date.now() - d.getTime()) / 1000
  if (s < 60) return 'just now'
  if (s < 3600) return `${Math.floor(s / 60)} min ago`
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`
  return d.toLocaleDateString()
}

export function parseList(s: string): number[] {
  return s
    .split(/[,;\s]+/)
    .map((x) => x.trim())
    .filter(Boolean)
    .map(Number)
}

import type { Check } from './api/types'

// Highest utilisation of verified (pass/fail) checks and worst result, per element. Review items are
// screening flags (slenderness, θ) whose ratio is not demand/capacity, so they do not colour by utilisation.
export function elementStatus(checks: Check[]) {
  const rank: Record<Result, number> = { pass: 0, review: 1, fail: 2 }
  const out = new Map<string, { util: number | null; result: Result }>()
  for (const c of checks) {
    const e = out.get(c.element) ?? { util: null, result: 'pass' as Result }
    if (c.result !== 'review' && c.utilisation != null && Number.isFinite(c.utilisation)) e.util = e.util == null ? c.utilisation : Math.max(e.util, c.utilisation)
    if (rank[c.result] > rank[e.result]) e.result = c.result
    out.set(c.element, e)
  }
  return out
}

export function governing(checks: Check[]) {
  let best: Check | null = null
  for (const c of checks) {
    if (c.result === 'review' || c.utilisation == null || !Number.isFinite(c.utilisation)) continue
    if (!best || c.utilisation > (best.utilisation ?? 0)) best = c
  }
  return best
}
