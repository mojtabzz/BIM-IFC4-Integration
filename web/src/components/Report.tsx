// Renders the engine's summary report (a small Markdown subset: headings, tables, lists, bold).
import { useState, type ReactNode } from 'react'

function inline(s: string): ReactNode[] {
  const out: ReactNode[] = []
  const re = /\*\*(.+?)\*\*/g
  let last = 0
  let m: RegExpExecArray | null
  while ((m = re.exec(s))) {
    if (m.index > last) out.push(s.slice(last, m.index))
    out.push(<strong key={m.index}>{m[1]}</strong>)
    last = m.index + m[0].length
  }
  if (last < s.length) out.push(s.slice(last))
  return out
}

export default function Report({ md, onDownload }: { md: string; onDownload?: () => void }) {
  const [copied, setCopied] = useState(false)
  const lines = md.split('\n')
  const blocks: ReactNode[] = []
  let i = 0
  while (i < lines.length) {
    const l = lines[i]
    if (l.startsWith('# ')) blocks.push(<h1 key={i}>{l.slice(2)}</h1>)
    else if (l.startsWith('## ')) blocks.push(<h2 key={i}>{l.slice(3)}</h2>)
    else if (l.startsWith('|')) {
      const rows: string[][] = []
      while (i < lines.length && lines[i].startsWith('|')) {
        if (!/^\|[-|\s]+\|?$/.test(lines[i])) rows.push(lines[i].split('|').slice(1, -1).map((c) => c.trim()))
        i++
      }
      const [head, ...body] = rows
      blocks.push(
        <table key={i} className="report-table">
          <thead><tr>{head.map((h, k) => <th key={k}>{h}</th>)}</tr></thead>
          <tbody>{body.map((r, k) => <tr key={k}>{r.map((c, j) => <td key={j}>{inline(c)}</td>)}</tr>)}</tbody>
        </table>,
      )
      continue
    } else if (l.startsWith('- ')) {
      const items: string[] = []
      while (i < lines.length && lines[i].startsWith('- ')) items.push(lines[i++].slice(2))
      blocks.push(<ul key={i}>{items.map((t, k) => <li key={k}>{inline(t)}</li>)}</ul>)
      continue
    } else if (l.trim()) blocks.push(<p key={i}>{inline(l)}</p>)
    i++
  }
  return (
    <div className="report">
      <div className="report-tools">
        <button className="btn" onClick={() => navigator.clipboard.writeText(md).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500) }).catch(() => setCopied(false))}>
          {copied ? 'Copied' : 'Copy report (Markdown)'}
        </button>
        {onDownload && <button className="btn" style={{ marginLeft: 6 }} onClick={onDownload}>Download .md</button>}
      </div>
      {blocks}
    </div>
  )
}
