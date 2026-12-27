// A slim icon toolbar in the style of a diagram editor.
import type { ReactNode } from 'react'

const P = { fill: 'none', stroke: 'currentColor', strokeWidth: 1.6, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const }
export const Icon = {
  play: <svg viewBox="0 0 20 20" {...P}><path d="M6 4l10 6-10 6z" /></svg>,
  history: <svg viewBox="0 0 20 20" {...P}><path d="M3.5 10a6.5 6.5 0 1 0 2-4.7" /><path d="M3 3.5v3h3" /><path d="M10 6.5V10l2.5 1.5" /></svg>,
  sign: <svg viewBox="0 0 20 20" {...P}><path d="M3 15c2-1 3-5 5-5s0 4 2 4 2-3 4-3" /><path d="M3 17.5h14" /></svg>,
  report: <svg viewBox="0 0 20 20" {...P}><path d="M5 2.5h7l3 3v12H5z" /><path d="M12 2.5v3h3M7.5 9h5M7.5 12h5M7.5 15h3" /></svg>,
  cube: <svg viewBox="0 0 20 20" {...P}><path d="M10 2.5l6.5 3.7v7.6L10 17.5l-6.5-3.7V6.2z" /><path d="M3.5 6.2L10 10l6.5-3.8M10 10v7.5" /></svg>,
  reset: <svg viewBox="0 0 20 20" {...P}><path d="M4 10a6 6 0 1 0 1.8-4.3" /><path d="M4 3.5V7h3.5" /></svg>,
  ifc: <svg viewBox="0 0 20 20" {...P}><path d="M10 2.5l6 3.4v6.8L10 16l-6-3.3V5.9z" /><path d="M4 5.9l6 3.4 6-3.4M10 9.3V16" /><path d="M10 17.5v1M7.5 16.8l-.5.9M12.5 16.8l.5.9" /></svg>,
  pipeline: <svg viewBox="0 0 20 20" {...P}><rect x="2" y="7" width="5" height="6" /><rect x="13" y="7" width="5" height="6" /><path d="M7 10h6" /></svg>,
}

export function ToolButton({ icon, label, onClick, active, disabled, primary }: {
  icon: ReactNode; label: string; onClick?: () => void; active?: boolean; disabled?: boolean; primary?: boolean
}) {
  return (
    <button className={`tool${active ? ' on' : ''}${primary ? ' primary' : ''}`} title={label} aria-label={label} onClick={onClick} disabled={disabled}>
      {icon}
      {primary && <span>{label}</span>}
    </button>
  )
}

export const Sep = () => <span className="tool-sep" />
