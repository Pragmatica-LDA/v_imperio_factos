// Router mínimo por hash (#/noticia/12, #/arquivo?q=…). Sem dependências.
import { useEffect, useState } from 'react'

export type Route =
  | { name: 'home' }
  | { name: 'article'; id: number }
  | { name: 'entity'; id: number }
  | { name: 'topic'; id: number }
  | { name: 'archive'; params: URLSearchParams }
  | { name: 'compare'; params: URLSearchParams }
  | { name: 'comparison'; id: number }
  | { name: 'sharing'; params: URLSearchParams }

export function parse(hash: string): Route {
  const [path, query = ''] = hash.replace(/^#/, '').split('?')
  const parts = path.split('/').filter(Boolean)
  const id = Number(parts[1])
  switch (parts[0]) {
    case 'noticia':
      return { name: 'article', id }
    case 'entidade':
      return { name: 'entity', id }
    case 'tema':
      return { name: 'topic', id }
    case 'comparar':
      return parts[1] ? { name: 'comparison', id } : { name: 'compare', params: new URLSearchParams(query) }
    case 'iguais':
      return { name: 'sharing', params: new URLSearchParams(query) }
    case 'arquivo':
      return { name: 'archive', params: new URLSearchParams(query) }
    default:
      return { name: 'home' }
  }
}

/** Período: últimos `days` dias, ou datas since/until (AAAA-MM-DD), que têm prioridade. */
export type PeriodQuery = { days?: number | null; since?: string | null; until?: string | null }

/** Configuração de uma comparação: entidades + período. */
export type CompareQuery = PeriodQuery & { e: number[] }

export function compareQuery(c: CompareQuery | PeriodQuery): string {
  const q = new URLSearchParams()
  if ('e' in c && c.e.length) q.set('e', c.e.join(','))
  if (c.since && c.until) {
    q.set('since', c.since)
    q.set('until', c.until)
  } else if (c.days) q.set('days', String(c.days))
  return q.toString().replace(/%2C/g, ',')
}

export const href = {
  home: () => '#/',
  article: (id: number) => `#/noticia/${id}`,
  entity: (id: number) => `#/entidade/${id}`,
  topic: (id: number) => `#/tema/${id}`,
  archive: (p: Record<string, string | number | undefined> = {}) => {
    const q = new URLSearchParams()
    for (const [k, v] of Object.entries(p)) if (v !== undefined && v !== '') q.set(k, String(v))
    const s = q.toString()
    return `#/arquivo${s ? `?${s}` : ''}`
  },
  compare: (c: CompareQuery = { e: [] }) => {
    const s = compareQuery(c)
    return `#/comparar${s ? `?${s}` : ''}`
  },
  comparison: (id: number) => `#/comparar/${id}`,
  sharing: (p: PeriodQuery = {}) => {
    const s = compareQuery(p)
    return `#/iguais${s ? `?${s}` : ''}`
  },
}

const SILENT = 'factos:route'

/** Troca o hash sem entrada no histórico nem scroll (estado de um ecrã no URL, ex.: selecção do Comparar). */
export function replaceRoute(hash: string) {
  if (hash === window.location.hash) return
  window.history.replaceState(null, '', hash)
  window.dispatchEvent(new Event(SILENT))
}

export function useRoute(): Route {
  const [route, setRoute] = useState(() => parse(window.location.hash))
  useEffect(() => {
    const on = () => {
      setRoute(parse(window.location.hash))
      window.scrollTo({ top: 0 })
    }
    const silent = () => setRoute(parse(window.location.hash))
    window.addEventListener('hashchange', on)
    window.addEventListener(SILENT, silent)
    return () => {
      window.removeEventListener('hashchange', on)
      window.removeEventListener(SILENT, silent)
    }
  }, [])
  return route
}
