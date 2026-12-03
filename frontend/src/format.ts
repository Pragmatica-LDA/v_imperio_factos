const rtf = new Intl.RelativeTimeFormat('pt-PT', { numeric: 'auto' })

export function ago(iso: string | null | undefined): string {
  if (!iso) return ''
  const s = (new Date(iso).getTime() - Date.now()) / 1000
  const abs = Math.abs(s)
  if (abs < 60) return 'agora'
  if (abs < 3600) return rtf.format(Math.round(s / 60), 'minute')
  if (abs < 86400) return rtf.format(Math.round(s / 3600), 'hour')
  if (abs < 86400 * 7) return rtf.format(Math.round(s / 86400), 'day')
  return dateShort(iso)
}

export const dateShort = (iso: string) =>
  new Date(iso).toLocaleDateString('pt-PT', { day: 'numeric', month: 'short' })

export const dateTime = (iso: string) =>
  new Date(iso).toLocaleString('pt-PT', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })

export const dateLong = (d = new Date()) =>
  d.toLocaleDateString('pt-PT', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })

export const num = (n: number) => n.toLocaleString('pt-PT')

/** Valor com sinal e 2 casas (tom médio −1..1): "+0,21", "−0,21", "—" sem dados. */
export const signed = (v: number | null | undefined, digits = 2) =>
  v === null || v === undefined
    ? '—'
    : `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toLocaleString('pt-PT', { minimumFractionDigits: digits, maximumFractionDigits: digits })}`

/** "4 nov – 3 dez 2026" a partir de datas AAAA-MM-DD. */
export const dateRange = (since: string, until: string) => {
  const a = new Date(`${since}T12:00:00`)
  const b = new Date(`${until}T12:00:00`)
  const sameYear = a.getFullYear() === b.getFullYear()
  const f = (d: Date, y: boolean) =>
    d.toLocaleDateString('pt-PT', { day: 'numeric', month: 'short', ...(y ? { year: 'numeric' } : {}) })
  return `${f(a, !sameYear)} – ${f(b, true)}`
}

export const pct = (a: number, b: number) => (b ? Math.round((100 * a) / b) : 0)

// Rótulos curtos dos meios e a ordem editorial (cabeçalho, filtros, tabelas). Quais aparecem vem da API
// (/api/front/sites/, meios activos no backoffice; ver sites.ts) e o nome oficial também; `name` é só fallback.
// Um meio novo ganha aqui o rótulo e em styles.css a cor (--<slug>, .site-<slug>); sem isso aparece no fim.
export const SITES: Record<string, { short: string; name: string }> = {
  jn: { short: 'JN', name: 'Jornal de Notícias' },
  publico: { short: 'PÚB', name: 'Público' },
  observador: { short: 'OBS', name: 'Observador' },
  expresso: { short: 'EXP', name: 'Expresso' },
  sol: { short: 'SOL', name: 'SOL' },
  paginaum: { short: 'P1', name: 'Página UM' },
}

export const SITE_ORDER = Object.keys(SITES)

export const siteShort = (slug: string) => SITES[slug]?.short ?? slug.slice(0, 3).toUpperCase()

export const PIECE: Record<string, string> = {
  noticia: 'Notícia',
  opiniao: 'Opinião',
  analise: 'Análise',
  entrevista: 'Entrevista',
  reportagem: 'Reportagem',
  editorial: 'Editorial',
  outro: 'Outro',
  desconhecido: 'Sem análise',
}

export const ENTITY_TYPE: Record<string, string> = {
  pessoa: 'Pessoa',
  organizacao: 'Organização',
  partido: 'Partido',
  governo: 'Governo',
  instituicao: 'Instituição',
  empresa: 'Empresa',
  meio: 'Meio',
  local: 'Local',
  outro: 'Outro',
}

// Papel que dá a cor à marcação da entidade no texto (o primeiro desta lista que a entidade tiver).
export const ROLE_PRIORITY = ['acusado', 'visado', 'vitima', 'fonte', 'citado', 'entrevistado', 'autor_opiniao', 'mencionado']
export const ROLE_LABEL: Record<string, string> = {
  acusado: 'acusado', visado: 'visado', vitima: 'vítima', fonte: 'fonte', citado: 'citado',
  entrevistado: 'entrevistado', autor_opiniao: 'autor de opinião', mencionado: 'mencionado',
}
export const mainRole = (roles: string[]) => ROLE_PRIORITY.find((r) => roles.includes(r)) ?? 'mencionado'

export const SOURCE_TYPE: Record<string, string> = {
  anonima: 'Anónima',
  oficial: 'Oficial',
  documento: 'Documento',
  agencia: 'Agência',
  redes_sociais: 'Redes sociais',
  especialista: 'Especialista',
  outro_meio: 'Outro meio',
  testemunha: 'Testemunha',
  outro: 'Outro',
}

/** Origem de um grupo de notícias iguais (duplicates.Cluster.origin). */
export const ORIGIN: Record<string, string> = {
  lusa: 'Lusa',
  agencia: 'Outra agência',
  press_release: 'Comunicado',
  desconhecida: 'Desconhecida',
}

/** Fracção 0..1 em percentagem legível ("11,7%"); "—" sem dados. */
export const pctLabel = (v: number | null | undefined, digits = 0) =>
  v === null || v === undefined
    ? '—'
    : `${(v * 100).toLocaleString('pt-PT', { minimumFractionDigits: digits, maximumFractionDigits: digits })}%`
