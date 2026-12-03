export type Tone = 'positivo' | 'neutro' | 'negativo'

export type TopicRef = { id: number; name: string; weight?: number }
export type EntityRef = { id: number; name: string; type?: string; sentiment?: string }

export type Card = {
  id: number
  title: string
  site: string
  site_name: string
  url: string
  published_at: string
  section: string
  piece_type: string
  summary: string
  analysed: boolean
  tone: Tone | null
  tone_avg: number | null
  ai_score: number | null
  ai: boolean | null
  topics: TopicRef[]
  version_count: number
  cluster: { id: number; size: number; is_original: boolean } | null
  entities?: EntityRef[]
}

export type StoryOther = Pick<Card, 'id' | 'title' | 'site' | 'site_name' | 'published_at' | 'url' | 'tone' | 'ai'>

export type Story = {
  score: number
  lead: Card
  others: StoryOther[]
  n_articles: number
  sites: string[]
  shared_entities: EntityRef[]
  on_homepage: boolean
}

export type HotTopic = {
  id: number
  name: string
  kind: string
  parent: { id: number; name: string } | null
  temperature: number
  hot: boolean
  n_articles: number
  n_articles_now: number
  sites: string[]
  history: { at: string; value: number }[]
  articles: Card[]
}

export type TrendingEntity = {
  id: number
  name: string
  type: string
  n_articles: number
  n_sites: number
  sites: string[]
  prev_articles: number
  delta: number
  sentiment: Record<Tone, number>
}

export type Bucket = {
  n: number
  analysed: number
  tone: Partial<Record<Tone | 'sem_entidades', number>>
  ai: Partial<Record<'com_ia' | 'sem_ia' | 'sem_dados', number>>
  piece_type: Record<string, number>
}

export type Overview = {
  generated_at: string
  window_h: number
  totals: {
    articles_window: number
    sites_window: number
    articles_total: number
    analysed_total: number
    entities_total: number
    topics_active: number
    versions_window: number
  }
  stories: Story[]
  hot_topics: HotTopic[]
  entities: TrendingEntity[]
  places: TrendingEntity[]
  latest_by_site: { site: string; name: string; articles: Card[] }[]
  stats: {
    total: Bucket
    by_site: Record<string, Bucket>
    daily: { date: string; total: number; by_site: Record<string, number> }[]
    thresholds: { tone: number; ai: number }
  }
}

export type Related = Card & { similarity: number; shared_entities: EntityRef[] }

export type ArticleDetail = Omit<Card, 'entities'> & {
  lead: string
  authors: (string | { name?: string })[]
  text: string
  word_count: number
  analysis: {
    id: number
    model: string
    prompt_version: string
    version_number: number
    piece_type_reasoning: string
    ai_indicator: { score?: number; signals?: string[] } | null
  } | null
  entities: {
    id: number
    name: string
    type: string
    name_in_text: string
    roles: string[]
    position: string
    sentiment: string
    sentiment_score: number | null
    evidence: string
    is_location: boolean
    mentions_in_text?: number
  }[]
  // Texto partido em parágrafos e troços marcados: `e` = índice em `entities`, `s` = índices em `sources`.
  text_marks?: { t: string; e: number | null; s: number[] }[][]
  topics_full: { id: number; name: string; weight: number; parent: string | null; edition: string | null; temperature: number }[]
  sources: { type: string; name: string; partial_attribute: string; excerpt: string; entity_id: number | null; located?: boolean }[]
  versions: { number: number; created_at: string; change_ratio: number; word_count: number }[]
  duplicates: (Card & { similarity: number; is_original: boolean })[]
  related: { same_topic: Related[]; other_topics: Related[] }
}

export type Counted = { id: number; name: string; type?: string; n: number }

export type EntityDetail = {
  id: number
  name: string
  type: string
  status: string
  is_public: boolean | null
  external_id: string
  description: string
  merged_into: number | null
  aliases: string[]
  n_articles: number
  sites: Record<string, number>
  sentiment: Record<Tone, number>
  roles: Record<string, number>
  positions: string[]
  series: { date: string; n: number }[]
  co_entities: Counted[]
  topics: Counted[]
  articles: (Card & { entity_sentiment: string | null })[]
}

export type TopicDetail = {
  id: number
  name: string
  kind: string
  status: string
  description: string
  recurrence: string
  temperature: number
  hot: boolean
  path: { id: number; name: string }[]
  children: { id: number; name: string; temperature: number }[]
  editions: { id: number; label: string; temperature: number }[]
  n_articles: number
  sites: Record<string, number>
  history: { at: string; value: number; articles: number; sites: number }[]
  series: { date: string; n: number }[]
  entities: Counted[]
  articles: Card[]
}

/** Meio activo no backoffice; `listed` = mais de front.site_min_articles notícias (entra nas listas da homepage). */
export type ApiSite = { slug: string; name: string; n_articles: number; listed: boolean }

export type Page<T> = { count: number; next: string | null; previous: string | null; results: T[] }

export type SearchResult = {
  entities: Counted[]
  topics: { id: number; name: string; temperature: number }[]
  articles: Card[]
}

// Comparar entidades (/api/front/compare/, /api/front/comparisons/) ------------------------------------------

export type ComparePeriod = { since: string; until: string; days: number }

export type CompareSite = { n: number; tone_avg: number | null } & Partial<Record<Tone, number>>

export type CompareEntity = {
  id: number
  name: string
  type: string
  n_articles: number
  /** n_articles ÷ soma dos n_articles das entidades comparadas (quota de atenção). */
  share: number
  sentiment: Record<Tone, number>
  /** −1..1; null sem dados. */
  tone_avg: number | null
  sites: Record<string, CompareSite>
  /** Um ponto por dia do período (mesmo com 0). */
  series: { date: string; n: number }[]
  piece_types: Record<string, number>
  roles: Record<string, number>
  positions: string[]
  topics: Counted[]
}

export type CompareLimits = { min_entities: number; max_entities: number; max_days: number; default_days: number }

export type CompareData = {
  period: ComparePeriod
  limits: CompareLimits
  thresholds: { tone: number }
  entities: CompareEntity[]
  pairs: { a: number; b: number; n: number }[]
  /** by_entity indexado pelo id da entidade (como string, chave JSON). */
  shared_topics: { id: number; name: string; by_entity: Record<string, number> }[]
  together: Card[]
}

export type SavedComparison = {
  id: number
  title: string
  description: string
  entities: { id: number; name: string; type: string }[]
  days: number | null
  since: string | null
  until: string | null
  updated_at: string
}

export type SavedComparisonList = { limits: CompareLimits; results: SavedComparison[] }

export type SavedComparisonDetail = SavedComparison & { data: CompareData }

// Notícias iguais entre meios (/api/front/sharing/) ----------------------------------------------------------------

export type SharingSite = {
  site: string
  name: string
  n_articles: number
  n_shared: number
  pct_shared: number | null
  n_original: number
  n_replica: number
}

export type SharingMember = {
  article: number
  site: string
  title: string
  url: string
  published_at: string
  is_original: boolean
  /** Similaridade com o original (0..1). */
  similarity: number
}

export type SharingData = {
  period: ComparePeriod
  /** Limiar MinHash a partir do qual duas notícias são "a mesma". */
  threshold: number
  /** Ainda não enviado pelo backend; se vier, limita os presets de período. */
  limits?: Pick<CompareLimits, 'max_days' | 'default_days'>
  totals: { n_articles: number; n_shared: number; pct_shared: number | null; n_clusters: number; by_origin: Record<string, number> }
  sites: SharingSite[]
  /** A → B: pct = notícias de A que também saíram em B ÷ notícias de A (assimétrica). */
  matrix: { from: string; to: string; n: number; pct: number | null; similarity_avg: number | null }[]
  clusters: { id: number; origin: string; members: SharingMember[] }[]
}
