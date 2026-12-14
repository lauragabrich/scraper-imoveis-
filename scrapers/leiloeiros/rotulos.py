"""
Descrições escritas como ficha ("Área útil: 48,00 m²", "Matrícula: nº 76.047 – 1º Cartório", "Ocupação: Ocupado").

O extrator geral (comum.extrair_do_texto) procura as informações em texto corrido e perde parte das fichas.
Aqui cada rótulo é lido com o seu valor. Só preenche o que está vazio. Usado pelos leitores de sites que
escrevem a descrição assim (globoleiloes, d1lance, leje).
"""
from __future__ import annotations

import re

from .comum import hectares_decimais, num_br

_N = r"(\d[\d.]*(?:,\d+)?)"
_UN = r"\s*(m²|m2\b|metros quadrados|ha\b|hectares?)"
_SEP = r"\s*[:–-]\s*(?:aprox\w*\.?\s*|cerca de\s*)?"
_AREAS = {
    "area_privativa": r"[áa]rea (?:real )?(?:[úu]til|privativa)(?: (?:real|total|constru[íi]da))?",
    "area_construida": r"[áa]rea (?:total )?(?:constru[íi]da|edificada)(?: total)?",
    "area_terreno": r"[áa]rea (?:total )?(?:do |de )?(?:terreno|lote)",
    "area_total": r"[áa]rea (?:real )?total",
}
_AREA_COMUM = r"[áa]rea (?:real )?(?:de uso )?comum"


def _area(rotulo: str, t: str) -> float | None:
    m = re.search(r"\b" + rotulo + _SEP + _N + _UN, t, re.I)
    if not m or not num_br(m.group(1)):
        return None
    valor = num_br(m.group(1))
    return round(valor * 10000, 2) if m.group(2).lower().startswith("h") else valor


def sem_falso_onus(descricao: str | None, pagamento: str | None = None) -> tuple[str, str]:
    """Textos para o extrator geral sem as frases que ele tomaria por ônus do imóvel:
    'sendo ônus do interessado verificar...' (obrigação), 'eventuais ônus e outros débitos' (regra geral), 'conforme auto de penhora e avaliação' (documento) e, nas condições de pagamento, 'o bem penhorado'
    e 'garantido por hipoteca do próprio bem' (regras do parcelamento)."""
    d = re.sub(r"(?i)\b[ôo]nus (?=d[oe] (?:interessado|arrematante|comprador|licitante))", "responsabilidade ", descricao or "")
    d = re.sub(r"(?i)\beventuais [ôo]nus e (?:outros )?", "eventuais ", d)
    d = re.sub(r"(?i)\b(auto|laudo)s? de penhora(?: e (?:de )?avalia[çc][ãa]o)?", r"\1 de avaliação", d)
    p = re.sub(r"(?i)\bbem penhorado\b", "bem", pagamento or "")
    p = re.sub(r"(?i)\bhipotec\w+", "garantia", p)
    return d, p


def completar_pelos_rotulos(linha: dict, texto: str | None) -> dict:
    """Chamar depois de completar_pelo_texto. texto = descrição sem HTML."""
    t = hectares_decimais(re.sub(r"\s+", " ", texto or ""))
    for campo, rotulo in _AREAS.items():
        if linha.get(campo) is None:
            linha[campo] = _area(rotulo, t)
    comum = _area(_AREA_COMUM, t)                   # "Área comum: 24,93 m² Área total: 72,93 m²"
    if comum and linha.get("area_total_texto") == comum:
        linha["area_total_texto"] = None
    if not linha.get("matricula_texto"):
        m = re.search(r"\bmatr[íi]culas?(?: imobili[áa]ria)?(?: n[º°o.]*)?\s*:\s*(?:\(i\)\s*)?(?:n[º°o.]*\s*)?(\d[\d.]*)", t, re.I)
        if m:
            linha["matricula_texto"] = m.group(1).replace(".", "")
    if not linha.get("inscricao_iptu"):
        m = re.search(r"\b(?:cadastro municipal|contribuinte(?:/incra)?|inscri[çc][ãa]o (?:municipal|imobili[áa]ria|cadastral)"
                      r"(?: \(iptu\))?)(?: n[º°o.]*)?\s*:\s*(?:n[º°o.]*\s*)?(\d[\d.\-/]*\d)", t, re.I)
        if m:
            linha["inscricao_iptu"] = m.group(1)
    if linha.get("ocupado") is None:
        m = re.search(r"\b(?:ocupa[çc][ãa]o|status|situa[çc][ãa]o)\s*:\s*(desocupad|vag[oa]|ocupad|alugad|locad)", t, re.I)
        if m:
            linha["ocupado"] = not re.match(r"desocupad|vag", m.group(1), re.I)
    return linha
