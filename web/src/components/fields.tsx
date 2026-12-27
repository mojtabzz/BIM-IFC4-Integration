import { useEffect, useState } from 'react'
import { parseList } from '../util'

export const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v))

// A text input for a list of numbers that only commits when the text parses.
export function ListInput({ value, onCommit, disabled }: { value: number[]; onCommit: (v: number[]) => void; disabled?: boolean }) {
  const [text, setText] = useState(value.join(', '))
  useEffect(() => setText(value.join(', ')), [value])
  return (
    <input value={text} disabled={disabled} onChange={(e) => setText(e.target.value)}
      onBlur={() => {
        const v = parseList(text)
        if (v.length && v.every(Number.isFinite)) onCommit(v)
        else setText(value.join(', '))
      }} />
  )
}

export function Num({ label, unit, value, onChange, step = 0.01, disabled }: {
  label: string; unit?: string; value: number | undefined; onChange: (v: number) => void; step?: number; disabled?: boolean
}) {
  return (
    <div className="field">
      <label>{label}{unit && <span className="unit">{unit}</span>}</label>
      <input type="number" step={step} value={value ?? ''} disabled={disabled}
        onChange={(e) => e.target.value !== '' && onChange(Number(e.target.value))} />
    </div>
  )
}

export function Seg<T extends number | string>({ options, value, label, onPick }: { options: T[]; value: T; label: (v: T) => string; onPick: (v: T) => void }) {
  return (
    <div className="seg">
      {options.map((o) => (
        <button key={String(o)} className={o === value || (typeof o === 'number' && Math.abs((o as number) - (value as number)) < 1e-6) ? 'on' : ''} onClick={() => onPick(o)}>
          {label(o)}
        </button>
      ))}
    </div>
  )
}
