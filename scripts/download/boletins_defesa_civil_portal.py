"""Notícias da categoria Defesa Civil do portal da prefeitura e série de
desabrigados/desalojados dos boletins de atualização — rodada A41.

Listagem: /portal/noticias/3/{pagina}/{categoria}/0/0/0 (categoria 36 = Defesa
Civil em Uruguaiana); cada notícia: /portal/noticias/0/3/{id}/{slug}/. A data
vem da própria notícia ("13 OUT 2026"); o texto fica em
div.ntc_cont_descricao_noticia.

Boletim = título com "desabrigados" ou "desalojados". Do texto saem, por
expressão regular: desabrigados, desalojados, total fora de casa (e famílias,
quando há), nível do rio informado (m) e o dia a que o boletim se refere
("nesta terça-feira (13/10)"). Sem número explícito, o campo fica vazio.

Dados pessoais: nada de nome, endereço ou foto. O texto bruto é gravado sem a
linha "Autor:" e sem links de foto; os produtos só têm data, título, link e os
números agregados.

Coleta: 2 s de pausa, agente identificado, robots.txt respeitado, cache em
data/raw/cache_portal_municipal/.

Gera:
    data/raw/noticias-defesa-civil_portal-municipal_atual_texto.jsonl (+ .json)
    data/processed/noticias-defesa-civil_portal-municipal_atual_lista.csv (+ .json)
    data/processed/desabrigados-desalojados_portal-municipal_serie_boletim.csv (+ .json)

Uso:
    python scripts/download/boletins_defesa_civil_portal.py --portal https://www.uruguaiana.rs.gov.br --categoria 36
"""

import argparse
import hashlib
import html
import json
import logging
import re
import time
import urllib.robotparser as rp
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

RAIZ = Path(__file__).resolve().parents[2]
CACHE = RAIZ / "data" / "raw" / "cache_portal_municipal"
UA = {"User-Agent": "uruguaiana-clima-saude/0.1 (coleta de atos publicos para pesquisa academica; python-requests)"}
PAUSA_S = 2.0
MESES = {"JAN": 1, "FEV": 2, "MAR": 3, "ABR": 4, "MAI": 5, "JUN": 6, "JUL": 7, "AGO": 8, "SET": 9, "OUT": 10, "NOV": 11, "DEZ": 12}
_ultimo = [0.0]


class Recusa(RuntimeError):
    pass


def obter(s: requests.Session, url: str) -> str:
    arq = CACHE / (hashlib.sha1(url.encode()).hexdigest() + ".html")
    if arq.exists():
        return arq.read_text(encoding="utf-8")
    espera = PAUSA_S - (time.monotonic() - _ultimo[0])
    if espera > 0:
        time.sleep(espera)
    r = s.get(url, timeout=90)
    _ultimo[0] = time.monotonic()
    if r.status_code in (401, 403, 429):
        raise Recusa(f"{r.status_code} em {url}")
    r.raise_for_status()
    CACHE.mkdir(parents=True, exist_ok=True)
    arq.write_text(r.text, encoding="utf-8")
    return r.text


def limpar(h: str) -> str:
    h = re.sub(r"<\s*(br|/p|/div|/li)[^>]*>", "\n", h, flags=re.I)
    t = html.unescape(re.sub(r"<[^>]+>", " ", h))
    return re.sub(r"[ \t\xa0]+", " ", re.sub(r"\n\s*\n+", "\n", t)).strip()


EXTENSO = {"nenhum": 0, "nenhuma": 0, "um": 1, "uma": 1, "dois": 2, "duas": 2, "três": 3, "tres": 3, "quatro": 4,
           "cinco": 5, "seis": 6, "sete": 7, "oito": 8, "nove": 9, "dez": 10}
N = r"(\d[\d.]*|nenhum[a]?|uma?|dois|duas|tr[êe]s|quatro|cinco|seis|sete|oito|nove|dez)"


def num(s: str | None) -> int | None:
    if s is None:
        return None
    s = s.lower()
    return EXTENSO[s] if s in EXTENSO else int(s.replace(".", ""))


def extrair_boletim(texto: str, publicada: date) -> dict:
    """Números do momento do boletim. Frases retrospectivas ("chegou a ter N pessoas
    fora de casa", "no pico") não contam como valor do dia."""
    t = re.sub(r"\s+", " ", texto)
    t = re.sub(r"(chegou a ter|no pico[^.]*)[^.]*\.", " ", t, flags=re.I)

    def primeiro(*rxs):
        for rx in rxs:
            m = re.search(rx, t, re.I)
            if m:
                return m
        return None

    fam = r"(?:\s*\((\d+|uma?)\s+fam[íi]lias?\))?"
    m_dab = primeiro(N + r"\s+(?:pessoas\s+)?desabrigad[oa]s?" + fam)
    zero_dab = re.search(r"n[ãa]o\s+(?:registra|h[áa]|tem)\s+desabrigad", t, re.I)
    m_dal = primeiro(N + r"\s+(?:pessoas\s+)?desalojad[oa]s?" + fam)
    m_tot = primeiro(r"totaliza(?:ndo|m)?\s+([\d.]+)\s+pessoas" + fam,
                     r"configura\s+([\d.]+)\s+pessoas" + fam,
                     r"([\d.]+)\s+pessoas" + fam + r"\s+fora\s+de\s+(?:suas\s+)?casas?")
    m_rio = primeiro(r"(?:rio\s+uruguai|medi[çc][ãa]o)[^.]{0,120}?(\d{1,2},\d{1,2})\s*m(?:etros)?\b")
    m_ref = primeiro(r"\((\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\)")
    ref = None
    if m_ref:
        ano = int(m_ref.group(3)) if m_ref.group(3) else publicada.year
        ano = ano + 2000 if ano < 100 else ano
        try:
            ref = date(ano, int(m_ref.group(2)), int(m_ref.group(1)))
            if ref > publicada and ref.month == 12 and publicada.month == 1:
                ref = ref.replace(year=ref.year - 1)
        except ValueError:
            ref = None
    m_hora = primeiro(r"avalia[çc][ãa]o\s+das\s+(\d{1,2}h\d{0,2})")
    dab = 0 if zero_dab and not m_dab else (num(m_dab.group(1)) if m_dab else None)
    dal = num(m_dal.group(1)) if m_dal else None
    tot = num(m_tot.group(1)) if m_tot else None
    return {
        "data_referencia": (ref or publicada).isoformat(),
        "data_referencia_origem": "texto" if ref else "data de publicação",
        "desabrigados": dab,
        "familias_desabrigadas": num(m_dab.group(2)) if m_dab and m_dab.group(2) else None,
        "desalojados": dal,
        "familias_desalojadas": num(m_dal.group(2)) if m_dal and m_dal.group(2) else None,
        "fora_de_casa": tot if tot is not None else (dab + dal if dab is not None and dal is not None else None),
        "fora_de_casa_origem": "texto" if tot is not None else ("soma" if dab is not None and dal is not None else None),
        "familias_fora_de_casa": num(m_tot.group(2)) if m_tot and m_tot.group(2) else None,
        "nivel_rio_m": float(m_rio.group(1).replace(",", ".")) if m_rio else None,
        "hora_leitura_rio": m_hora.group(1) if m_hora else None,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Notícias da Defesa Civil e série de desabrigados/desalojados.")
    ap.add_argument("--portal", default="https://www.uruguaiana.rs.gov.br")
    ap.add_argument("--categoria", type=int, default=36, help="id da categoria Defesa Civil no portal")
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--max-paginas", type=int, default=30)
    a = ap.parse_args()
    portal = a.portal.rstrip("/")
    robots = rp.RobotFileParser(portal + "/robots.txt")
    robots.read()
    s = requests.Session()
    s.headers.update(UA)

    links, recusa, paginas_lidas = {}, None, 0
    noticias = []
    try:
        for p in range(1, a.max_paginas + 1):
            u = f"{portal}/portal/noticias/3/{p}/{a.categoria}/0/0/0"
            if not robots.can_fetch(UA["User-Agent"], u):
                raise Recusa(f"robots.txt proíbe {u}")
            t = obter(s, u)
            achados = re.findall(r'href="(/portal/noticias/0/3/(\d+)/[^"]*)"', t)
            novos = [(h, i) for h, i in achados if i not in links]
            paginas_lidas = p
            if not novos:
                break
            for h, i in novos:
                links[i] = portal + h
        log.info("listagem: %d páginas, %d notícias", paginas_lidas - 1 if paginas_lidas > 1 else paginas_lidas, len(links))

        for i, u in sorted(links.items(), key=lambda x: int(x[0])):
            t = obter(s, u)
            tit = re.search(r'<meta property="og:title" content="([^"]+)"', t)
            dt = re.search(r'ntc_data_noticia sw_lato">\s*(\d{1,2})\s+([A-Z]{3})\s+(\d{4})', t)
            corpo = re.search(r'ntc_cont_descricao_noticia[^>]*>(.*?)(?:Autor:|<!-- Fim)', t, re.S)
            texto = limpar(corpo.group(1)) if corpo else ""
            texto = re.sub(r"Autor:.*", "", texto)  # assinatura fora
            pub = date(int(dt.group(3)), MESES[dt.group(2)], int(dt.group(1))) if dt else None
            noticias.append({"id_noticia": int(i), "data_publicacao": pub.isoformat() if pub else None,
                             "titulo": html.unescape(tit.group(1)).strip() if tit else None, "link": u, "texto": texto})
    except Recusa as e:
        recusa = str(e)
        log.error("coleta interrompida: %s", e)

    agora = datetime.now(timezone.utc).isoformat()
    raw = RAIZ / "data" / "raw" / "noticias-defesa-civil_portal-municipal_atual_texto.jsonl"
    with raw.open("w", encoding="utf-8") as f:
        for n in noticias:
            f.write(json.dumps(n, ensure_ascii=False) + "\n")
    raw.with_suffix(".json").write_text(json.dumps({
        "fonte": f"Portal da Prefeitura — notícias, categoria Defesa Civil ({portal}/portal/noticias/3/1/{a.categoria}/0/0/0)",
        "padrao_url": "/portal/noticias/3/{pagina}/{categoria}/0/0/0 ; notícia /portal/noticias/0/3/{id}/{slug}/",
        "paginas_de_listagem": paginas_lidas, "noticias": len(noticias), "codigo_ibge": a.codigo_ibge,
        "dados_pessoais": "texto gravado sem a linha 'Autor:' e sem imagens",
        "recusa": recusa, "pausa_s": PAUSA_S, "user_agent": UA["User-Agent"],
        "data_acesso": agora, "data_processamento": agora,
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    lista = pd.DataFrame(noticias).drop(columns=["texto"]) if noticias else pd.DataFrame()
    if len(lista):
        lista["boletim"] = lista["titulo"].str.contains(r"^ATUALIZA[ÇC][ÃA]O.*DESABRIGAD", case=False, na=False)
        lista["cita_desabrigados"] = lista["titulo"].str.contains(r"desabrigad|desalojad", case=False, na=False)
        lista = lista.sort_values(["data_publicacao", "id_noticia"])
    arq_l = RAIZ / "data" / "processed" / "noticias-defesa-civil_portal-municipal_atual_lista.csv"
    lista.to_csv(arq_l, index=False, encoding="utf-8")
    arq_l.with_suffix(".json").write_text(json.dumps({
        "fonte": f"Portal da Prefeitura — notícias, categoria Defesa Civil ({portal})", "origem": str(raw.relative_to(RAIZ)),
        "transformacao": "uma linha por notícia: data, título, link; boletim = título cita desabrigados/desalojados",
        "linhas": len(lista), "recusa": recusa, "data_processamento": agora,
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    serie = []
    for n in noticias:
        if re.search(r"desabrigad|desalojad", n["titulo"] or "", re.I) and n["data_publicacao"]:
            serie.append({"id_noticia": n["id_noticia"], "data_publicacao": n["data_publicacao"], "titulo": n["titulo"],
                          "link": n["link"],
                          "boletim": bool(re.search(r"^ATUALIZA[ÇC][ÃA]O.*DESABRIGAD", n["titulo"] or "", re.I)),
                          **extrair_boletim(n["texto"], date.fromisoformat(n["data_publicacao"]))})
    serie = pd.DataFrame(serie)
    if len(serie):
        serie = serie.sort_values(["data_referencia", "id_noticia"])
    arq_s = RAIZ / "data" / "processed" / "desabrigados-desalojados_portal-municipal_serie_boletim.csv"
    serie.to_csv(arq_s, index=False, encoding="utf-8")
    arq_s.with_suffix(".json").write_text(json.dumps({
        "fonte": f"Portal da Prefeitura — boletins da Defesa Civil ({portal})", "origem": str(raw.relative_to(RAIZ)),
        "transformacao": ("uma linha por boletim; números lidos do texto por expressão regular; data_referencia = "
                          "data entre parênteses no texto (ex.: '(13/10)') ou, sem ela, a de publicação; nivel_rio_m = "
                          "primeiro valor em metros citado junto de 'Rio Uruguai' (leitura informada pela prefeitura, "
                          "não é dado do SGB conferido)"),
        "agregado": "só contagens; nenhum nome, endereço ou foto", "linhas": len(serie), "recusa": recusa,
        "data_processamento": agora,
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("notícias: %d; boletins: %d; recusa: %s", len(noticias), len(serie), recusa)


if __name__ == "__main__":
    main()
