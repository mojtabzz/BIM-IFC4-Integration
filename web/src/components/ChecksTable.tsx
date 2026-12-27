import { useMemo, useState } from 'react'
import type { Check, Result } from '../api/types'
import { fmtUtil, RESULT_LABEL, utilColor } from '../util'

interface Props {
  checks: Check[]
  selected: string | null
  onSelect: (element: string) => void
}

type SortKey = 'utilisation' | 'element' | 'rule' | 'result'
const RANK: Record<Result, number> = { fail: 0, review: 1, pass: 2 }
const STAGE: Record<string, string> = { A1: 'Architecture', G1: 'Site geotechnics', G2: 'Footings', S2: 'Geotechnics', S4: 'Structure' }

export default function ChecksTable({ checks, selected, onSelect }: Props) {
  const [result, setResult] = useState<Result | 'all'>('all')
  const [stage, setStage] = useState<string>('all')
  const [rule, setRule] = useState<string>('all')
  const [q, setQ] = useState('')
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: 'result', desc: false })

  const rules = useMemo(() => [...new Set(checks.map((c) => c.rule))].sort(), [checks])
  const counts = useMemo(() => {
    const c = { all: checks.length, pass: 0, review: 0, fail: 0 }
    for (const x of checks) c[x.result]++
    return c
  }, [checks])

  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase()
    const r = checks.filter((c) =>
      (result === 'all' || c.result === result) &&
      (stage === 'all' || c.stage === stage) &&
      (rule === 'all' || c.rule === rule) &&
      (!needle || `${c.element} ${c.title} ${c.clause} ${c.rule}`.toLowerCase().includes(needle)),
    )
    const k = sort.key
    const dir = sort.desc ? -1 : 1
    r.sort((a, b) => {
      if (k === 'result') return RANK[a.result] - RANK[b.result] || (b.utilisation ?? 0) - (a.utilisation ?? 0)
      if (k === 'utilisation') return dir * ((a.utilisation ?? -1) - (b.utilisation ?? -1))
      return dir * String(a[k]).localeCompare(String(b[k]))
    })
    return r
  }, [checks, result, stage, rule, q, sort])

  const th = (key: SortKey, text: string) => (
    <th onClick={() => setSort((s) => ({ key, desc: s.key === key ? !s.desc : key === 'utilisation' }))}
      className={sort.key === key ? 'sorted' : ''}>
      {text}{sort.key === key ? (sort.desc ? ' ↓' : ' ↑') : ''}
    </th>
  )

  return (
    <div className="checks">
      <div className="checks-filters">
        <div className="seg">
          {(['all', 'fail', 'review', 'pass'] as const).map((r) => (
            <button key={r} className={result === r ? 'on' : ''} onClick={() => setResult(r)}>
              {r === 'all' ? 'All' : RESULT_LABEL[r]} <span className="n">{counts[r]}</span>
            </button>
          ))}
        </div>
        <select value={stage} onChange={(e) => setStage(e.target.value)}>
          <option value="all">All stages</option>
          {Object.entries(STAGE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <select value={rule} onChange={(e) => setRule(e.target.value)}>
          <option value="all">All rules ({rules.length})</option>
          {rules.map((r) => <option key={r}>{r}</option>)}
        </select>
        <input placeholder="Search element, check or clause" value={q} onChange={(e) => setQ(e.target.value)} />
        <span className="muted">{rows.length} shown</span>
      </div>
      <table className="checks-table">
        <thead>
          <tr>
            {th('result', 'Result')}
            {th('element', 'Element')}
            {th('rule', 'Check')}
            <th>Measured</th>
            <th>Required</th>
            {th('utilisation', 'Utilisation')}
            <th>Clause</th>
          </tr>
        </thead>
        <tbody>
          {rows.slice(0, 400).map((c) => (
            <tr key={c.id} className={selected === c.element ? 'sel' : ''} onClick={() => onSelect(c.element)}>
              <td><span className={`pill ${c.result}`}>{RESULT_LABEL[c.result]}</span></td>
              <td className="mono">{c.element}</td>
              <td>{c.title}<div className="muted mono small">{c.rule}</div></td>
              <td className="mono">{c.measured}</td>
              <td className="mono">{c.required}</td>
              <td>
                <div className="util-cell">
                  <span className="mono">{fmtUtil(c.utilisation)}</span>
                  <div className="bar"><span style={{ width: `${Math.min((c.utilisation ?? 0) * 100, 100)}%`, background: utilColor(c.utilisation) }} /></div>
                </div>
              </td>
              <td className="muted small">{c.clause}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length > 400 && <p className="muted small" style={{ padding: '8px 16px' }}>Showing the first 400 of {rows.length}; narrow the filters to see the rest.</p>}
    </div>
  )
}
