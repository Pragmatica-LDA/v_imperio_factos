import { useEffect, useRef, useState } from 'react'
import { useApi } from './api'
import { SiteTag } from './components/ui'
import { dateLong } from './format'
import Archive from './pages/Archive'
import ArticlePage from './pages/ArticlePage'
import { Compare, SavedComparisonPage } from './pages/Compare'
import EntityPage from './pages/EntityPage'
import Sharing from './pages/Sharing'
import Home from './pages/Home'
import TopicPage from './pages/TopicPage'
import { href, useRoute } from './router'
import { useSites } from './sites'
import type { SearchResult } from './types'

export default function App() {
  return <Shell />
}

function Shell() {
  const route = useRoute()
  const sites = useSites()
  return (
    <div className="paper">
      <header className="masthead">
        <div className="mast-top">
          <span className="mast-date">{dateLong()}</span>
          <nav className="mast-nav">
            <a href={href.home()} className={route.name === 'home' ? 'on' : ''}>Agora</a>
            <a href={href.archive()} className={route.name === 'archive' ? 'on' : ''}>Arquivo</a>
            <a href={href.compare()} className={route.name === 'compare' || route.name === 'comparison' ? 'on' : ''}>Comparar</a>
            <a href={href.sharing()} className={route.name === 'sharing' ? 'on' : ''}>Iguais</a>
          </nav>
        </div>
        <div className="mast-main">
          <a href={href.home()} className="wordmark" aria-label="Factos — início">
            Factos<span className="wordmark-dot">.</span>
          </a>
          <p className="mast-tag">
            O que está a ser notícia{sites?.length ? ', lido em ' : ''}
            {sites?.map((s) => <span key={s.slug}><SiteTag site={s.slug} /> </span>)}
          </p>
          <SearchBox />
        </div>
      </header>
      <main className="content" key={route.name + ('id' in route ? route.id : '')}>
        {route.name === 'home' && <Home />}
        {route.name === 'article' && <ArticlePage id={route.id} />}
        {route.name === 'entity' && <EntityPage id={route.id} />}
        {route.name === 'topic' && <TopicPage id={route.id} />}
        {route.name === 'archive' && <Archive params={route.params} />}
        {route.name === 'compare' && <Compare params={route.params} />}
        {route.name === 'comparison' && <SavedComparisonPage id={route.id} />}
        {route.name === 'sharing' && <Sharing params={route.params} />}
      </main>
      <footer className="colophon">
        Factos · arquivo interno de notícias portuguesas · os indicadores (tom, IA, temperatura) são derivados por modelos e configuráveis
      </footer>
    </div>
  )
}

function SearchBox() {
  const [q, setQ] = useState('')
  const [debounced, setDebounced] = useState('')
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const id = setTimeout(() => setDebounced(q.trim()), 250)
    return () => clearTimeout(id)
  }, [q])
  useEffect(() => {
    const close = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false) }
    const hash = () => { setOpen(false); setQ('') }
    document.addEventListener('mousedown', close)
    window.addEventListener('hashchange', hash)
    return () => { document.removeEventListener('mousedown', close); window.removeEventListener('hashchange', hash) }
  }, [])
  const { data } = useApi<SearchResult>(debounced.length >= 2 ? `/api/front/search/?q=${encodeURIComponent(debounced)}` : null)
  const has = data && debounced.length >= 2 && (data.entities.length || data.topics.length || data.articles.length)
  return (
    <div className="search" ref={box}>
      <form onSubmit={(e) => { e.preventDefault(); window.location.hash = href.archive({ q }) }}>
        <input type="search" placeholder="Pessoa, partido, tema, título…" value={q} aria-label="Pesquisar"
          onChange={(e) => { setQ(e.target.value); setOpen(true) }} onFocus={() => setOpen(true)} />
      </form>
      {open && has ? (
        <div className="search-pop">
          {data.entities.length > 0 && <h5>Entidades</h5>}
          {data.entities.map((e) => <a key={`e${e.id}`} href={href.entity(e.id)}>{e.name} <small>{e.n} menções</small></a>)}
          {data.topics.length > 0 && <h5>Temas</h5>}
          {data.topics.map((t) => <a key={`t${t.id}`} href={href.topic(t.id)}>{t.name} <small>{t.temperature.toFixed(1)}°</small></a>)}
          {data.articles.length > 0 && <h5>Notícias</h5>}
          {data.articles.map((a) => <a key={`a${a.id}`} href={href.article(a.id)}><SiteTag site={a.site} /> {a.title}</a>)}
          <a className="search-all" href={href.archive({ q })}>Procurar "{q}" no arquivo →</a>
        </div>
      ) : null}
    </div>
  )
}
