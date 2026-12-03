# Front-end — Documentação

> Estado: ⚠️ parcial  ·  Última actualização: 2026-12-03

## Visão geral
Página "todo-terreno" para perceber o que está a acontecer na actualidade, a partir de tudo o que foi recolhido:
histórias do momento, quem está nas notícias, temperatura dos temas, últimas por meio, números do arquivo, detalhe de
cada notícia/entidade/tema e arquivo pesquisável. React 19 + Vite, sem dependências extra (router por hash, gráficos SVG).

## Decisão: notícias ou factos?
A unidade principal é a **história**: notícias da janela `front.window_h` (24h) agrupadas quando estão no mesmo
cluster de duplicados ou partilham entidades salientes (pessoas, partidos, instituições…; ≥ `front.story_min_shared`
e sobreposição pesada pelo IDF ≥ `front.story_min_similarity`). A história mostra a notícia-líder e as dos outros meios
("Também"). Os "factos" (timelines das entidades) ainda não existem; entram quando houver enriquecimento.

## Funcionalidades

### Homepage (`#/`)
- **Pulso**: notícias na janela, histórias com várias notícias, entidade mais citada, arquivo, entidades.
- **Agora**: histórias ordenadas por actualidade (meia-vida `front.story_half_life_h`) × cobertura
  (`front.story_weight_coverage`) × temperatura do tema (`front.story_weight_temperature`) × destaque na homepage
  (`front.story_weight_homepage`). Agrupamento guloso não transitivo (evita histórias-gigante).
- **Quem está nas notícias**: entidades com mais notícias na janela, variação face à janela anterior, tom das menções.
  Excluídos: tipos `front.entity_exclude_types` (meios) e menções só com papéis `front.entity_exclude_roles` (autor).
- **Onde**: locais mais citados.
- **Temperatura dos temas**: barra, sparkline do histórico (`TopicTemperature`), notícias na janela / 72h, meios.
- **Últimas por meio**: JN, Público, Observador (`front.latest_per_site`).
- **Números**: tom (positivas/neutras/negativas), IA (com/sem), tipo de peça, notícias por dia por meio.
- **Adicionado/alterado em**: 2026-10-13.

### Indicadores derivados
- **Tom da notícia**: a análise não tem sentimento global. Média do sentimento por entidade (sem locais;
  `sentiment_score` ou ±1/0); positivo/negativo além de ±`front.tone_threshold` (0,25).
- **Com IA**: `ai_indicator.score` ≥ `front.ai_threshold` (50). Indicador do LLM de análise, não veredicto.

### Detalhe da notícia (`#/noticia/<id>`)
Resumo, entidades com papel/tom/justificação, locais, fontes citadas, texto integral, versões, duplicados (mesmo texto
de origem), **mesmo tema** e **outros temas, mesmas pessoas** (entidades partilhadas pesadas pelo IDF, ≥
`front.story_min_shared`), link para o original.

#### Marcações no texto (implementado)
- **O quê**: no texto da notícia, cada entidade aparece sublinhada onde é referida, com a cor do papel principal
  (vermelho = visado/acusado/vítima, verde = fonte/citado/entrevistado/autor de opinião, pontilhado = mencionado; tooltip
  com papéis e tom; link para a entidade), e o trecho de onde saiu cada **fonte citada** fica realçado (tooltip com o
  tipo e o nome). Legenda com interruptores para ligar/desligar entidades e fontes. A tabela "Quem aparece e como" mostra
  quantas vezes cada entidade aparece no texto; as fontes cujo excerto não se encontra ficam com "(não encontrado no texto)".
- **Como** (`backend/api/annotate.py`, campo `text_marks` do detalhe): procura sem acentos nem maiúsculas o
  `name_in_text`, o nome canónico e os aliases; siglas curtas (CP, IL, PS) só em maiúsculas e como palavra inteira;
  pessoas também pelo apelido (≥4 letras, com maiúscula, único entre as pessoas da notícia); o nome mais comprido ganha
  ("Infraestruturas de Portugal" em vez de "Portugal"). Fontes: o `excerpt`, partido nas reticências, cada parte com
  pelo menos `front.annotate_min_excerpt` (15) caracteres.
- **Limitação**: os papéis são da notícia inteira; a análise não diz que frase justifica cada papel, por isso a marca
  mostra onde a entidade aparece, não a prova do papel. Para isso seria preciso mudar o prompt (evidência por papel).
- **Adicionado/alterado em**: 2026-12-03.

### Entidade (`#/entidade/<id>`) e tema (`#/tema/<id>`)
Entidade: notícias, tom das menções, por meio, série diária (`front.entity_days`), papéis, cargos, entidades que
aparecem com ela, temas. Tema: caminho, temperatura e histórico, série diária, subtemas (incluídos nas contagens),
edições, entidades, notícias.

### Arquivo (`#/arquivo`) e pesquisa
Tabela paginada com filtros (título, meio, tipo de peça, datas, tema, entidade). Pesquisa rápida no cabeçalho
(entidades e aliases, temas, títulos).


### Pesquisa (Typesense)
- **O quê**: a pesquisa do cabeçalho e do selector de entidades (`/api/front/search/?q`) usa o **Typesense**: ignora
  acentos ("andre" → André Ventura, "luis montenegro" → Luís Montenegro), tolera erros ("montenrgro" → Luís Montenegro)
  e procura por prefixo enquanto se escreve. Entidades por nome e aliases (nome pesa 2×, desempate pelo nº de menções),
  temas (desempate pela temperatura) e títulos (desempate pela data). A resposta traz `engine` (`typesense`/`postgres`).
- **Índice** (`backend/api/search.py`): coleções `factos_entities`, `factos_topics`, `factos_articles`
  (`TYPESENSE_PREFIX`). A tarefa `api.tasks.sync_search` (2 min, fila `maintenance`) faz upsert de todas as entidades e
  temas e das notícias novas ou com versão nova; fundidas e notícias não activas filtram-se na pesquisa.
  `manage.py search_reindex` apaga e reconstrói tudo (`--sync` só sincroniza); ~2 s para 4 mil entidades e mil notícias.
- **Fallback**: se o Typesense falhar (ou `search.enabled=false`, ou sem `TYPESENSE_API_KEY`), a pesquisa volta ao
  Postgres (`icontains`, sem tolerância a erros nem a acentos) e o erro fica no log.
- **Parâmetros**: `search.num_typos` (2), `search.min_len_1typo` (4), `search.min_len_2typo` (7), `search.*_limit`,
  `search.timeout_s`, `search.import_batch`.
- **Adicionado/alterado em**: 2026-12-03.
### Comparar (`#/comparar`, `#/comparar/<id>`)
Comparação de entidades lado a lado (`pages/Compare.tsx`); mínimo, máximo, período por omissão e máximo de dias vêm
de `limits` (`/compare/` e `/comparisons/`, parâmetros `compare.*`) e o tom médio é pintado com `thresholds.tone`. Estado no URL (`?e=12,34&days=30` ou
`since`/`until`), actualizado com `replaceRoute` (sem scroll nem histórico), por isso partilhável. Topo: análises
guardadas no backoffice (`/api/front/comparisons/`); selector de entidades (pesquisa `/api/front/search/`, chips,
máx. 6) e de período (7/30/90 dias ou datas). Resultados (`/api/front/compare/`): quota de atenção, cabeçalho por
entidade (notícias, quota, tom médio −1..+1), série diária sobreposta (SVG, hover), tom, tabela meio × entidade, temas
partilhados e de cada um, tipo de peça/papéis/cargos, pares e notícias com várias. Cor por entidade (`--cmp-0…5`,
≥ 4,5:1 sobre o papel) + traço distinto na série. Selector de período partilhado em `components/PeriodPicker.tsx`
(presets acima de `max_days` escondidos). `#/comparar/<id>` mostra uma análise guardada com "Editar esta
comparação". A página de entidade tem "Comparar com…".

### Iguais (`#/iguais`)
Notícias iguais entre meios (`pages/Sharing.tsx`, `/api/front/sharing/`), a partir dos clusters de duplicados
(MinHash ≥ `duplicates.threshold`). Período no URL (`?days=` ou `since`/`until`). Resumo (% de notícias com uma igual
noutro meio, notícias iguais, grupos, origem Lusa/agência/comunicado/desconhecida, nota sobre o método); por meio
(% partilhada, originais vs réplicas); matriz meio × meio em heatmap (lê-se por linha: % das notícias de A que também
saíram em B, assimétrica; em pequeno a similaridade média); grupos mais recentes com o original e a % de igualdade de
cada réplica.

### Meios dinâmicos
Os meios mostrados vêm de `/api/front/sites/` (só `Site.active`; `listed` = mais de `front.site_min_articles`
notícias), carregados uma vez pelo hook `useSites()` (`frontend/src/sites.ts`): cabeçalho, filtro "Meio" do Arquivo e
tabela meio × entidade do Comparar. A homepage recebe `latest_by_site` já filtrado (activos + listed) e só o ordena.
`format.ts` `SITES` fica com os rótulos curtos e a ordem editorial (`SITE_ORDER`); o nome oficial vem da API.

### Acesso
Público, sem login (desde 2026-11-30). Os endpoints `/api/front/*` herdam de `front.PublicView` (`AllowAny`, sem
autenticação, para um token antigo ou uma sessão do admin nunca darem 401/403). O resto da API (`/api/`, backoffice)
continua autenticado.

## Endpoints
`backend/api/front.py`, só leitura, públicos:
- `GET /api/front/overview/` — tudo da homepage. Pré-calculado pela tarefa periódica `api.tasks.warm_front_overview`
  (60 s, fila `maintenance`), guardado por 2 × `cache.front_s`.
- `GET /api/front/articles/?q&site&topic&entity&piece_type&since&until&limit&offset`
- `GET /api/front/articles/<id>/`, `/api/front/entities/<id>/`, `/api/front/topics/<id>/`, `/api/front/search/?q`
- `GET /api/front/compare/?e&days|since&until`, `/api/front/comparisons/` (`{limits, results}`), `/api/front/comparisons/<id>/`
- `GET /api/front/sites/`, `/api/front/sharing/?days|since&until`

## Ficheiros-chave
`backend/api/front.py`, `backend/api/tasks.py`, `backend/tests/test_front.py` (11 testes);
`frontend/src/{App.tsx, api.ts, router.ts, types.ts, format.ts, styles.css}`, `frontend/src/pages/*`, `frontend/src/components/ui.tsx`.

## Por fazer
- Rever com o utilizador a afinação das histórias e do tom (limiares em parâmetros).
- Filtro por tom/IA no arquivo (hoje só visível).
- Timeline das entidades quando houver enriquecimento.
- Estatísticas de estudo: fontes anónimas por meio, volatilidade/edições, notícias apagadas, exportação.

## Notas e limitações
- **Meios**: quais aparecem vem da API (meios activos no backoffice, ver "Meios dinâmicos"); `format.ts` (`SITES`,
  `SITE_ORDER`) dá o rótulo curto e a ordem, e `styles.css` a cor (`--<slug>`, `.site-<slug>`). Um meio novo sem estas
  entradas aparece no fim, com rótulo derivado do slug e sem cor.
- Uso interno. Fontes (Newsreader, Instrument Sans, JetBrains Mono) via Google Fonts.
- O overview a frio leva ~12 s na BD em Docker local; por isso é pré-calculado.
