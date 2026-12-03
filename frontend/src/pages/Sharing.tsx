// Notícias iguais entre meios (#/iguais?days=30): % de notícias partilhadas por meio, matriz meio × meio e grupos.
import type { CSSProperties } from 'react'
import { useApi } from '../api'
import { parsePeriod, PeriodPicker } from '../components/PeriodPicker'
import { Empty, ErrorBox, Kicker, Loading, SiteTag, StackBar } from '../components/ui'
import { ago, dateRange, dateTime, num, ORIGIN, pctLabel } from '../format'
import { compareQuery, href, replaceRoute, type PeriodQuery } from '../router'
import { siteName, sortSites } from '../sites'
import type { SharingData } from '../types'

// Só até à 1.ª resposta: o período por omissão e o máximo são parâmetros do backend (compare.default_days/max_days).
const FALLBACK_DAYS = 30

export default function Sharing({ params }: { params: URLSearchParams }) {
  const p = parsePeriod(params, FALLBACK_DAYS)
  const res = useApi<SharingData>(`/api/front/sharing/?${compareQuery(p)}`)
  const set = (next: PeriodQuery) => replaceRoute(href.sharing(next))
  const d = res.data
  return (
    <div className="compare sharing">
      <header className="detail-head">
        <div className="detail-crumbs">Iguais</div>
        <h1 className="detail-title">Notícias iguais entre meios</h1>
        <p className="detail-lead">
          Que parte do que cada meio publica saiu, com o mesmo texto, noutro meio, quem publica primeiro e quem
          replica.
        </p>
      </header>

      <section className="cmp-config cmp-config-solo" aria-label="Período">
        <PeriodPicker value={p} onChange={set} maxDays={d?.limits?.max_days} />
      </section>

      {res.error && !res.loading ? (
        <ErrorBox error={res.error} retry={res.reload} />
      ) : !d ? (
        <Loading label="A comparar textos" />
      ) : (
        <div className={res.loading ? 'cmp-stale' : ''} aria-busy={res.loading}>
          <SharingResults d={d} />
        </div>
      )}
    </div>
  )
}

function SharingResults({ d }: { d: SharingData }) {
  const t = d.totals
  const sites = sortSites(d.sites, (s) => s.site)
  const origins = Object.entries(t.by_origin).sort((a, b) => b[1] - a[1])
  return (
    <>
      <p className="cmp-period-line">
        {dateRange(d.period.since, d.period.until)} · {d.period.days} dias · {num(t.n_articles)} notícias em {sites.length} meios
      </p>

      <div className="stat-row">
        <div className="stat stat-hot"><span className="stat-n">{pctLabel(t.pct_shared, 1)}</span><span>das notícias têm uma igual noutro meio</span></div>
        <div className="stat"><span className="stat-n">{num(t.n_shared)}</span><span>notícias iguais, de {num(t.n_articles)}</span></div>
        <div className="stat"><span className="stat-n">{num(t.n_clusters)}</span><span>grupos (a mesma notícia em vários meios)</span></div>
        <div className="stat stat-wide">
          <span>Origem dos grupos</span>
          {origins.length ? (
            <>
              <StackBar height={12} parts={origins.map(([k, v]) => ({ key: `orig-${k}`, value: v, label: ORIGIN[k] ?? k }))} />
              <small className="shr-origins">
                {origins.map(([k, v]) => <span key={k}><i className={`seg-orig-${k}`} /> {ORIGIN[k] ?? k} {num(v)}</span>)}
              </small>
            </>
          ) : <small>—</small>}
        </div>
      </div>
      <p className="footnote">
        Duas notícias são "iguais" quando os textos coincidem em pelo menos {pctLabel(d.threshold)} (MinHash, uma
        estimativa da semelhança de Jaccard entre os textos). Cada grupo tem um original, a 1.ª publicação, e a
        igualdade de cada réplica é medida contra ele. Só contam grupos com mais de um meio dentro do período.
      </p>

      <section className="band" aria-labelledby="h-shr-sites">
        <Kicker n="01"><span id="h-shr-sites">Por meio</span> — % das notícias do meio que saíram iguais noutro</Kicker>
        <SitesShare sites={sites} />
      </section>

      <section className="band" aria-labelledby="h-shr-matrix">
        <Kicker n="02"><span id="h-shr-matrix">Meio × meio</span> — lê-se por linha</Kicker>
        <Matrix d={d} order={sites.map((s) => s.site)} />
      </section>

      <section className="band" aria-labelledby="h-shr-groups">
        <Kicker n="03"><span id="h-shr-groups">Grupos mais recentes</span></Kicker>
        <Groups d={d} />
      </section>
    </>
  )
}

function SitesShare({ sites }: { sites: SharingData['sites'] }) {
  if (!sites.length) return <Empty>Sem meios activos.</Empty>
  return (
    <div className="cmp-scroll">
      <table className="cmp-table shr-sites">
        <thead>
          <tr>
            <th>Meio</th>
            <th>Notícias iguais</th>
            <th className="num">Notícias</th>
            <th>Original <span className="muted">vs</span> réplica</th>
          </tr>
        </thead>
        <tbody>
          {sites.map((s) => (
            <tr key={s.site}>
              <th scope="row"><SiteTag site={s.site} /> <span className="shr-name">{s.name}</span></th>
              <td>
                <div className="shr-bar" title={`${s.n_shared} de ${s.n_articles}`}>
                  <span className="cmp-cell-bar"><i style={{ width: `${(s.pct_shared ?? 0) * 100}%`, background: `var(--${s.site}, var(--ink))` }} /></span>
                  <b>{pctLabel(s.pct_shared, 1)}</b>
                </div>
              </td>
              <td className="num mono">{num(s.n_shared)} <span className="muted">/ {num(s.n_articles)}</span></td>
              <td>
                {s.n_original + s.n_replica > 0 ? (
                  <div className="shr-or">
                    <StackBar height={10} parts={[
                      { key: 'orig', value: s.n_original, label: 'Original (publicou primeiro)' },
                      { key: 'rep', value: s.n_replica, label: 'Réplica' },
                    ]} />
                    <small className="mono">{num(s.n_original)} · {num(s.n_replica)}</small>
                  </div>
                ) : <span className="muted">—</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="footnote">
        <i className="shr-key seg-orig" /> original: o meio publicou primeiro · <i className="shr-key seg-rep" /> réplica:
        publicou depois de outro meio.
      </p>
    </div>
  )
}

function Matrix({ d, order }: { d: SharingData; order: string[] }) {
  const cell = new Map(d.matrix.map((m) => [`${m.from}>${m.to}`, m]))
  const max = Math.max(0.0001, ...d.matrix.map((m) => m.pct ?? 0))
  const top = [...d.matrix].sort((a, b) => (b.pct ?? 0) - (a.pct ?? 0))[0]
  if (order.length < 2) return <Empty>São precisos pelo menos dois meios activos.</Empty>
  return (
    <>
      <div className="cmp-scroll">
        <table className="shr-matrix">
          <thead>
            <tr>
              <th scope="col"><span className="muted">de ↓ · também em →</span></th>
              {order.map((s) => <th key={s} scope="col"><SiteTag site={s} /></th>)}
            </tr>
          </thead>
          <tbody>
            {order.map((a) => (
              <tr key={a}>
                <th scope="row"><SiteTag site={a} /></th>
                {order.map((b) => {
                  if (a === b) return <td key={b} className="diag" aria-label="—" />
                  const m = cell.get(`${a}>${b}`)
                  const v = m?.pct ?? null
                  const k = v === null ? 0 : v / max
                  return (
                    <td key={b} className={k > 0.6 ? 'dark' : ''} style={{ '--k': k } as CSSProperties}
                      title={m ? `${m.n} notícias de ${siteName(a)} também saíram em ${siteName(b)} (${pctLabel(v, 1)}); igualdade média ${pctLabel(m.similarity_avg)}` : ''}>
                      <b>{v === null ? '—' : pctLabel(v, v < 0.1 ? 1 : 0)}</b>
                      {m?.similarity_avg != null && <small>≈{pctLabel(m.similarity_avg)}</small>}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="shr-legend">
        <span className="shr-scale"><i /> 0% <b /> {pctLabel(max, 0)}</span>
        <span>
          Cada linha é um meio: a célula diz que parte das suas notícias também saiu, quase igual, no meio da coluna
          (por isso a matriz não é simétrica).
          {top?.pct ? ` Ex.: ${pctLabel(top.pct, 1)} das notícias de ${siteName(top.from)} também saíram em ${siteName(top.to)}.` : ''}
          {' '}Em pequeno, a igualdade média dos textos; entre duas réplicas é uma aproximação.
        </span>
      </div>
    </>
  )
}

function Groups({ d }: { d: SharingData }) {
  if (!d.clusters.length) return <Empty>Sem notícias iguais entre meios neste período.</Empty>
  return (
    <div className="shr-groups">
      {d.clusters.map((c) => {
        const first = c.members[0]
        return (
          <article key={c.id} className="shr-group">
            <header className="shr-group-head">
              <span className={`chip shr-origin shr-origin-${c.origin}`}>{ORIGIN[c.origin] ?? c.origin}</span>
              <span className="muted small">{new Set(c.members.map((m) => m.site)).size} meios · {first && ago(first.published_at)}</span>
            </header>
            <ul className="shr-members">
              {c.members.map((m) => (
                <li key={m.article}>
                  <SiteTag site={m.site} />
                  <span className="shr-title">
                    <a href={href.article(m.article)}>{m.title}</a>{' '}
                    <a className="shr-ext" href={m.url} target="_blank" rel="noreferrer" aria-label={`Abrir em ${siteName(m.site)}`}>↗</a>
                  </span>
                  <time className="mono muted" dateTime={m.published_at}>{dateTime(m.published_at)}</time>
                  {m.is_original
                    ? <span className="shr-tag shr-tag-orig">original</span>
                    : <span className="shr-tag" title="Igualdade do texto com o original">{pctLabel(m.similarity)} igual</span>}
                </li>
              ))}
            </ul>
          </article>
        )
      })}
    </div>
  )
}
