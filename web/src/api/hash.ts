// Canonical JSON (sorted keys, no spaces) and SHA-256, matching api/bac_api/bundle.py.
export function canonical(v: unknown): string {
  if (v === null || typeof v !== 'object') return JSON.stringify(v)
  if (Array.isArray(v)) return '[' + v.map(canonical).join(',') + ']'
  const o = v as Record<string, unknown>
  return '{' + Object.keys(o).sort().filter((k) => o[k] !== undefined).map((k) => JSON.stringify(k) + ':' + canonical(o[k])).join(',') + '}'
}

export async function sha256(v: unknown): Promise<string> {
  const data = new TextEncoder().encode(canonical(v))
  const h = await crypto.subtle.digest('SHA-256', data)
  return Array.from(new Uint8Array(h)).map((b) => b.toString(16).padStart(2, '0')).join('')
}
