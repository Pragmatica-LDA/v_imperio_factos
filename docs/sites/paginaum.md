# Página UM — Parser

> Estado: ⚠️ parcial (PoC). Homepage validada com 1 amostra real (2026-12-03). **Artigo, sitemaps e RSS NÃO
> validados**: não houve acesso ao site (429), e o parser destas partes é defensivo e foi testado só com amostras
> sintéticas  ·  Última actualização: 2026-12-03

Parser: [`backend/parsers/paginaum.py`](../../backend/parsers/paginaum.py) · Contrato: [`backend/parsers/base.py`](../../backend/parsers/base.py)
· Testes: `backend/tests/test_parser_paginaum.py`

```
cd backend && python3 -m parsers.paginaum ../sites/pagina_um/homepage.html <artigo.html> [sitemap.xml|feed.xml …]
```
Saídas em `sites/out/`: `paginaum_homepage.json`, `paginaum_homepage_excluded.json` (auditoria),
`paginaum_article.json` e um JSON por XML.

Funções: `parse_homepage(html, base_url, include_excluded=False)`, `parse_article(html, url)`,
`parse_sitemap_index(xml, post_types=None)`, `parse_sitemap(xml, base_url, include_excluded)`,
`parse_feed(xml, base_url, include_excluded)`, `parse_credit`, `unwrap_image_url`, `is_article_url`.

## Acesso ao site

- **robots.txt**: 2 pedidos com `FactosBot/0.1 (prova de conceito interna)`, ambos com **429 Too Many Requests**
  (o segundo, a 2026-12-03 16:46 WET, foi feito sem a espera de ~60 s combinada). Parou-se aí: não se sabe o que
  o robots.txt permite (nem se bloqueia ClaudeBot/`*`), nem se há crawl-delay, sitemaps ou RSS.
- Não se descarregou nenhum artigo, sitemap ou feed. O 429 logo no robots.txt pode ser rate limiting agressivo
  (Vercel/WAF) e não apenas excesso de pedidos: convém confirmar à mão, num browser, antes de agendar crawls.
- `sites/pagina_um/detalhe.html` é uma cópia da homepage (mesmo md5): **não há amostra de artigo**.

## Plataforma

- **Next.js App Router** (`self.__next_f.push`, `/_next/static/…?dpl=dpl_…` = deploy Vercel), Tailwind.
- **WordPress headless** por trás (inferido): media em `p1-media-uploads.s3-accelerate.amazonaws.com/AAAA/MM/…`
  (estrutura de uploads do WP, miniaturas `-150x150`), autores `/author/<nicename>`, categorias `/cat/<slug>`.
  Não há `wp-content`, `wp-json`, `shortlink` nem JSON-LD na homepage.
- O RSC payload da homepage é só a árvore de render (as mesmas strings do HTML, sem objectos de dados): a
  homepage lê-se do HTML. No artigo há um fallback que procura HTML do WordPress no RSC
  (`dangerouslySetInnerHTML.__html` e chunks `T`).
- Imagens servidas por `/_next/image?url=<original>&w=…`: `unwrap_image_url` devolve o URL original (S3).

## Padrões de URL e âmbito

| Padrão | O quê | Entra? |
|---|---|---|
| `/AAAA/MM/DD/<slug>` (com ou sem `/` final) | todas as peças (notícia, opinião, crónica, podcast…) | ✅ (salvo exclusões abaixo) |
| `/cat/<slug>` | listagem de categoria/rubrica | ❌ |
| `/author/<nicename>` | página de autor | ❌ |
| `/cultura`, `/projecto/…`, `/donativos`, páginas institucionais | — | ❌ |
| `pagina-um.kit.com`, `paginaum.myshopify.com` | newsletter, loja (livros) | ❌ |

- Normalização: `https://paginaum.pt` + path **sem** barra final, sem query nem fragmento (os cartões grandes
  usam a forma sem barra; os carrosséis com barra). Canónico real por confirmar.
- **ID interno**: a homepage não tem. O RSS do WP costuma ter `guid` `?p=<ID>` e o artigo pode ter
  `link[rel=shortlink]`/`body.postid-<ID>` (implementado, não validado). Sem ID, a identidade é o URL.
- O tipo de peça **não está no URL** (tudo é `/AAAA/MM/DD/slug`): vem da categoria do bloco, do antetítulo ou
  da cor do antetítulo.

Exclusões (`excluded_reason` / `out_of_scope`):
- `podcast`: categoria `p1podcast` (carrossel "P1 PODCAST", 12 itens na amostra); no RSS, categoria com "podcast"
  ou `enclosure` áudio.
- `promocao_institucional`: antetítulo promocional (`PROMO_KICKER_RE`: "NOVIDADE", "COM AUTÓGRAFO", "PRÉ-VENDA",
  "JÁ À VENDA"…) — na amostra, os livros do próprio jornal ("Valores em vez de Ideologias", "Correio Mercantil de
  Brás Cubas"). Heurística: rever com mais homepages.
- `patrocinado`, `video`, `live_blog`: previstos (`SPONSORED_RE`, embed de vídeo com < `VIDEO_MAX_WORDS`
  palavras, JSON-LD `LiveBlogPosting`), **não vistos** no site.
- Os blocos de livros/loja, donativos e newsletter não têm links de artigo e são ignorados.

## Homepage

Grelha `main div.layout`, com blocos `lg:col-start-N lg:row-start-M` (a ordem do HTML não é exactamente a
visual; o `rank` segue o HTML, como no contrato, e conta também os excluídos; a posição vai para
`site_meta.grid_row/grid_col`).

| Tipo de bloco | Estrutura | Campos |
|---|---|---|
| Cartão grande | `div.uppercase` (antetítulo, cor `bg-primary-dark` / `bg-blue-900`) + `img` + `h2 a` + `p.text-gray-600` | título, lead, antetítulo (`site_meta.kicker`), imagem |
| Carrossel de categoria | `h2` + "Ver tudo" `/cat/<slug>` + slides `div[role=group]`: `h3.font-serif` (título), `h3.font-sans` (etiqueta: autor, n.º do episódio, lugar, entrevistado) | título, secção, etiqueta (`site_meta.label`) |
| Lista Opinião/Crónica | `h2` + `/cat/<slug>` + `article`: `a[href^=/author/]` + `h3` (título entre aspas) | título, autor com URL, secção |
| Secção Cultura | `article` com `a[aria-label="Ver secção Cultura"]` + `li`: `h3` + `time[datetime]` | título, data/hora, secção |
| Separador | `h2` sem links ("Memória de elefante") | zona dos cartões grandes abaixo |

| Campo | Fonte |
|---|---|
| `title` | `h2 a` (cartão) / `h3.font-serif` (carrossel, listas); aspas da opinião removidas |
| `lead` | `p.text-gray-600` (só cartões grandes) |
| `authors` | `a[href^=/author/]` (listas) → `Author(url=…/author/<nicename>)`; antetítulo/etiqueta "EDITORIAL DE X", "REPORTAGEM DE X NA …" → X (heurística). "Redacção PÁGINA UM" fica como autor colectivo |
| `section` | nome do menu (`nav a[href^=/cat/]`) ou o `h2` do bloco; `site_meta.category_slug`. Cartões grandes: sem secção |
| `published_at` | `time[datetime]` (só Cultura; sem fuso → Lisboa → UTC); senão a data do URL com `precision="date"` |
| `piece_type` | categoria do bloco (`CATEGORY_PIECE`: opiniao, editorial, cronica, entrevistas, horapolitica→entrevista) > palavra no início do antetítulo/etiqueta ou depois de ":" (editorial, reportagem, investigação, análise…) > cor do antetítulo: `bg-blue-900` = coluna/opinião, `bg-primary-dark` = notícia (heurística) |
| `zone` / `zones` / `rank` | 1.º cartão grande = `destaque`; cartões grandes = `grelha` ou o separador acima (`memoria-de-elefante`); blocos com cabeçalho = slug do título (`opiniao`, `editorial`, `corpus`, `hora-politica`…) |
| `site_meta` | `kicker`, `label`, `category_slug`, `image` {url original, alt}, `grid_row`, `grid_col` |
| `access` | ❌ sem marca de premium na homepage |

Resultado (amostra de 2026-12-03): **156 peças no âmbito**, 14 excluídas (12 podcast, 2 promoção). 150 com data
do URL (`date`), 6 com data/hora (Cultura); 131 com secção; 25 com lead (só cartões grandes); 14 com autor;
tipos: 15 notícia, 10 opinião, 14 editorial, 5 crónica, 12 entrevista, 2 análise, 1 reportagem, 1 investigação,
**96 sem tipo** (rubricas como Corpus, Correio Mercantil, Arranhadelas, Visão do Mundo, Caderno dos Mundos).

## Artigo (validado com 1 amostra real)

Escrito primeiro sem amostra; validado depois com uma coluna real (`tests/fixtures/paginaum_article_coluna.html`,
"Novos bandidos em Espanha, desta vez de direita", Luís Gomes, 2026-12-03):
- **Sem JSON-LD, sem categoria e sem ID** na página do artigo. Saem das meta: `og:title`, `og:description` (lead),
  `article:published_time`/`modified_time` (sem fuso → hora de Lisboa), `article:author`; corpo em `.article-content`
  (blocos `wp-block-paragraph` do WordPress headless), 23 parágrafos, 1917 palavras, sem erros de qualidade.
- **Tipo de peça**: o antetítulo do artigo ("ESTÁTUA DA LIBERDADE") usa `bg-primary-dark`, enquanto a homepage marca a
  mesma peça com `bg-blue-900` (coluna). A cor não serve no artigo; o sinal usado é a **nota biográfica final**
  ("Luís Gomes é gestor (…)"): último parágrafo curto que começa por "<autor> é/foi" → `opiniao`, `piece_type_raw="bio-final"`.
- **Imagens**: 4 no corpo (`wp-block-image`), sem crédito. `section` e `site_article_id` ficam vazios.

Ordem de preferência dos campos:

| Campo | Fonte (por ordem) |
|---|---|
| `canonical_url` | `link[rel=canonical]` → `og:url` → URL pedido |
| `site_article_id` | `link[rel=shortlink]` `?p=<ID>` → `body.postid-<ID>` → JSON-LD `identifier` |
| `title` / `lead` | JSON-LD `headline`/`description` → `og:*` → `h1`. A descrição genérica do site ("O jornalismo independente…") é descartada |
| `published_at` / `updated_at` | JSON-LD → `article:*_time` → `time[datetime]` → data do URL. `dateModified` < `datePublished` → `updated_at=None` (`site_meta.modified_before_publish`) |
| `authors` | JSON-LD `author` → `a[href^=/author/]` fora do corpo → `meta[name=author]`; "(Lusa)"/agência → `agencies` |
| `section` / `tags` | JSON-LD `articleSection` → `article:section` → `a[href^=/cat/]`; tags: `keywords` + `article:tag` + `a[href*=/tag/]`, sem duplicados |
| `body`, `body_source` | HTML: 1.º de `BODY_SELECTORS` (`[itemprop=articleBody]`, `.entry-content`, `.post-content`, `.prose`…) com ≥ `BODY_MIN_WORDS`; senão o contentor com mais `<p>`. Fallbacks: JSON-LD `articleBody` (se o HTML tiver < 1/`BODY_TRUNCATED_RATIO`) e RSC `__html` |
| ruído | `aside/nav/header/footer/form/figure`, classes `NOISE_CLASS_RE` (newsletter, share, related, donativos…), parágrafos `PROMO_TEXT_RE` ("Leia também", "O jornalismo independente (só) depende dos leitores", newsletter) e parágrafos curtos com link para `/donativos`, kit.com ou a loja |
| `embeds` | `blockquote.twitter-tweet/instagram-media/tiktok-embed`, `iframe` (YouTube → `watch?v=`), `figure.wp-block-embed` (Gutenberg, incluindo oEmbed por resolver com o URL em texto) |
| `images` | `figure > img + figcaption`; principal = JSON-LD `image` / `og:image`. Crédito por `parse_credit`: "Foto: Nome/Lusa", "Imagem: Unsplash", "D.R." |
| `piece_type` | JSON-LD `@type` específico → categoria/secção → palavra no antetítulo → nota biográfica final do autor (`opiniao`) → `noticia` por omissão (nota no debug) |
| `access` | `premium` se JSON-LD `isAccessibleForFree=false`, classe `PAYWALL_CLASS_RE` ou texto "exclusivo para assinantes"; senão `free` |
| `body_complete` | com `articleBody`: cobertura ≥ `BODY_COMPLETE_MIN_COVER`; premium sem `articleBody` → `False`; free com corpo → `True` |

`extraction_debug.aviso` diz que o parser só foi validado com 1 amostra real (coluna); faltam notícia, editorial e premium.

## Paywall

O Página UM apresenta-se como jornal financiado pelos leitores (donativos, "O jornalismo independente (só)
depende dos leitores", loja de livros), **sem sinais de paywall na homepage**. Assume-se `access="free"`, mas
está por confirmar. Se houver premium: sem texto integral no source → `out_of_scope="premium_sem_texto_integral"`,
`body=[]` (testado com uma amostra sintética).

## Fotografia

- Homepage: sem créditos. O `alt` das imagens é às vezes a descrição de stock (ex.: "man in black and white
  collared top", estilo Unsplash), outras vezes vazio. Fica em `site_meta.image.alt`.
- Artigo: formato das legendas/créditos desconhecido; `parse_credit` só separa o crédito quando há marca
  explícita ("Foto:", "Fotografia:", "Imagem:", "Créditos:").

## Descoberta: sitemaps e RSS (não validado)

Não se sabe que fontes existem. Candidatos (WordPress/Next.js): `/sitemap.xml`, `/wp-sitemap.xml`,
`/sitemap_index.xml`, `/feed/`, `/news-sitemap.xml`. O frontend Next.js pode não expor os sitemaps/feeds do WP.
Os parsers são genéricos: `parse_sitemap_index` (com filtro `post_types` para `wp-sitemap-posts-<tipo>-N.xml`
ou `<tipo>-sitemapN.xml`), `parse_sitemap` (`urlset`, `news:*`, `image:loc`, `lastmod`; data do URL quando não
há `publication_date`) e `parse_feed` (RSS 2.0 do WP: `guid ?p=<ID>`, `dc:creator`, `category`).

**Estratégia provisória**: só a homepage (a cada 30 min) até se confirmar o robots.txt e as fontes. O site
publica poucas peças por dia (a homepage cobre ~2 semanas de cartões grandes e meses nos carrosséis).

## Limitações e casos por validar

- Tudo o que é artigo, sitemap e RSS (ver acima). Fixtures sintéticas: `paginaum_article_sintetico.html`,
  `paginaum_article_premium_sintetico.html`, `paginaum_sitemap_sintetico.xml`,
  `paginaum_sitemap_index_sintetico.xml`, `paginaum_feed_sintetico.xml`.
- Homepage: classes Tailwind (`div.uppercase`, `bg-blue-900`, `p.text-gray-600`) são frágeis; a regra "cor do
  antetítulo = tipo" é heurística.
- "Hora Política" tratada como entrevista: confirmar se é texto ou vídeo/podcast (se for vídeo, sai do âmbito).
- Rubricas sem tipo (Corpus, Correio Mercantil, Arranhadelas, Visão do Mundo, Caderno dos Mundos, Desmascarar
  influencers, Geografia das Pequenas Vergonhas, Burla nas escolas): decidir o `piece_type` com o artigo real.
- `time[datetime]` sem fuso assumido como hora de Lisboa (pode ser o `date` do WP, local).
- Fronteira da "promoção institucional": peças sobre os livros do próprio jornal com antetítulo neutro passam.

## Por fazer
- Obter: robots.txt; 1 notícia, 1 opinião/coluna, 1 crónica, 1 entrevista "Hora Política", 1 episódio do
  P1 Podcast, 1 peça Cultura; sitemap e RSS, se existirem.
- Validar e ajustar `parse_article` com essas amostras; trocar as fixtures sintéticas por reais.
- Definir pontos de entrada no seed depois de confirmar o acesso.

## Histórico
- 2026-12-03 — Ronda 1: parser da homepage (amostra real), artigo/sitemap/RSS defensivos sem validação;
  robots.txt com 429 (2 pedidos), sem mais pedidos.
