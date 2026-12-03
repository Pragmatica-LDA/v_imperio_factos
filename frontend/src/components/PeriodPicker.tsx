// Selector de período partilhado (Comparar, Iguais): presets em dias ou datas personalizadas.
import { useState } from 'react'
import type { PeriodQuery } from '../router'

export const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/
export const DAY_PRESETS = [7, 30, 90]

/** Lê days/since/until do URL; sem nada válido, `defaultDays`. */
export function parsePeriod(p: URLSearchParams, defaultDays: number): PeriodQuery {
  const since = p.get('since')
  const until = p.get('until')
  if (since && until && ISO_DATE.test(since) && ISO_DATE.test(until)) return { since, until }
  const days = Number(p.get('days'))
  return { days: Number.isInteger(days) && days > 0 ? days : defaultDays }
}

export function PeriodPicker({ value, onChange, maxDays }: {
  value: PeriodQuery
  onChange: (p: PeriodQuery) => void
  /** Limite do backend (ex.: compare.max_days); presets acima dele ficam escondidos. */
  maxDays?: number
}) {
  const custom = Boolean(value.since && value.until)
  const [showDates, setShowDates] = useState(custom)
  const [since, setSince] = useState(value.since ?? '')
  const [until, setUntil] = useState(value.until ?? '')
  const span = ISO_DATE.test(since) && ISO_DATE.test(until)
    ? (Date.parse(until) - Date.parse(since)) / 864e5 + 1
    : 0
  const valid = span >= 1 && (!maxDays || span <= maxDays)
  const presets = DAY_PRESETS.filter((d) => !maxDays || d <= maxDays)
  return (
    <div className="cmp-period">
      <span className="cmp-label">Período</span>
      <div className="cmp-seg" role="group" aria-label="Período">
        {presets.map((d) => (
          <button key={d} type="button" aria-pressed={!custom && value.days === d}
            onClick={() => { setShowDates(false); onChange({ days: d, since: null, until: null }) }}>
            {d} dias
          </button>
        ))}
        <button type="button" aria-pressed={custom || showDates} onClick={() => setShowDates(true)}>Datas…</button>
      </div>
      {(showDates || custom) && (
        <form className="cmp-dates" onSubmit={(e) => { e.preventDefault(); if (valid) onChange({ since, until, days: null }) }}>
          <input type="date" value={since} max={until || undefined} onChange={(e) => setSince(e.target.value)} aria-label="Desde" />
          <span>a</span>
          <input type="date" value={until} min={since || undefined} onChange={(e) => setUntil(e.target.value)} aria-label="Até" />
          <button type="submit" disabled={!valid || (since === value.since && until === value.until)}>Aplicar</button>
          {span > 0 && maxDays && span > maxDays && <small className="muted">Máximo de {maxDays} dias.</small>}
        </form>
      )}
    </div>
  )
}
