"""Marcações de entidades e fontes no texto da notícia (api/annotate.py e o detalhe /api/front/articles/<id>/)."""

import pytest

from api.annotate import annotate, fold
from tests.test_analysis import fake  # noqa: F401

TEXT = ("Como o PÚBLICO noticiou, a CP suprimiu um comboio entre Casa Branca e Beja.\n"
        "No documento, os liberais assinalam que “os passageiros afectados ficaram duas horas à espera”, "
        "diz a Iniciativa Liberal. A IL quer ouvir a Infraestruturas de Portugal sobre o CPLP e o ciclo.")
ENTS = [
    {"id": 1, "name": "Comboios de Portugal", "name_in_text": "CP"},
    {"id": 2, "name": "Iniciativa Liberal", "name_in_text": "Iniciativa Liberal"},
    {"id": 3, "name": "Público", "name_in_text": "PÚBLICO"},
    {"id": 4, "name": "Infraestruturas de Portugal", "name_in_text": "Infraestruturas de Portugal"},
    {"id": 5, "name": "Portugal", "name_in_text": "Portugal"},
]
SOURCES = [
    {"type": "documento", "excerpt": "os passageiros afectados ficaram duas horas à espera"},
    {"type": "outro_meio", "excerpt": "Como o Público noticiou... suprimiu um comboio entre Casa Branca"},
    {"type": "oficial", "excerpt": "uma frase que o modelo parafraseou e não existe"},
]


def flat(paragraphs):
    return [(seg["t"], seg["e"], tuple(seg["s"])) for par in paragraphs for seg in par]


def test_fold_mantem_o_comprimento():
    s = "Á “PÚBLICO” ção"
    assert len(fold(s)) == len(s) and fold(s) == 'a "publico" cao'


def test_entidades_siglas_aliases_e_sem_sobreposicao():
    r = annotate(TEXT, ENTS, {2: ["IL"]}, SOURCES)
    marked = [(t, e) for t, e, _ in flat(r["paragraphs"]) if e is not None]
    assert ("CP", 0) in marked and ("IL", 1) in marked and ("Iniciativa Liberal", 1) in marked
    assert ("Infraestruturas de Portugal", 3) in marked and not any(e == 4 for _, e in marked)  # o mais comprido ganha
    assert not any(t == "CP" and "CPLP" in t for t, _ in marked)   # sigla só como palavra inteira
    assert r["entity_counts"][:3] == [1, 2, 1]
    # O texto reconstruído é igual ao original, parágrafo a parágrafo.
    assert "\n".join("".join(s["t"] for s in par) for par in r["paragraphs"]) == TEXT


def test_fontes_localizadas_com_aspas_e_reticencias():
    r = annotate(TEXT, ENTS, {}, SOURCES)
    assert r["sources_located"] == [True, True, False]
    src0 = "".join(t for t, _, s in flat(r["paragraphs"]) if 0 in s)
    assert src0 == "os passageiros afectados ficaram duas horas à espera"
    # A parte "Como o Público noticiou" cobre a entidade Público: o segmento tem as duas marcas.
    assert any(t == "PÚBLICO" and e == 2 and 1 in s for t, e, s in flat(r["paragraphs"]))


@pytest.mark.django_db
def test_detalhe_traz_as_marcas(seeded, fake):
    from rest_framework.test import APIClient

    from tests.test_front import analysed
    from tests.test_analysis import OBS, ent, theme

    art = analysed(fake, OBS, entities=[ent("Ana Costa")], themes=[theme(["Política"])])
    d = APIClient().get(f"/api/front/articles/{art.pk}/").json()
    assert isinstance(d["text_marks"], list) and all("mentions_in_text" in e for e in d["entities"])
    import re

    assert ["".join(s["t"] for s in par) for par in d["text_marks"]] == re.split(r"\n+", d["text"])


def test_pessoas_tambem_pelo_apelido_unico():
    text = "Donald Trump falou. Depois Trump insistiu e Zelensky respondeu; o trump de cartas não conta. Costa e Costa."
    ents = [{"id": 1, "name": "Donald Trump", "name_in_text": "Donald Trump", "type": "pessoa"},
            {"id": 2, "name": "Volodymyr Zelensky", "name_in_text": "Volodymyr Zelensky", "type": "pessoa"},
            {"id": 3, "name": "António Costa", "name_in_text": "António Costa", "type": "pessoa"},
            {"id": 4, "name": "Ana Costa", "name_in_text": "Ana Costa", "type": "pessoa"},
            {"id": 5, "name": "Amazon Web", "name_in_text": "Amazon Web", "type": "empresa"}]
    r = annotate(text, ents, {}, [])
    marked = [(t, e) for t, e, _ in flat(r["paragraphs"]) if e is not None]
    assert marked == [("Donald Trump", 0), ("Trump", 0), ("Zelensky", 1)]   # "Costa" é ambíguo; "trump" minúsculo não

