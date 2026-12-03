"""Marcações no texto da notícia: onde aparece cada entidade e de onde foi tirada cada fonte citada.

- Entidades: todas as ocorrências do nome no texto (`name_in_text` da análise, nome canónico e aliases), sem acentos nem
  maiúsculas; siglas curtas em maiúsculas ("CP", "IL", "PS") só com as mesmas maiúsculas, para não apanhar palavras.
  Pessoas também pelo apelido ("Trump", "Zelensky"), se tiver ≥ `SURNAME_MIN_LEN` letras, começar por maiúscula no
  texto e não for o apelido de outra pessoa da mesma notícia.
  Os papéis e o tom são da notícia inteira (a análise não diz que frase justifica cada papel).
- Fontes: o `excerpt` da fonte (texto citado da notícia), partido nas reticências; cada parte com pelo menos
  `front.annotate_min_excerpt` caracteres é procurada no parágrafo. Fontes sem nenhuma parte encontrada ficam com
  `located=False` (o modelo parafraseou ou o texto mudou noutra versão).

Saída por parágrafo (o texto é partido em linhas como no front-office): segmentos `{"t", "e", "s"}` com o índice da
entidade (ou None) e a lista de índices das fontes que cobrem esse troço.
"""

from __future__ import annotations

import re
import unicodedata

QUOTES = str.maketrans({"“": '"', "”": '"', "«": '"', "»": '"', "„": '"', "‘": "'", "’": "'", " ": " "})


def fold(text: str) -> str:
    """Minúsculas sem acentos, com o MESMO comprimento do original (as posições batem certo)."""
    out = []
    for ch in text.translate(QUOTES):
        base = unicodedata.normalize("NFD", ch)[0].lower()
        out.append(base if len(base) == 1 else ch)
    return "".join(out)


SURNAME_MIN_LEN = 4


def _surnames(entities: list[dict], first_idx: dict[int, int]) -> dict[int, str]:
    """Índice da entidade → apelido, só para pessoas com apelido único na notícia."""
    seen: dict[str, set[int]] = {}
    for e in entities:
        if e.get("type") != "pessoa":
            continue
        for name in {e.get("name") or "", e.get("name_in_text") or ""}:
            parts = name.split()
            if len(parts) >= 2 and len(parts[-1]) >= SURNAME_MIN_LEN:
                seen.setdefault(fold(parts[-1]), set()).add(first_idx[e["id"]])
    return {next(iter(ids)): s for s, ids in seen.items() if len(ids) == 1}


def _is_acronym(term: str) -> bool:
    return len(term) <= 4 and term.isupper()


def _entity_spans(par: str, folded: str, terms: dict[int, set[str]],
                  surnames: dict[int, str] | None = None) -> list[tuple[int, int, int]]:
    cands = []
    for idx, sur in (surnames or {}).items():
        for m in re.finditer(rf"(?<!\w){re.escape(sur)}(?!\w)", folded):
            if par[m.start()].isupper():   # "Trump", não "trump" a meio de outra palavra/uso comum
                cands.append((m.start(), m.end(), idx))
    for idx, ts in terms.items():
        for term in ts:
            term = term.strip()
            if len(term) < 2:
                continue
            hay, needle = (par, term) if _is_acronym(term) else (folded, fold(term))
            for m in re.finditer(rf"(?<!\w){re.escape(needle)}(?!\w)", hay):
                cands.append((m.start(), m.end(), idx))
    # Mais compridas primeiro ("Infraestruturas de Portugal" ganha a "Portugal"); sem sobreposições.
    cands.sort(key=lambda c: (-(c[1] - c[0]), c[0]))
    taken: list[tuple[int, int, int]] = []
    for c in cands:
        if all(c[1] <= t[0] or c[0] >= t[1] for t in taken):
            taken.append(c)
    return sorted(taken)


def _excerpt_parts(excerpt: str, min_len: int) -> list[str]:
    parts = re.split(r"\.\.\.|…|\[\.\.\.\]|\(\.\.\.\)", fold(excerpt))
    return [p.strip(" \"'.,;:") for p in parts if len(p.strip(" \"'.,;:")) >= min_len]


def annotate(text: str, entities: list[dict], aliases: dict[int, list[str]], sources: list[dict],
             min_excerpt: int = 15) -> dict:
    """`entities`: as do detalhe (com id, name, name_in_text); `aliases`: entity_id → aliases."""
    terms: dict[int, set[str]] = {}
    first_idx: dict[int, int] = {}
    for i, e in enumerate(entities):
        idx = first_idx.setdefault(e["id"], i)
        terms.setdefault(idx, set()).update({e.get("name_in_text") or "", e.get("name") or "",
                                             *aliases.get(e["id"], [])})
    surnames = _surnames(entities, first_idx)
    counts = [0] * len(entities)
    located = [False] * len(sources)
    paragraphs = []
    for par in [p for p in re.split(r"\n+", text or "")]:
        folded = fold(par)
        ents = _entity_spans(par, folded, terms, surnames)
        for _, _, idx in ents:
            counts[idx] += 1
        srcs: list[tuple[int, int, int]] = []
        for si, s in enumerate(sources):
            for part in _excerpt_parts(s.get("excerpt") or "", min_excerpt):
                pos = folded.find(part)
                if pos >= 0:
                    srcs.append((pos, pos + len(part), si))
                    located[si] = True
        cuts = sorted({0, len(par), *[x for a, b, _ in ents + srcs for x in (a, b)]})
        segs = []
        for a, b in zip(cuts, cuts[1:]):
            if a == b:
                continue
            e = next((idx for s0, s1, idx in ents if s0 <= a and b <= s1), None)
            s = [si for s0, s1, si in srcs if s0 <= a and b <= s1]
            if segs and segs[-1]["e"] == e and segs[-1]["s"] == s and e is None:
                segs[-1]["t"] += par[a:b]   # junta troços sem marcação
            else:
                segs.append({"t": par[a:b], "e": e, "s": s})
        paragraphs.append(segs)
    return {"paragraphs": paragraphs, "entity_counts": counts, "sources_located": located}
