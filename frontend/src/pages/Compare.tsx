// Comparar entidades lado a lado (#/comparar?e=12,34&days=30) e análises guardadas no backoffice (#/comparar/<id>).
import { useEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent } from 'react'
import { apiGet, useApi } from '../api'
import { parsePeriod, PeriodPicker } from '../components/PeriodPicker'
import { ArticleRow, Empty, ErrorBox, Kicker, Loading, SiteTag, StackBar } from '../components/ui'
import { ago, dateRange, dateShort, ENTITY_TYPE, num, PIECE, signed } from '../format'
import { compareQuery, href, replaceRoute, type CompareQuery, type PeriodQuery } from '../router'
import { sortSites, useSites } from '../sites'
import type {
  CompareData, CompareEntity, CompareLimits, EntityDetail, SavedComparison, SavedComparisonDetail, SavedComparisonList,
  SearchResult, Tone,
} from '../types'

// Só até à 1.ª resposta da API (/comparisons/ ou /compare/ trazem `limits` e `thresholds`, parâmetros do backoffice).
const FALLBACK_LIMITS: CompareLimits = { min_entities: 2, max_entities: 6, max_days: 366, default_days: 30 }
const FALLBACK_TONE = 0.25

/** Cor de cada entidade pela ordem em que é escolhida (--cmp-0…5 em styles.css; a paleta repete-se se houver mais). */
const PALETTE = 6
const color = (i: number) => `var(--cmp-${i % PALETTE})`
/** Traço por entidade: a cor não é o único canal (daltonismo, impressão a preto). */
const DASH = ['', '7 3', '2 3', '10 3 2 3', '4 4', '1 2']
const ec = (i: number) => ({ '--ec': color(i) }) as CSSProperties

const TONES: { key: Tone; label: string }[] = [
  { key: 'positivo', label: 'Positivo' },
  { key: 'neutro', label: 'Neutro' },
  { key: 'negativo', label: 'Negativo' },
]

function parseQuery(p: URLSearchParams, defaultDays: number): CompareQuery {
  const e = [...new Set((p.get('e') ?? '').split(',').map(Number).filter((n) => Number.isInteger(n) && n > 0))]
  return { e, ...parsePeriod(p, defaultDays) }
}

const periodLabel = (c: PeriodQuery) =>
  c.since && c.until ? dateRange(c.since, c.until) : c.days ? `últimos ${c.days} dias` : 'período por omissão'

/** Classe do tom médio pelo limiar do backend (front.tone_threshold), como no resto do site. */
const toneCls = (v: number | null | undefined, thr: number) =>
  v === null || v === undefined ? '' : v > thr ? 'tv-positivo' : v < -thr ? 'tv-negativo' : 'tv-neutro'

function ToneValue({ v, thr }: { v: number | null | undefined; thr: number }) {
  return <span className={`tv ${toneCls(v, thr)}`}>{signed(v)}</span>
}

// Página "Comparar" ----------------------------------------------------------------------------------------------

export function Compare({ params }: { params: URLSearchParams }) {
  // O URL é a fonte de verdade (partilhável); as alterações substituem o hash sem scroll nem histórico.
  const saved = useApi<SavedComparisonList>('/api/front/comparisons/')
  // Limites: da última comparação, senão da lista de análises (chega antes de haver comparação), senão fallback.
  const [lastLimits, setLastLimits] = useState<CompareLimits | null>(null)
  const limits = lastLimits ?? saved.data?.limits ?? FALLBACK_LIMITS
  const { min_entities: MIN, max_entities: MAX } = limits
  const q = useMemo(() => parseQuery(params, limits.default_days), [params, limits.default_days])
  const set = (next: Partial<CompareQuery>) => replaceRoute(href.compare({ ...q, ...next }))

  const ready = q.e.length >= MIN && q.e.length <= MAX
  const res = useApi<CompareData>(ready ? `/api/front/compare/?${compareQuery(q)}` : null)
  useEffect(() => { if (res.data?.limits) setLastLimits(res.data.limits) }, [res.data])
  const names = useEntityNames(q.e, res.data, MIN)
  // useApi guarda os dados anteriores: só os mostra se ainda correspondem a uma selecção válida.
  const data = ready ? res.data : null

  return (
    <div className="compare">
      <header className="detail-head">
        <div className="detail-crumbs">Comparar</div>
        <h1 className="detail-title">Lado a lado</h1>
        <p className="detail-lead">
          Quanto se fala de cada um, em que tom, em que meios e a propósito de quê. Escolha entre {MIN} e {MAX} pessoas, partidos ou instituições.
        </p>
      </header>

      {saved.data && saved.data.results.length > 0 && <SavedList items={saved.data.results} />}

      <section className="cmp-config" aria-label="Configuração da comparação">
        <EntityPicker
          ids={q.e}
          names={names}
          max={MAX}
          onAdd={(id) => q.e.length < MAX && !q.e.includes(id) && set({ e: [...q.e, id] })}
          onRemove={(id) => set({ e: q.e.filter((x) => x !== id) })}
        />
        <PeriodPicker value={q} onChange={set} maxDays={limits.max_days} />
      </section>

      {!ready ? (
        <Empty>
          {q.e.length === 0
            ? 'Procure uma entidade para começar.'
            : q.e.length > MAX
              ? `No máximo ${MAX} entidades: retire ${q.e.length - MAX}.`
              : `Junte mais ${MIN - q.e.length === 1 ? 'uma entidade' : `${MIN - q.e.length} entidades`} para comparar.`}
        </Empty>
      ) : res.error && !res.loading ? (
        <ErrorBox error={res.error} retry={res.reload} />
      ) : !data ? (
        <Loading label="A comparar" />
      ) : (
        <div className={res.loading ? 'cmp-stale' : ''} aria-busy={res.loading}>
          <CompareResults data={data} />
        </div>
      )}
    </div>
  )
}

/** Nomes para os chips: da resposta do /compare/ ou, para ids ainda sem resultado (ex.: vindo da página da entidade), do detalhe. */
function useEntityNames(ids: number[], data: CompareData | null, min: number) {
  const [names, setNames] = useState<Record<number, string>>({})
  const key = ids.join(',')
  useEffect(() => {
    if (!data) return
    setNames((n) => ({ ...n, ...Object.fromEntries(data.entities.map((e) => [e.id, e.name])) }))
  }, [data])
  useEffect(() => {
    if (ids.length >= min) return // o /compare/ traz os nomes
    for (const id of ids) {
      if (names[id]) continue
      apiGet<EntityDetail>(`/api/front/entities/${id}/`)
        .then((e) => setNames((n) => ({ ...n, [id]: e.name })))
        .catch(() => setNames((n) => ({ ...n, [id]: `#${id}` })))
    }
  }, [key]) // eslint-disable-line react-hooks/exhaustive-deps
  const remember = (id: number, name: string) => setNames((n) => (n[id] ? n : { ...n, [id]: name }))
  return { names, remember }
}

// Análises guardadas -----------------------------------------------------------------------------------------------

function SavedList({ items }: { items: SavedComparison[] }) {
  return (
    <section className="cmp-saved-wrap" aria-labelledby="h-saved">
      <Kicker><span id="h-saved">Análises</span> — comparações preparadas pela redacção</Kicker>
      <div className="cmp-saved">
        {items.map((c) => (
          <a key={c.id} className="cmp-saved-card" href={href.comparison(c.id)}>
            <span className="cmp-saved-title">{c.title}</span>
            <span className="cmp-saved-ents">
              {c.entities.map((e, i) => (
                <span key={e.id} style={ec(i)}><i className="cmp-dot" /> {e.name}</span>
              ))}
            </span>
            <span className="cmp-saved-meta">{periodLabel(c)} · actualizada {ago(c.updated_at)}</span>
          </a>
        ))}
      </div>
    </section>
  )
}

export function SavedComparisonPage({ id }: { id: number }) {
  const { data: c, error, reload } = useApi<SavedComparisonDetail>(`/api/front/comparisons/${id}/`)
  if (!c || c.id !== id) return error ? <ErrorBox error={error} retry={reload} /> : <Loading label="A abrir a análise" />
  return (
    <div className="compare">
      <header className="detail-head">
        <div className="detail-crumbs">
          <a href={href.compare()}>Comparar</a> · Análise · {periodLabel(c)}
        </div>
        <h1 className="detail-title">{c.title}</h1>
        {c.description && <p className="detail-lead">{c.description}</p>}
        <div className="detail-meta">
          <span className="muted">Actualizada {ago(c.updated_at)}</span>
          <a className="ext" href={href.compare({ e: c.entities.map((e) => e.id), days: c.days, since: c.since, until: c.until })}>
            Editar esta comparação →
          </a>
        </div>
      </header>
      <CompareResults data={c.data} />
    </div>
  )
}

// Configuração -------------------------------------------------------------------------------------------------------

function EntityPicker({ ids, names, max, onAdd, onRemove }: {
  ids: number[]
  max: number
  names: ReturnType<typeof useEntityNames>
  onAdd: (id: number) => void
  onRemove: (id: number) => void
}) {
  const [q, setQ] = useState('')
  const [debounced, setDebounced] = useState('')
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const full = ids.length >= max
  useEffect(() => {
    const t = setTimeout(() => setDebounced(q.trim()), 250)
    return () => clearTimeout(t)
  }, [q])
  useEffect(() => {
    const close = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [])
  const { data, loading } = useApi<SearchResult>(
    debounced.length >= 2 && !full ? `/api/front/search/?q=${encodeURIComponent(debounced)}` : null,
  )
  const options = debounced.length >= 2 && data ? data.entities.filter((e) => !ids.includes(e.id)) : []
  const pick = (e: { id: number; name: string }) => {
    names.remember(e.id, e.name)
    onAdd(e.id)
    setQ('')
    setDebounced('')
    setOpen(false)
  }
  return (
    <div className="cmp-picker" ref={box}>
      <label className="cmp-label" htmlFor="cmp-search">Entidades <small>{ids.length}/{max}</small></label>
      <div className="cmp-chips">
        {ids.map((id, i) => (
          <span key={id} className="cmp-chip" style={ec(i)}>
            <i className="cmp-dot" />
            <a href={href.entity(id)}>{names.names[id] ?? '…'}</a>
            <button type="button" onClick={() => onRemove(id)} aria-label={`Retirar ${names.names[id] ?? id}`}>×</button>
          </span>
        ))}
        <div className="search cmp-search">
          <input id="cmp-search" type="search" value={q} disabled={full} autoComplete="off"
            placeholder={full ? `Máximo de ${max} entidades` : ids.length ? 'Juntar outra…' : 'Ex.: André Ventura'}
            onChange={(e) => { setQ(e.target.value); setOpen(true) }}
            onFocus={() => setOpen(true)}
            onKeyDown={(e) => {
              if (e.key === 'Escape') setOpen(false)
              if (e.key === 'Enter' && options[0]) { e.preventDefault(); pick(options[0]) }
            }} />
          {open && debounced.length >= 2 && (
            <div className="search-pop" role="listbox">
              {options.map((e) => (
                <button key={e.id} type="button" role="option" aria-selected={false} className="cmp-option" onClick={() => pick(e)}>
                  {e.name} <small>{ENTITY_TYPE[e.type ?? ''] ?? e.type} · {e.n} menções</small>
                </button>
              ))}
              {!options.length && <p className="cmp-none">{loading ? 'A procurar…' : 'Sem entidades com esse nome.'}</p>}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

// Resultados ---------------------------------------------------------------------------------------------------------

export function CompareResults({ data }: { data: CompareData }) {
  const ents = data.entities
  const idx = new Map(ents.map((e, i) => [e.id, i]))
  const total = ents.reduce((s, e) => s + e.n_articles, 0)
  const cols = { '--n': ents.length } as CSSProperties
  const thr = data.thresholds?.tone ?? FALLBACK_TONE
  return (
    <div className="cmp-results">
      <p className="cmp-period-line">
        {dateRange(data.period.since, data.period.until)} · {data.period.days} dias · {num(total)} menções em notícias
      </p>

      <div className="cmp-share" role="img"
        aria-label={`Quota de atenção: ${ents.map((e) => `${e.name} ${Math.round(e.share * 100)}%`).join(', ')}`}>
        {ents.map((e, i) =>
          e.share > 0 ? (
            <span key={e.id} style={{ ...ec(i), flexGrow: e.share }} title={`${e.name}: ${Math.round(e.share * 100)}%`}>
              {e.share >= 0.08 && `${Math.round(e.share * 100)}%`}
            </span>
          ) : null,
        )}
      </div>

      <div className="cmp-cols cmp-heads" style={cols}>
        {ents.map((e, i) => <EntityHead key={e.id} e={e} i={i} thr={thr} />)}
      </div>

      <section className="band" aria-labelledby="h-cmp-series">
        <Kicker n="01"><span id="h-cmp-series">Notícias por dia</span></Kicker>
        <SeriesChart entities={ents} />
      </section>

      <section className="band" aria-labelledby="h-cmp-tone">
        <Kicker n="02"><span id="h-cmp-tone">Tom das menções</span> — sentimento de cada notícia em relação à entidade</Kicker>
        <ToneRows entities={ents} thr={thr} />
      </section>

      <section className="band" aria-labelledby="h-cmp-sites">
        <Kicker n="03"><span id="h-cmp-sites">Por meio</span> — notícias e tom médio (−1 a +1)</Kicker>
        <SitesTable entities={ents} thr={thr} />
      </section>

      <section className="band" aria-labelledby="h-cmp-topics">
        <Kicker n="04"><span id="h-cmp-topics">Temas</span></Kicker>
        <SharedTopics data={data} idx={idx} />
        <h4 className="cmp-sub">Principais temas de cada um</h4>
        <div className="cmp-cols" style={cols}>
          {ents.map((e, i) => (
            <div key={e.id} className="cmp-col" style={ec(i)}>
              <h5 className="cmp-col-name"><i className="cmp-dot" /> {e.name}</h5>
              {e.topics.length ? (
                <div className="chips">
                  {e.topics.map((t) => <a key={t.id} className="chip" href={href.topic(t.id)}>{t.name} <sup>{t.n}</sup></a>)}
                </div>
              ) : <Empty>Sem temas.</Empty>}
            </div>
          ))}
        </div>
      </section>

      <section className="band" aria-labelledby="h-cmp-roles">
        <Kicker n="05"><span id="h-cmp-roles">Tipo de peça, papéis e cargos</span></Kicker>
        <div className="cmp-cols" style={cols}>
          {ents.map((e, i) => <Profile key={e.id} e={e} i={i} />)}
        </div>
      </section>

      <section className="band" aria-labelledby="h-cmp-together">
        <Kicker n="06"><span id="h-cmp-together">Juntas na mesma notícia</span></Kicker>
        <Together data={data} idx={idx} />
      </section>
    </div>
  )
}

function EntityHead({ e, i, thr }: { e: CompareEntity; i: number; thr: number }) {
  return (
    <article className="cmp-head" style={ec(i)}>
      <span className="cmp-type">{ENTITY_TYPE[e.type] ?? e.type}</span>
      <h2 className="cmp-name"><a href={href.entity(e.id)}>{e.name}</a></h2>
      {e.positions.length > 0 && <p className="cmp-pos">{e.positions.slice(0, 2).join(' · ')}</p>}
      <dl className="cmp-stats">
        <div><dt>notícias</dt><dd>{num(e.n_articles)}</dd></div>
        <div><dt>da atenção</dt><dd>{Math.round(e.share * 100)}<small>%</small></dd></div>
        <div><dt>tom médio</dt><dd><ToneValue v={e.tone_avg} thr={thr} /></dd></div>
      </dl>
      <ToneMeter v={e.tone_avg} thr={thr} />
    </article>
  )
}

/** Posição do tom médio numa escala −1…+1; a zona neutra (±limiar) fica marcada na régua. */
function ToneMeter({ v, thr }: { v: number | null; thr: number }) {
  return (
    <div className="tone-meter" role="img" aria-label={v === null ? 'Tom médio sem dados' : `Tom médio ${signed(v)} numa escala de −1 a +1`}>
      <span className="tm-neg">−</span>
      <span className="tm-track">
        <b className="tm-zone" style={{ left: `${((1 - thr) / 2) * 100}%`, width: `${thr * 100}%` }} />
        {v !== null && <i className={toneCls(v, thr)} style={{ left: `${((Math.max(-1, Math.min(1, v)) + 1) / 2) * 100}%` }} />}
      </span>
      <span className="tm-pos">+</span>
    </div>
  )
}

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null)
  const [w, setW] = useState(0)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const ro = new ResizeObserver(([entry]) => setW(Math.round(entry.contentRect.width)))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  return [ref, w] as const
}

function niceTicks(max: number, count = 4) {
  const raw = Math.max(1, max) / count
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw
  const top = Math.ceil(Math.max(1, max) / step) * step
  return Array.from({ length: Math.round(top / step) + 1 }, (_, k) => k * step)
}

function SeriesChart({ entities }: { entities: CompareEntity[] }) {
  const [ref, w] = useWidth<HTMLDivElement>()
  const [hover, setHover] = useState<number | null>(null)
  const dates = useMemo(() => {
    const all = new Set<string>()
    entities.forEach((e) => e.series.forEach((p) => all.add(p.date)))
    return [...all].sort()
  }, [entities])
  const values = useMemo(
    () => entities.map((e) => { const m = new Map(e.series.map((p) => [p.date, p.n])); return dates.map((d) => m.get(d) ?? 0) }),
    [entities, dates],
  )
  if (dates.length === 0) return <Empty>Sem série para o período.</Empty>
  const H = 240
  const pad = { l: 36, r: 14, t: 12, b: 26 }
  const pw = Math.max(1, w - pad.l - pad.r)
  const ph = H - pad.t - pad.b
  const ticks = niceTicks(Math.max(...values.flat()))
  const top = ticks[ticks.length - 1]
  const x = (i: number) => pad.l + (dates.length > 1 ? (i / (dates.length - 1)) * pw : pw / 2)
  const y = (v: number) => pad.t + ph - (v / top) * ph
  const every = Math.max(1, Math.ceil(dates.length / Math.max(2, Math.floor(pw / 70))))
  const label = (d: string) => dateShort(`${d}T12:00:00`)
  // Etiquetas a cada `every` dias; a do último dia só se não colidir com a anterior.
  const last = dates.length - 1
  const showLabel = (i: number) => (i % every === 0 && last - i >= every / 2) || i === last || (i === 0)
  const onMove = (ev: PointerEvent<SVGSVGElement>) => {
    const r = ev.currentTarget.getBoundingClientRect()
    const i = Math.round(((ev.clientX - r.left - pad.l) / pw) * (dates.length - 1))
    setHover(Math.max(0, Math.min(dates.length - 1, i)))
  }
  return (
    <div className="cmp-chart">
      <div className="cmp-legend">
        {entities.map((e, i) => (
          <span key={e.id} style={ec(i)}>
            <svg width="26" height="10" aria-hidden><line x1="0" y1="5" x2="26" y2="5" className="cmp-line" strokeDasharray={DASH[i]} /></svg>
            {e.name}
          </span>
        ))}
      </div>
      <div className="cmp-plot" ref={ref}>
        {w > 0 && (
          <svg width={w} height={H} role="img" onPointerMove={onMove} onPointerLeave={() => setHover(null)}
            aria-label={`Notícias por dia de ${label(dates[0])} a ${label(dates[dates.length - 1])}: ${entities.map((e) => `${e.name} ${e.n_articles}`).join(', ')}`}>
            {ticks.map((t) => (
              <g key={t} className="cmp-grid">
                <line x1={pad.l} x2={pad.l + pw} y1={y(t)} y2={y(t)} />
                <text x={pad.l - 6} y={y(t)} dy="0.32em" textAnchor="end">{t}</text>
              </g>
            ))}
            {dates.map((d, i) => showLabel(i) ? (
              <text key={d} className="cmp-xlabel" x={x(i)} y={H - 8} textAnchor="middle">{label(d)}</text>
            ) : null)}
            <line className="cmp-axis" x1={pad.l} x2={pad.l + pw} y1={pad.t + ph} y2={pad.t + ph} />
            {values.map((vs, k) => (
              <path key={entities[k].id} style={ec(k)} className="cmp-line" strokeDasharray={DASH[k]}
                d={vs.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join('')} />
            ))}
            {hover !== null && (
              <g>
                <line className="cmp-hover" x1={x(hover)} x2={x(hover)} y1={pad.t} y2={pad.t + ph} />
                {values.map((vs, k) => <circle key={k} style={ec(k)} className="cmp-pt" cx={x(hover)} cy={y(vs[hover])} r={3.5} />)}
              </g>
            )}
          </svg>
        )}
        {hover !== null && (
          <div className={`cmp-tip ${x(hover) > w / 2 ? 'left' : ''}`} style={{ left: x(hover) }} aria-hidden>
            <strong>{new Date(`${dates[hover]}T12:00:00`).toLocaleDateString('pt-PT', { weekday: 'short', day: 'numeric', month: 'short' })}</strong>
            {entities
              .map((e, k) => ({ e, k, v: values[k][hover] }))
              .sort((a, b) => b.v - a.v)
              .map(({ e, k, v }) => (
                <span key={e.id} style={ec(k)}><i className="cmp-dot" /> {e.name} <b>{v}</b></span>
              ))}
          </div>
        )}
      </div>
    </div>
  )
}

function ToneRows({ entities, thr }: { entities: CompareEntity[]; thr: number }) {
  return (
    <table className="cmp-tone">
      <thead>
        <tr><th>Entidade</th><th><span className="sr-only">Distribuição</span></th>{TONES.map((t) => <th key={t.key} className="num">{t.label}</th>)}<th className="num">Média</th></tr>
      </thead>
      <tbody>
        {entities.map((e, i) => {
          const n = TONES.reduce((s, t) => s + (e.sentiment[t.key] ?? 0), 0)
          return (
            <tr key={e.id} style={ec(i)}>
              <th scope="row"><i className="cmp-dot" /> {e.name}</th>
              <td className="bar"><StackBar height={12} parts={TONES.map((t) => ({ key: t.key, value: e.sentiment[t.key] ?? 0, label: t.label }))} /></td>
              {TONES.map((t) => (
                <td key={t.key} className="num">
                  {n ? Math.round((100 * (e.sentiment[t.key] ?? 0)) / n) : 0}%<small>{e.sentiment[t.key] ?? 0}</small>
                </td>
              ))}
              <td className="num"><ToneValue v={e.tone_avg} thr={thr} /></td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

function SitesTable({ entities, thr }: { entities: CompareEntity[]; thr: number }) {
  // Só os meios activos no backoffice (todos, mesmo sem notícias, para se ver a ausência); antes de os ter, os do payload.
  const active = useSites()
  const present = [...new Set(entities.flatMap((e) => Object.keys(e.sites)))]
  const sites = active ? active.map((s) => s.slug) : sortSites(present, (s) => s)
  if (!sites.length) return <Empty>Sem notícias no período.</Empty>
  const max = Math.max(1, ...entities.flatMap((e) => Object.values(e.sites).map((s) => s.n)))
  return (
    <div className="cmp-scroll">
      <table className="cmp-table">
        <thead>
          <tr>
            <th>Meio</th>
            {entities.map((e, i) => <th key={e.id} style={ec(i)} className="cmp-th-ent"><i className="cmp-dot" /> {e.name}</th>)}
          </tr>
        </thead>
        <tbody>
          {sites.map((s) => (
            <tr key={s}>
              <th scope="row"><SiteTag site={s} /></th>
              {entities.map((e, i) => {
                const c = e.sites[s]
                return (
                  <td key={e.id} style={ec(i)}>
                    {c && c.n > 0 ? (
                      <div className="cmp-cell" title={`${e.name} · ${c.n} notícias · positivo ${c.positivo ?? 0}, neutro ${c.neutro ?? 0}, negativo ${c.negativo ?? 0}`}>
                        <span className="cmp-cell-n">{c.n}</span>
                        <span className="cmp-cell-bar"><i style={{ width: `${(100 * c.n) / max}%` }} /></span>
                        <span className="cmp-cell-tone"><ToneValue v={c.tone_avg} thr={thr} /></span>
                      </div>
                    ) : <span className="muted">—</span>}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function SharedTopics({ data, idx }: { data: CompareData; idx: Map<number, number> }) {
  if (!data.shared_topics.length) return <Empty>Sem temas em comum no período.</Empty>
  const ents = data.entities
  const max = Math.max(1, ...data.shared_topics.flatMap((t) => Object.values(t.by_entity)))
  return (
    <div className="cmp-scroll">
      <table className="cmp-table cmp-topics">
        <thead>
          <tr>
            <th>Em comum</th>
            {ents.map((e) => <th key={e.id} style={ec(idx.get(e.id) ?? 0)} className="cmp-th-ent"><i className="cmp-dot" /> {e.name}</th>)}
          </tr>
        </thead>
        <tbody>
          {data.shared_topics.map((t) => (
            <tr key={t.id}>
              <th scope="row"><a href={href.topic(t.id)}>{t.name}</a></th>
              {ents.map((e) => {
                const n = t.by_entity[String(e.id)] ?? 0
                return (
                  <td key={e.id} style={ec(idx.get(e.id) ?? 0)}>
                    <div className="cmp-cell">
                      <span className="cmp-cell-n">{n || '—'}</span>
                      <span className="cmp-cell-bar"><i style={{ width: `${(100 * n) / max}%` }} /></span>
                    </div>
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Profile({ e, i }: { e: CompareEntity; i: number }) {
  const pieces = Object.entries(e.piece_types).sort((a, b) => b[1] - a[1])
  const roles = Object.entries(e.roles).sort((a, b) => b[1] - a[1])
  const top = pieces[0]?.[1] || 1
  return (
    <div className="cmp-col" style={ec(i)}>
      <h5 className="cmp-col-name"><i className="cmp-dot" /> {e.name}</h5>
      <h6 className="cmp-mini">Tipo de peça</h6>
      {pieces.length ? (
        <ul className="piece-list cmp-pieces">
          {pieces.map(([k, v]) => (
            <li key={k}>
              <span>{PIECE[k] ?? k}</span>
              <span className="piece-bar"><span style={{ width: `${(100 * v) / top}%` }} /></span>
              <span className="mono">{v}</span>
            </li>
          ))}
        </ul>
      ) : <Empty>Sem dados.</Empty>}
      {roles.length > 0 && (
        <>
          <h6 className="cmp-mini">Papéis</h6>
          <ul className="kv">{roles.map(([k, v]) => <li key={k}><span>{k}</span><span className="mono">{v}</span></li>)}</ul>
        </>
      )}
      {e.positions.length > 0 && (
        <>
          <h6 className="cmp-mini">Cargos citados</h6>
          <p className="cmp-positions">{e.positions.join(' · ')}</p>
        </>
      )}
    </div>
  )
}

function Together({ data, idx }: { data: CompareData; idx: Map<number, number> }) {
  const byId = new Map(data.entities.map((e) => [e.id, e]))
  const pairs = [...data.pairs].sort((a, b) => b.n - a.n)
  const max = Math.max(1, ...pairs.map((p) => p.n))
  return (
    <div className="cmp-together">
      <div>
        <h4 className="cmp-sub">Pares</h4>
        {pairs.length ? (
          <ul className="cmp-pairs">
            {pairs.map((p) => {
              const a = byId.get(p.a)
              const b = byId.get(p.b)
              if (!a || !b) return null
              return (
                <li key={`${p.a}-${p.b}`}>
                  <span className="cmp-pair-names">
                    <span style={ec(idx.get(a.id) ?? 0)}><i className="cmp-dot" /> {a.name}</span>
                    <span className="muted"> + </span>
                    <span style={ec(idx.get(b.id) ?? 0)}><i className="cmp-dot" /> {b.name}</span>
                  </span>
                  <span className="piece-bar"><span style={{ width: `${(100 * p.n) / max}%` }} /></span>
                  <span className="mono">{p.n}</span>
                </li>
              )
            })}
          </ul>
        ) : <Empty>Nunca aparecem juntas no período.</Empty>}
      </div>
      <div>
        <h4 className="cmp-sub">Notícias mais recentes com mais de uma</h4>
        {data.together.length ? (
          <ul className="article-list">
            {data.together.map((a) => (
              <ArticleRow key={a.id} a={a} extra={
                <div className="chips">
                  {(a.entities ?? []).filter((x) => idx.has(x.id)).map((x) => (
                    <span key={x.id} className="cmp-chip cmp-chip-sm" style={ec(idx.get(x.id) ?? 0)}><i className="cmp-dot" /> {x.name}</span>
                  ))}
                </div>
              } />
            ))}
          </ul>
        ) : <Empty>Sem notícias em comum.</Empty>}
      </div>
    </div>
  )
}
