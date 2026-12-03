# SOL — Parser

> Estado: ⚠️ parcial (PoC), contrato v2.2 (validado com 1 homepage, a página /ultimas, 5 artigos — notícia Lusa, opinião, multimédia com embed Instagram, peça da edição semanal agendada, texto de videocast com embed YouTube —, o RSS e os 4 sitemaps)  ·  Última actualização: 2026-12-03

Parser: [`backend/parsers/sol.py`](../../backend/parsers/sol.py) · Contrato: [`backend/parsers/base.py`](../../backend/parsers/base.py) · Testes: [`backend/tests/test_parser_sol.py`](../../backend/tests/test_parser_sol.py)

```
cd backend && python3 -m parsers.sol ../sites/sol/homepage.html ../sites/sol/detalhe.html \
  ../sites/sol/rss.xml ../sites/sol/sitemap_news.xml ../sites/sol/sitemap_index.xml ../sites/sol/sitemap_videos.xml
```
Cada XML é detectado pela raiz (`rss` → `parse_feed`, `urlset` → `parse_sitemap`, `sitemapindex` →
`parse_sitemap_index`). Saídas em `sites/out/` (na raiz): `sol_homepage.json`, `sol_homepage_excluded.json`,
`sol_feed.json`, `sol_sitemap_<ficheiro>.json`, `sol_article.json`.

Funções: `parse_homepage(html, base_url, include_excluded=False)` (serve também para `/ultimas` e páginas de
secção), `parse_article`, `parse_feed`, `parse_sitemap`, `parse_sitemap_index`, `parse_byline`, `parse_credit`,
`url_info`.

Site do grupo **Media Capital** (`sol.iol.pt`; `sol.pt` redirecciona). CMS próprio (templates Thymeleaf — há
restos como `${artigo.data}` e `${destaqueUrl}` no HTML), metas `iol:*` com os metadados do artigo, imagens em
`img.iol.pt`. Amostras em `sites/sol/` (2026-12-03, ~16:00–17:00 UTC).

## Padrões de URL e âmbito

| Padrão | Exemplo | `piece_type` | Entra? |
|---|---|---|---|
| `/<secção>/noticias/<slug>/<AAAAMMDD>/<id>` | `/politica/noticias/governo-defende-…/20261203/6b11899f0cf22114c9129d6f` | `noticia` | ✅ |
| `/opiniao/noticias/<slug>/<AAAAMMDD>/<id>` | `/opiniao/noticias/pedro-antunes-dez-meses/20261203/6b11879e…` | `opiniao` | ✅ |
| `/multimedia/noticias/…` | peça de texto com vídeo/embed | `noticia` | ✅ (ver dúvidas) |
| `/branded/…` | "Branded Content" | — | ❌ `patrocinado` |
| `/videos/<slug>/<id>` | episódios de videocast ("Mulheres às Direitas") | — | ❌ `video` |
| `/AAAA/MM/DD/<slug>` | URLs antigos (era WordPress), ainda ligados nos "Relacionados" | `noticia` | ✅ (sem ID) |
| `/topicos/<tema>`, `/perfil/<slug>/<id>`, `/capas`, `/ultimas`, `/<secção>` | listagens | — | não são peças |

- **ID interno** = hexadecimal de 24 caracteres (ObjectId) no fim do URL; no artigo também em `meta iol:content`.
  O `<tipo>` do path é sempre `noticias` nas amostras (inclusive na opinião).
- Normalização: `https://sol.iol.pt` + path **sem** barra final, sem query nem fragmento. Sem AMP nem shortlink.
- Secções (menu): Política, Sociedade, Economia, Internacional, Cultura, Vida&Lifestyle (`vida`), Desporto,
  Tecnologia, Opinião, Multimédia, Full Power (`full-power`), Branded Content (`branded`).
- Links externos da homepage fora de âmbito (não são do host): revista **VERSA** (`versa.iol.pt`), encartes
  (PDF em `www.iol.pt/resolvedocs/…`), `premium.iol.pt`.

## Homepage

Blocos `.block--post` (grelhas e swipers), `li.block--list` (listas) e `.swiper-slide`, dentro de
`<section class="block--group section--<zona>">`. O parser percorre os `a[href]` do `<main>` (sem menus) e
agrupa por ID.

| Campo | Fonte |
|---|---|
| `title` | `.block--post-title a` / `.block--query-title a` / `h2.supplement a`; fallback `img[alt]` |
| `lead` | `.block--post-excerpt` (28/61) |
| `authors`, `byline_raw` | `.block--post-author-name a` — só no swiper de opinião (9/61), com URL `/perfil/<slug>/<id>` |
| `section` | `.block--post-terms a` (nome); senão slug do URL → nome do menu (`site_meta.section_slug` sempre) |
| `published_at` | lista "Últimas": `.block--query-time` (HH:MM, Lisboa) + data do URL → UTC (6/61); resto: data do URL, `precision="date"` |
| `piece_type(_raw)` | URL: `opiniao` → `opiniao`; resto `noticia` (entrevistas só se detectam no artigo) |
| `zone` / `zones` / `rank` | classe `section--<x>` / `is--<x>`, com aliases: `headlines`→`destaque`, `two`→`grelha-2`, `three`→`grelha-3`, `supplement`→`foco`, `buzz`→`mais-vistos`; listas por secção → slug do `data-title` (`politica`, `economia`…); também `opiniao`, `ultimas`, `versa`, `multimedia` |
| `site_meta` | `section_slug`, `image.url`, `has_video` (ícone `.icon--video`) |
| `access` | ❌ sem marca (não há paywall) |
| `agencies` | ❌ a homepage não mostra a assinatura |

Resultado (homepage 2026-12-03): **61 peças** (52 notícias, 9 opinião), todas com ID, data e secção.
Excluídos: 0 (não havia branded nem /videos/ ligados no `<main>`). `/ultimas` usa os mesmos blocos: 22 peças.

## Artigo

| Campo | Fonte primária | Alternativa / nota |
|---|---|---|
| `canonical_url` | `link[rel=canonical]` | `og:url`, URL pedido |
| `site_article_id` | `meta iol:content` | URL |
| `title` | JSON-LD `headline` | `og:title`, `h1.block--post-title` |
| `lead` | `article .block--post-excerpt` | JSON-LD `description` |
| `authors`, `byline_raw` | **HTML** `article .block--post-author-name a` (URL `/perfil/<slug>/<id>`) | JSON-LD `author.name`, `meta iol:author`. O JSON-LD **erra na opinião** ("Redação SOL" em vez do colunista; `iol:author` vazio) → o HTML manda e o valor do JSON-LD fica em `site_meta.jsonld_author` |
| `agencies` | assinatura colectiva "SOL/Lusa" → autor "SOL/Lusa" + `agencies=["Lusa"]` | "(Lusa)" no fim do último parágrafo |
| `published_at` | JSON-LD `datePublished` (UTC, com ms) | `meta publish-date`, `time[datetime]` ("Thu Dec 03 15:24:15 WET 2026", hora local) |
| `updated_at` | JSON-LD `dateModified` | **None** se < `UPDATED_MIN_DELTA_S` (60 s) depois da publicação (o CMS grava ~2 s depois: `site_meta.cms_modified`) ou anterior à publicação (peça **agendada**: `site_meta.modified_before_publish`) |
| `section` / `subsection` | JSON-LD `BreadcrumbList` (posição 2) | `meta iol:section_parent`/`iol:section`, `.block--post-terms a` |
| `tags` | `meta iol:tags` (vírgulas), sem duplicados | `.block--group-tags a` |
| `piece_type` | secção `opiniao` → `opiniao`; tag "Entrevista(s)" → `entrevista`; resto `noticia` | `piece_type_raw` = secção, `tag:<x>` ou `artigo` (`iol:content_type`) |
| `access` | `free` (sem marca de paywall) | `premium` se JSON-LD `isAccessibleForFree=false` ou classe de paywall (`PREMIUM_CLASS_RE`) |
| `body`, `body_source` | **HTML** `#articleContent`: `p`, `h2`, `h3`/`h4`→`h3`, `li`, `blockquote` | — (o JSON-LD não tem `articleBody`) |
| `body_complete` | `True` se não houver paywall e o corpo não estiver vazio | — |
| `body[].links` | `a[href]` dos blocos, sem tracking (`utm_*`, `cta`…); links para `premium.iol.pt` ignorados | — |
| `embeds` | macros do CMS `<iol-<plataforma>-macro>`: `instagram` (`post-id` → `instagram.com/p/<id>/`), `youtube` (`video-id` → `watch?v=`); previstos `twitter`/`tiktok`; também `blockquote.twitter-tweet`/`instagram-media` e `iframe` | `block_index` = posição no corpo |
| `images` | `.block--group-media figure img` (principal) + `figure` no corpo; crédito em `figcaption.block--post-meta` (atributo `content` ou texto) | JSON-LD `image` (sem crédito) |
| `out_of_scope` | `/videos/` ou `iol:content_type` com "video" → `video`; secção `branded` → `patrocinado`; `iol:pub_tag` com patrocínio → `patrocinado`; `iol:episode`/`iol:programme_name` preenchidos → `podcast` | tag "Videocast": ver dúvidas |
| `site_meta` | `section_slug`, `ctags` (`iol:ctags`: secções a que a peça pertence, ex. `multimedia, internacional`), `category` (`meta category` = 1.ª tag), `content_type`, `image_name` (nome do ficheiro no JSON-LD, ex. `falcon.ap`), `columnist_description`, `programme_tag`, `jsonld_author`, `cms_modified`, `modified_before_publish`, `collective_byline` | |

**Limpeza do corpo** (`NOISE_CLASS_RE`): `.block--group-media` (imagem principal), `.block--destaque-fixo`
(outra notícia "fixa" no topo do texto), `.block--group-relacionados`/`artigos--relacionados` (os "Relacionados"
podem vir **dentro** do `#articleContent`, antes do 1.º parágrafo), publicidade (`.pub-outer-wrapper`,
`.iol-comercial-placement`) e as barras "Benefícios exclusivos? TORNE-SE PREMIUM". Parágrafos vazios e `<br>`
descartados. Parágrafos promocionais curtos com link (`PROMO_PARA_RE`: "Leia também", "Siga", "Também pode
ver/ouvir o podcast…"). O texto dos blocos junta as tags inline sem espaços parasitas (`<strong>x</strong>,` → `x,`).
**Opinião**: o último parágrafo curto todo em itálico é a apresentação do colunista ("*Empresário*") →
`site_meta.columnist_description`, fora do corpo. Fora do `<article>` ficam as tags ("Temas"), "Leia também" e
Taboola.

Resultados nas amostras: notícia Lusa 6b11899f (23 blocos, 4 h3, 663 palavras), opinião 6b11879e (10 blocos,
724), multimédia 6b0e986b (13 blocos, 442, 1 embed Instagram), edição semanal 6aff4f77 (16 blocos, 931; agendada
às 07:00 com `dateModified` na véspera), videocast 6b05b829 (22 blocos, 841, 1 embed YouTube). Zero links
inline nas 5 amostras.

## Paywall

- **Não há paywall nas amostras.** O "TORNE-SE PREMIUM" / "Benefícios exclusivos?" aponta para `premium.iol.pt`,
  a subscrição da Media Capital (benefícios e menos publicidade); não fecha artigos. A peça da edição semanal
  impressa ("Foco", 6aff4f77) também está aberta e completa.
- JSON-LD sem `isAccessibleForFree`; sem classes de paywall; nada no `_toolkitProps`.
- **Premium não é visível antes de abrir o artigo** (nem homepage, nem RSS, nem sitemaps têm marca).
- O parser está preparado: `isAccessibleForFree=false` ou classe de paywall → `access="premium"`; se o corpo tiver
  menos de `PREMIUM_MIN_WORDS` (150) palavras → `out_of_scope="premium_sem_texto_integral"`, `body=[]`,
  `body_complete=False` (testado com HTML sintético a partir da amostra).

## Fotografia

- Crédito em `figcaption.block--post-meta` (atributo `content` e texto): "AP", "Instagram" nas amostras; vazio na
  notícia Lusa. **Sem legenda**: o `alt` repete o título.
- `parse_credit`: agência conhecida (Lusa, EPA, AFP, Reuters, AP, Getty…) → `agency`; o resto → `photographers`
  ("Nome/Lusa", "EPA/NOME" → nome em Title Case). Redes sociais ("Instagram") → `agency` (origem), sem fotógrafo.
  Duas partes sem agência conhecida ("INE/Pordata") → só `credit_raw`.
- O nome do ficheiro (`jsonld:image.name`, ex. `falcon.ap`, `Rui-Armindo-Freitas`) às vezes traz a agência ou o
  retratado → `site_meta.image_name` (não usado como crédito).
- Opinião: sem imagem editorial (só o avatar do colunista) → `images=[]`.
- Imagens no corpo (`figure` dentro de `#articleContent`): suportadas, mas **sem amostra**.

## Descoberta: RSS, homepage e sitemaps

**robots.txt** (pedido em 2026-12-03): `User-agent: *` → `Disallow: /_preview`, `/search`, `/7811748`,
`/300x100`, `/320x50`, `/LDB1`. Bloqueia `OpenAI`, `ChatGPT-User`, `Googlebot-Bard`, `OpenAI-Crawler`, `GPTBot`,
`OAI-SearchBot` (`Disallow: /`). **Sem crawl-delay.** Sitemaps declarados: `/sitemap.xml`, `/sitemaps/news.xml`,
`/sitemaps/index.xml`, `/sitemaps/videos.xml`. Pedidos feitos: 12 (User-Agent `FactosBot/0.1`, ≥1 s de intervalo).

| Fonte | URL | Conteúdo | Janela | Entradas |
|---|---|---|---|---|
| Sitemap "principal" | `/sitemap.xml` | só a homepage e as páginas de secção (`changefreq=always`) | — | 13 |
| News sitemap | `/sitemaps/news.xml` | formato Google News, **vazio** | — | 0 |
| Índice | `/sitemaps/index.xml` | 1 filho: `item_1.xml` (`lastmod` actual) | — | 1 |
| Itens | `/sitemaps/item_1.xml` | **vazio** | — | 0 |
| Vídeos | `/sitemaps/videos.xml` | `/videos/<slug>/<id>` com `video:title`, `video:publication_date`, `video:tag` | ~1 mês | 33 (todos fora: `video`) |
| **RSS** | `/rss.xml` ("Últimas") | RSS 2.0: `title` (CDATA), `pubDate` (UTC), `guid`=`link`, `description` = `<img>` (elemento XML) + lead em CDATA com entidades HTML (`&#xe1;`). Sem autor nem categoria | ~25 h | 50 (8 opinião) |
| Página `/ultimas` | HTML, mesmos blocos da homepage | título, lead, secção | ~22 peças | 22 |

- **Os sitemaps de artigos estão vazios** (news e item_1) — não servem para descoberta enquanto assim estiverem.
  `parse_sitemap` já lê o formato (news:publication_date, news:title, lastmod) para quando forem preenchidos.
- **Cobertura** (homepage ~16:05, RSS ~16:45 UTC): todas as peças de hoje da homepage estão no RSS (30/30);
  homepage ∩ RSS = 32/61 — as restantes 29 são de dias anteriores (destaques antigos, "Mais vistos",
  multimédia), já fora da janela de 25 h do RSS. `/ultimas` ∩ RSS = 18/22 (as 4 são mais recentes que o RSS
  descarregado).
- Sem ID de autor nem assinatura no RSS/homepage: "SOL/Lusa" só aparece no artigo.

**Pontos de entrada recomendados** (formato de `backend/sources/seed.py`):

```python
{
    "slug": "sol", "name": "SOL", "base_url": "https://sol.iol.pt/",
    "parser_module": "sol", "min_delay_s": 1.0, "skip_premium_on_discovery": False,
    "entrypoints": [
        {"name": "rss", "kind": "feed", "url": "https://sol.iol.pt/rss.xml", "interval_s": 600},
        {"name": "homepage", "kind": "homepage", "url": "https://sol.iol.pt/", "interval_s": 1200},
        # Opcional: vigiar se o news sitemap volta a ter conteúdo (hoje vazio).
        {"name": "news-sitemap", "kind": "sitemap_news", "url": "https://sol.iol.pt/sitemaps/news.xml",
         "interval_s": 3600},
    ],
},
```
- RSS como fonte principal (≈2 peças/hora, janela de 25 h: 10 min sobra). Homepage a cada 20 min como sinal
  editorial (`zone`, `rank`) e para apanhar peças antigas re-destacadas.
- `/ultimas` (kind `homepage`) é redundante com o RSS; serve de alternativa se o RSS falhar.
- `skip_premium_on_discovery=False`: não há marca de premium na descoberta (nem paywall).

## Limitações e casos por validar

- **Sem amostra premium/paywall** (não parece existir); a detecção é especulativa (`isAccessibleForFree`,
  `PREMIUM_CLASS_RE`).
- **Sem amostras** de: entrevista (tag "Entrevista"), branded (`/branded/`), Full Power, galeria, live blog,
  imagens/legendas no corpo, tweets e outras macros `iol-*-macro` (nomes de atributo de `twitter`/`tiktok`
  adivinhados), notícia actualizada depois de publicada (`dateModified` > 60 s).
- `has_video` na homepage é pouco fiável: o ícone aparece em quase todos os blocos de certas zonas (`grelha-2`,
  `grelha-3`, `multimedia`), mesmo em peças sem vídeo.
- Zona por secção (`section--four/five`): a lista "Política" inclui peças de Internacional (parece uma lista de
  "mais lidas" numerada com `.block--query-index`); fica com o slug do título.
- `piece_type`: sem marca estrutural (`iol:content_type` é sempre `artigo`); só secção e tags.
- O ID do autor existe no URL do perfil (`/perfil/<slug>/<id>`); não há campo próprio no contrato (fica no `url`).
- Datas na homepage sem hora fora da lista "Últimas" (só a data do URL).

## Dúvidas para decisão humana

1. **Multimédia** (`/multimedia/…`): peças curtas de texto à volta de um vídeo (ex.: 442 palavras + Instagram). Ficam
   **dentro** (não é "vídeo puro"). Confirmar.
2. **Textos de videocast** (tag "Videocast", ex. "Mulheres às Direitas: Episódio 11…", 841 palavras): resumo
   editorial de um programa do próprio jornal. Ficam **dentro** com `site_meta.programme_tag`;
   `PROGRAMME_ARTICLES_IN_SCOPE=False` exclui-os como `podcast`.
3. **Full Power** (`/full-power`): secção sem amostra; pode ser conteúdo de parceria. Fica dentro até haver amostra.
4. **Zona VERSA** na homepage: aponta para uma peça do SOL (`/internacional/…`), não para a revista; fica dentro.
5. Encartes (PDF de suplementos comerciais) ficam de fora por não serem URLs de artigo.

## Por fazer
- Amostras de entrevista, branded, Full Power, galeria, imagens no corpo, tweet embebido e notícia actualizada.
- Vigiar `sitemaps/news.xml` e `item_N.xml`: se passarem a ter artigos, trocar o RSS por eles como fonte principal.
- Confirmar com o site (ou mais amostras) que não há conteúdo fechado a assinantes.
- Adicionar o SOL ao `seed.py` e à tabela de parsers em `docs/features/parsers.md` (não feito nesta sessão).

## Histórico
- 2026-12-03 — Parser v1 (contrato v2.2): homepage, /ultimas, RSS, sitemaps (vazios + vídeos), 5 artigos.
  Fixtures `backend/tests/fixtures/sol_*`, 30 testes em `backend/tests/test_parser_sol.py`.
