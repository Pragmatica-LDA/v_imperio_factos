// Cliente da API do front-office (/api/front/…). Público: sem login.
import { useCallback, useEffect, useState } from 'react'

export async function apiGet<T>(path: string): Promise<T> {
  const r = await fetch(path)
  if (!r.ok) {
    // Erros da API vêm como {"detail": "..."} (ex.: 400 do /compare/); mostra-o em vez do status genérico.
    const detail = await r.json().then((b: { detail?: unknown }) => b?.detail, () => null)
    throw new Error(typeof detail === 'string' && detail ? detail : `${r.status} ${r.statusText}`)
  }
  return r.json() as Promise<T>
}

export type Loaded<T> = { data: T | null; error: string | null; loading: boolean; reload: () => void }

/** GET com recarregamento opcional (ms). Mantém os dados antigos enquanto recarrega. */
export function useApi<T>(path: string | null, refreshMs?: number): Loaded<T> {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [tick, setTick] = useState(0)
  const reload = useCallback(() => setTick((t) => t + 1), [])

  useEffect(() => {
    if (!path) return
    let alive = true
    setLoading(true)
    apiGet<T>(path)
      .then((d) => alive && (setData(d), setError(null)))
      .catch((e: Error) => alive && setError(e.message))
      .finally(() => alive && setLoading(false))
    return () => {
      alive = false
    }
  }, [path, tick])

  useEffect(() => {
    if (!refreshMs) return
    const id = setInterval(reload, refreshMs)
    return () => clearInterval(id)
  }, [refreshMs, reload])

  return { data, error, loading, reload }
}
