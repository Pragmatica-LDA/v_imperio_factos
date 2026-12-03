# Expresso (expresso.pt)

> Estado: ⚠️ parcial (parser v2.2 validado com 1 homepage e 1 artigo reais; sitemaps/RSS só com XML sintético)  ·  Última actualização: 2026-12-03
> Código: `backend/parsers/expresso.py`  ·  Contrato: `backend/parsers/base.py` (v2.2)  ·  Área: [parsers](../features/parsers.md)

Runner (a partir de `backend/`): `python3 -m parsers.expresso <homepage.html> <artigo.html> [sitemap_ou_feed.xml …]`
→ `sites/out/expresso_homepage.json`, `sites/out/expresso_homepage_excluded.json` (auditoria, `include_excluded=True`),
`sites/out/expresso_article.json` (+ `sites/out/expresso_<ficheiro>.json` por XML; índice e RSS são detectados pelo conteúdo).

## Amostras validadas
| Ficheiro (fixture) | O que é | Resultado |
|---|---|---|
| `expresso_homepage.html` | homepage real, 2026-12-03 16:52 | 120 peças → **56 no âmbito** (43 premium), 64 excluídas |
| `expresso_article_e8c60b9d_premium.html` | exclusivo "Inglesa PragmaCharge…" (Miguel Prado) | premium **com texto integral**: 10 blocos, 576 palavras, `body_source="payload"` |
| `expresso_article_1d0047ff_reconstruido_sintetico.html` | exclusivo "A entrada do Vox…" (entrevista P&R) | 19 blocos, 1899 palavras, 2 imagens (Europa Press; Raquel Perez), 5 "leia também" fora |
| `expresso_sitemap_news_sintetico.xml`, `_sitemap_index_sintetico.xml`, `_feed_sintetico.xml` | formatos padrão | sem amostra real |

As amostras foram fornecidas pelo utilizador. **Os agentes Claude não fazem pedidos ao expresso.pt** (ver "robots.txt").
O `detalhe.html` original (1d0047ff) foi substituído antes de ser copiado: a fixture tem o `Article.content` real
(extraído do ficheiro original), mas o JSON-LD, as meta e o HTML desenhado foram reescritos à mão.

## Plataforma
Site da Impresa na plataforma "GS" (SSR React, `data-reactroot`). Cada página traz em `<script id="gs-init-info">`:
`window.__INITIAL_DATA__` (árvore de componentes com os conteúdos), `__INITIAL_CONTEXT__` e `__PRELOADED_STATE__`.
**Não é JSON estrito** (tem `undefined`): `_initial_data()` troca `undefined`/`NaN` por `null` fora das strings.
Há ainda 3 JSON-LD (`Organization`, `NewsArticle`, `WebSite`) e meta próprias `impresa:*`.

## URLs e ID interno
- **Artigo**: `/<categoria>[/<sub>…]/AAAA-MM-DD-<slug>-<hash>` (ex.: `/espanha/2026-12-03-a-entrada-…-1d0047ff`,
  `/economia/economia_energia/2026-12-03-…-e8c60b9d`, `/revista/culturas/cinema/…`).
- **ID** (`site_article_id`) = `<hash>` (8 hex). É o único ID presente em todas as fontes (URL de sitemap/RSS).
  O payload também tem `code` (numérico, ex. 30316117) e `uuid` (= `impresa:id`, `data-disqus-identifier`): vão
  para `site_meta`.
- A mesma peça aparece com **prefixos de categoria diferentes** (ex.: `/sociedade/…-67bd4183` e `/espanha/…`): por isso
  a deduplicação é pelo hash; os outros URLs vão para `aliases`. Por validar: se o hash muda quando o slug muda (o
  hash parece ser do `friendlyURI`, não da peça; os objectos `LINK` têm um hash próprio).
- Normalização: `https://expresso.pt` + path, sem query (`utm_*`) nem fragmento (`#comentarios`); `www.` → sem `www`.
- Não são peças: `/autores/…`, `/subscrever`, `/codigo`, `/sobre`, `/informacao`, `/procura` (e os Disallow do robots).

## Âmbito (listas configuráveis no topo do módulo)
Fora (`excluded_reason` = `<motivo>:<detalhe>`):
- **Secções** (1.º segmento): `publicidade`, `conteudo-patrocinado` (patrocinado); `iniciativaseprodutos` (parceria:
  projectos Expresso com patrocinador, sem anúncios em `adsConfig.disableAds`); `podcasts`/`podcast` e qualquer segmento
  `/podcast/` (podcast); `curtas`, `video(s)` (vídeo); `newsletters`; `blitz`, `boa-cama-boa-mesa`, `expressinho`
  (revista-do-grupo); `inimigo-publico` (sátira: "Se não aconteceu, podia ter acontecido").
- **Slug** a começar por `video-` → vídeo (heurística).
- **Outros hosts do grupo**: `tribuna.expresso.pt`, `blitz.pt`, `boacamaboamesa.expresso.pt` (revista-do-grupo),
  `sicnoticias.pt` (outro-meio-do-grupo), `atelierimpresa.expresso.pt` (patrocinado), `expressoemprego.pt`.
- **Payload**: `sponsored=true`; `articleType` `podcast`, `video`, `publicidade`, `institucional`, `newsletter`, `link`
  (e `liveblog`/`live`/`direto`, por validar); `type` `VIDEO`, `STREAM`, `PLAYLIST`, `GALLERY`, `NEWSLETTER`, `EVENT`.
- **HTML** (fallback): classe `sponsored` ou `AT-<tipo excluído>` no teaser; zonas `conteudo-patrocinado*`, `podcasts`,
  `promo-*`. Uma peça excluída numa zona fica excluída em todas.
- **Assinaturas**: "Inimigo Público", "Boa Cama Boa Mesa".

Dentro: Revista E (`/revista/…`, `/semanario/revista-e/…`) → `site_meta.brand="Revista E"`; com
`EXCLUDE_GROUP_BRANDS = True` passa a ficar de fora. Peças da edição em papel (`articleType` `semanario*`) →
`site_meta.edition="semanario"`. Peças co-assinadas com a SIC Notícias em expresso.pt (ex.: db105900) entram.

## Homepage (`parse_homepage`)
- Cartões: `article.teaser-article` com classes `MC-<categoria>`, `AT-<articleType>`, `exclusive`, `sponsored`, marca
  (`expresso`, `olimpia` = Tribuna, `sicnot` = SIC Notícias).
- **Dados**: cada cartão é cruzado (pelo hash) com o teaser do `__INITIAL_DATA__` (`FeaturedList.data[].contents[]`):
  `headlineTitle`/`title`, `lead`, `authors[]`, `mainCategory`, `publishedDate` (data e hora UTC), `articleType`,
  `exclusive`, `sponsored`, `preTitle`/`status`. O HTML não tem a data (o `.time-stamp` vem vazio), por isso sem
  payload a data sai do URL (`precision="date"`).
- **Título**: `headlineTitle` (é o que a homepage mostra; pode diferir do título do artigo, que fica em
  `site_meta.article_title`).
- **zone/rank**: zona = último segmento de `data-out-list-code` (ex. `expresso/ece_frontpage/manchete` → `manchete`,
  `ultimas`, `opiniao-expresso`, `revista-e`, `politica-2`, `mais-vistas`…), senão a classe `bloco-*` da secção. `rank`
  pela ordem do HTML (conta os excluídos, como no JN). `zones` = todas as zonas. Teasers só no payload entram no fim.
- **Tipo**: categoria específica (`/opiniao/analise/` → análise; `/opiniao` → opinião) > rótulo (`status`/`preTitle`,
  ex. "Entrevista SIC Notícias", "OPINIÃO") > `articleType` (`noticia`/`article`/`semanario` → notícia;
  `opinion`/`semanario-opinion` → opinião).
- **Autores**: `authors[]` (`type=PERSON`; `TVSHOW` ignorado com nota). `role` a partir de `role`/`profession`
  (Fotojornalista → `fotografia`, Sonoplasta → `som`…). "Agência Lusa"/"Lusa" → autor colectivo + `agencies=["Lusa"]`.
  "A e B" com dois nomes completos é partido.

## Artigo (`parse_article`) — fonte de cada campo
| Campo | Fonte (por ordem) |
|---|---|
| `canonical_url` | `link[rel=canonical]` → JSON-LD `mainEntityOfPage` → `og:url` → payload `link` |
| `site_article_id` | hash do canónico → do URL pedido |
| `title` | JSON-LD `headline` → payload `title` → `h1.title` → `og:title` (`alternativeHeadline` vai para `site_meta`) |
| `lead` | JSON-LD `description` → payload `lead` → `.g-article-lead` → meta description |
| `body` | JSON-LD `articleBody` (nunca visto) → **payload `Article.content.contents[]`**: `HTML` → blocos `p/h2/h3/li/quote` com links; `PICTURE` → imagens; `LINK` ("leia também") fora → HTML `.article-body-wrapper .CT-html` |
| `authors` | payload `authors[]` → JSON-LD `author[]` → `.article-signature .author-name a` → meta `impresa:author` |
| `published_at` / `updated_at` | payload `publishedDate`/`lastModifiedDate` → JSON-LD → `time.time-stamp`. `updated_at` anterior à publicação (peça agendada) → None, com nota |
| `section` | payload `mainCategory.name` → meta `impresa:category` → `.category a`. `subsection` = None |
| `tags` | JSON-LD `keywords` (na amostra, só a secção) |
| `piece_type(_raw)` | payload `articleType` → meta `impresa:articleType` → classe `AT-*` de `article.full-article` |
| `access` | JSON-LD `isAccessibleForFree`, meta `impresa:locked`/`impresa:acesso=fechado`, payload `exclusive`, classe `exclusive` |
| `body_complete` | ver "Paywall" |
| `site_meta` | `uuid`, `code`, `article_type`, `content_type`, `category_code`/`path`, `all_categories`, `brand`, `edition`, `exclusive`, `locked`, `acesso`, `content_tier`, `sponsored`, `alternative_headline`, `summary` + `summary_type` ("Resumo" gerado por IA pelo Expresso — não entra no corpo), `payload_contents` |

Notas:
- Entrevistas P&R: a pergunta (`<strong>`) e a resposta estão no mesmo `<p>` (separadas por `<br>`), por isso ficam no
  mesmo bloco.
- Embeds (redes, iframes) e outros tipos de `contents[]` são tratados de forma defensiva; nenhuma amostra os tem.

## Fotografia
- **Crédito estruturado no payload**: `mainMedia.credits` e `contents[].PICTURE.credits` (+ `caption`); no HTML,
  `figcaption .caption` / `.credits`. O JSON-LD `image` não tem crédito.
- URL da imagem: `urlOriginal` (`https://images.impresa.pt/expresso/<slug>-<hash>`).
- `parse_photo_credit`: separa por `/`, `|` e "via"; agências conhecidas (Europa Press, Getty Images, Lusa, EPA, AFP,
  Reuters…; "Europa Press News" → "Europa Press") vão para `agency`, o resto para `photographers`. "D.R." fica só em
  `credit_raw`. "Arquivo" → `is_archive`.
- Amostras: 1d0047ff → principal "Europa Press News" (agência), corpo "Raquel Perez" (fotógrafa); e8c60b9d → "D.R.".
- Homepage: os teasers do payload têm `picture.credits`, mas `HomepageItem` não tem imagens (proposta pendente do contrato).

## Paywall
- **Marcação**: artigo `exclusive=true` no payload, JSON-LD `isAccessibleForFree=false`, `impresa:locked=true`,
  `impresa:acesso=fechado`, classe `exclusive` + etiqueta "Exclusivo". A meta `article:content_tier` diz `free` mesmo
  nos exclusivos: **não é usada** (nota em `extraction_debug`).
- **Homepage: o premium é visível** (`exclusive` no payload e classe `exclusive` no cartão): 43 dos 56 artigos no âmbito.
- **O texto integral vem no source code**: o HTML desenha só o 1.º elemento do corpo e o bloqueio
  (`.g-premium-blocker`), mas o `__INITIAL_DATA__` traz todos os `contents[]`. Validado em e8c60b9d (10/10 elementos)
  e 1d0047ff (14/14). Por isso os exclusivos **entram** (`body_source="payload"`, `body_complete=True`), como no Observador.
- **Critério de `body_complete`** num premium: o HTML declara o total de elementos na classe do 1.º (`item-1-<N>`);
  completo se o payload tiver ≥ N elementos. Sem essa classe: palavras do payload ≥ `PREMIUM_PAYLOAD_MIN_RATIO` (1,5) ×
  palavras desenhadas. Se falhar → `out_of_scope="premium_sem_texto_integral"`, `body=[]`.
- `PREMIUM_FULLTEXT_FROM_PAYLOAD = False` desliga o uso do payload nos premium (ficam todos fora). Decisão do utilizador.

## Descoberta: sitemaps e RSS
**robots.txt** (lido pelo coordenador; nenhum pedido feito por este agente):
- `User-agent: *`: `Disallow: /api`, `/sites`, `/sandbox`, `/recursos`, `/resources`, `/procura`, `/promo`.
- ⚠️ Bloqueia explicitamente os bots do Claude (`ClaudeBot`, `Claude-User`, `Claude-Web`, `anthropic-ai`…) com
  `Disallow: /`. **Os agentes Claude não fazem pedidos ao expresso.pt** (trocar o User-Agent seria evasão). O crawl
  real é corrido pelo crawler do sistema, como no Público ([fontes](../features/fontes.md#robotstxt-e-acesso)).
- Sitemaps declarados: `https://expresso.pt/sitemap/news.xml`, `https://expresso.pt/sitemap/index.xml`,
  `https://expresso.pt/sitemap/videos.xml` (este último não interessa: vídeo fica fora).
- **RSS** declarado no `<head>`: `https://rss.impresa.pt/feed/latest/expresso.rss?type=ARTICLE,VIDEO,GALLERY,STREAM,PLAYLIST,EVENT,NEWSLETTER&limit=20&pubsubhub=true`
  (host do grupo; pode filtrar-se com `type=ARTICLE`).

**Implementado sem amostra real** (XPath por `local-name()`, tolerante a namespaces; testado só com XML sintético):
- `parse_sitemap_index(xml)`; `parse_sitemap(xml)`: `loc`, `lastmod`, `news:publication_date` (UTC), `news:title`,
  `news:keywords`, `news:genres` (Opinion → opinião), `news:access` (Subscription/Registration → premium),
  `image:loc`. Sem `publication_date`, a data sai do URL (`precision="date"`).
- `parse_feed(xml)`: RSS 2.0 / Atom (`link`, `pubDate`, `description`, `dc:creator`, `category`).
- Âmbito pelas regras de URL (secções, hosts, slug `video-`). Os sinais de payload (articleType, sponsored) só existem
  na homepage e no artigo.

**Estratégia recomendada (provisória)**: news sitemap (5 min) como fonte principal; homepage (20 min) como sinal
editorial e para ter `access`/`articleType` antes do artigo; RSS (30 min) como redundância.

## Decisões pendentes (utilizador)
- Premium: aceitar o texto do payload (`PREMIUM_FULLTEXT_FROM_PAYLOAD = True`, hoje) ou tratar como Público/JN.
- Revista E: hoje **entra** (`EXCLUDE_GROUP_BRANDS = False`). Inimigo Público: hoje **fora** (sátira).
- `iniciativaseprodutos` (projectos com patrocinador, mas assinados por jornalistas): hoje fora como parceria.
- Peças da SIC Notícias publicadas em expresso.pt: hoje entram.

## Limitações e casos por validar
- Falta amostra real de: news sitemap, índice, RSS; **artigo aberto** (free); opinião; live blog; artigo com embeds;
  artigo actualizado depois de publicado; artigo Lusa.
- Estabilidade do hash quando o título/slug muda.
- `__INITIAL_DATA__` é um payload interno: pode mudar com deploys. Sem ele, o parser cai para o HTML (que nos
  exclusivos só tem o 1.º elemento → `premium_sem_texto_integral`).
- `published_at` da homepage sem payload: só a data do URL.
