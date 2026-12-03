// Meios activos no backoffice (/api/front/sites/), carregados uma vez e partilhados por todo o front-office.
import { useEffect, useState } from 'react'
import { apiGet } from './api'
import { SITE_ORDER, SITES } from './format'
import type { ApiSite } from './types'

let cache: ApiSite[] | null = null
let pending: Promise<ApiSite[]> | null = null

function load(): Promise<ApiSite[]> {
  pending ??= apiGet<ApiSite[]>('/api/front/sites/')
    .then((rows) => (cache = sortSites(rows, (s) => s.slug)))
    .catch((e) => {
      pending = null // tenta de novo na próxima montagem
      throw e
    })
  return pending
}

/** Ordena pela ordem editorial de SITE_ORDER; meios desconhecidos no fim, por ordem alfabética. */
export function sortSites<T>(items: T[], slug: (t: T) => string): T[] {
  const rank = (s: string) => {
    const i = SITE_ORDER.indexOf(s)
    return i === -1 ? SITE_ORDER.length : i
  }
  return [...items].sort((a, b) => rank(slug(a)) - rank(slug(b)) || slug(a).localeCompare(slug(b)))
}

/** Meios activos (null enquanto carrega ou se falhar). */
export function useSites(): ApiSite[] | null {
  const [sites, setSites] = useState(cache)
  useEffect(() => {
    if (cache) return
    let alive = true
    load().then((s) => alive && setSites(s), () => {})
    return () => {
      alive = false
    }
  }, [])
  return sites
}

/** Nome oficial do meio: o da API, se já carregado; senão o de fallback em format.ts. */
export const siteName = (slug: string) => cache?.find((s) => s.slug === slug)?.name ?? SITES[slug]?.name ?? slug
