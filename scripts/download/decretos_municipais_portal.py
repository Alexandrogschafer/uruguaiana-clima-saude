"""Decretos municipais sobre situação anormal (portal de legislação da
prefeitura) — rodada A41.

Como a busca filtrada monta a URL
---------------------------------
O formulário de /portal/leis_decretos não envia POST: um script da página
(submit de #form_legislacao) monta um caminho com 22 segmentos e redireciona:

    /portal/leis_decretos/{pagina}/{dataInicio}/{dataFinal}/{assunto}/{categoria}/
        {numero}/{ano}/{palavra}/{situacao}/{autor}/{vereador}/{mesa}/{comissao}/
        {nome}/{numeroInicio}/{numeroFinal}/{anoInicio}/{anoFinal}/{opcoesFiltro}/
        {ordenacao}/{tipoBusca}/{secretaria}

Campo vazio vira 0; datas usam dd-mm-aaaa. Valores usados aqui: categoria 3
(Decreto), anoInicio/anoFinal = período, opcoesFiltro A (ementa e texto),
ordenacao data-crescente, tipoBusca avancada (é a aba que tem os intervalos).
A palavra-chave vai codificada em percent-encoding. Exemplo:

    /portal/leis_decretos/1/0/0/0/3/0/0/estiagem/0/0/0/0/0/0/0/0/2014/2026/A/data-crescente/avancada/0

O total aparece em <span class="sw_qtde_resultados">; a página seguinte
troca só o primeiro segmento.

PDF
---
O botão "Baixar" aponta para /portal/download/legislacao/..., caminho que o
robots.txt do portal proíbe (Disallow: /portal/download/). Por isso o PDF
NÃO é baixado: o link fica registrado e, para os atos de declaração, lê-se
só a página "Visualizar" (/portal/leis_decretos/{id}/), que é permitida e
traz o título completo com a data.

Coleta: 2 s de pausa, agente identificado, cache em data/raw/cache_portal_municipal/.

Gera:
    data/raw/decretos-municipais_portal-municipal_{ini}-{fim}_listagem.csv (+ .json)
    data/processed/decretos-municipais_portal-municipal_{ini}-{fim}_municipal.csv (+ .json)

Uso:
    python scripts/download/decretos_municipais_portal.py --portal https://www.uruguaiana.rs.gov.br
"""

import argparse
import hashlib
import html
import json
import logging
import re
import time
import urllib.parse as up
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
CATEGORIA_DECRETO = 3
# as do prompt da A41 mais termos soltos: a busca não liga para acento, mas a frase
# "situação de emergência" perde atos que "emergência" acha (29 × 36 em 2014–2026)
PALAVRAS = ["situação de emergência", "estado de calamidade", "calamidade pública", "inundação", "enchente", "cheia",
            "estiagem", "seca", "vendaval", "granizo", "chuvas intensas",
            "emergência", "calamidade", "anormalidade", "situação anormal", "chuva"]
_ultimo = [0.0]

# tipo de evento pela ementa (ordem importa: o primeiro que casar)
EVENTOS = [("inundação", r"inunda|enchente|cheia|1\.2\.1"), ("enxurrada", r"enxurrada|1\.2\.2"),
           ("alagamento", r"alagamento|1\.2\.3"), ("chuvas intensas", r"chuvas? intensas|1\.3\.2\.1\.4"),
           ("vendaval", r"vendaval|1\.3\.2\.1\.5"), ("granizo", r"granizo|1\.3\.2\.1\.3"),
           ("estiagem", r"estiagem|1\.4\.1\.1"), ("seca", r"\bseca\b|1\.4\.1\.2"),
           ("doença infecciosa viral", r"covid|coronav|pandemia|influenza|h1n1|dengue|epidemi|1\.5\.1\.1"),
           ("setorial (não é desastre)", r"transporte|setor hospitalar|santa casa")]
# ementa relevante: cita situação anormal ou um evento. Atos achados só porque o
# texto bate com "seca" (SECAD, Secretária) ou "cheia" são descartados já no bruto,
# porque trazem nome de pessoa (nomeação, exoneração) e não interessam.
RX_RELEVANTE = re.compile(r"emerg[êe]ncia|calamidade|anormal|inunda|enchente|\bcheias?\b|estiagem|\bsecas?\b|vendaval|"
                          r"granizo|chuvas?\b|enxurrada|alagamento|COBRADE", re.I)
RX_DECLARA = re.compile(r"(?:declara|decreta|reconhece)\w*\s.{0,60}(?:situa[çc][ãa]o\s+de\s+emerg|estado\s+de\s+calamidade|"
                        r"calamidade\s+p[úu]blica|situa[çc][ãa]o\s+(?:de\s+)?anormal)", re.I)
RX_ANORMAL = re.compile(r"situa[çc][ãa]o\s+de\s+emerg|calamidade", re.I)


class Recusa(RuntimeError):
    pass


def obter(sessao: requests.Session, url: str) -> str:
    arq = CACHE / (hashlib.sha1(url.encode()).hexdigest() + ".html")
    if arq.exists():
        return arq.read_text(encoding="utf-8")
    espera = PAUSA_S - (time.monotonic() - _ultimo[0])
    if espera > 0:
        time.sleep(espera)
    r = sessao.get(url, timeout=90)
    _ultimo[0] = time.monotonic()
    if r.status_code in (401, 403, 429):
        raise Recusa(f"{r.status_code} em {url}")
    r.raise_for_status()
    CACHE.mkdir(parents=True, exist_ok=True)
    arq.write_text(r.text, encoding="utf-8")
    return r.text


def url_busca(portal: str, pagina: int, palavra: str, ano_i: int, ano_f: int) -> str:
    seg = [pagina, 0, 0, 0, CATEGORIA_DECRETO, 0, 0, up.quote(palavra), 0, 0, 0, 0, 0, 0, 0, 0, ano_i, ano_f, "A",
           "data-crescente", "avancada", 0]
    return f"{portal}/portal/leis_decretos/" + "/".join(map(str, seg))


def limpar(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def itens_da_listagem(t: str, portal: str) -> list[dict]:
    blocos = t.split('class="leg_norma_listagem')[1:]
    saida = []
    for b in blocos:
        num = re.search(r'leg_numero_norma"><span>([^<]+)<', b)
        cat = re.search(r'leg_categoria_norma">\s*([^<]+?)\s*<', b)
        data = re.search(r"<strong>Data:</strong>\s*([\d/]+)", b)
        sit = re.search(r'leg_situacao[^"]*">([^<]+)<', b)
        eme = re.search(r'leg_ementa_listagem sw_ubuntu_light">(.*?)</div>', b, re.S)
        idn = re.search(r'leg_id_norma" value="(\d+)"', b)
        vis = re.search(r'href="(/portal/leis_decretos/\d+/)"', b)
        bai = re.search(r'href="(/portal/download/legislacao/[^"]+)"', b)
        if not num:
            continue
        saida.append({
            "id_norma": idn.group(1) if idn else None,
            "numero": num.group(1).replace("Nº", "").strip(),
            "categoria": cat.group(1).strip() if cat else None,
            "data": datetime.strptime(data.group(1), "%d/%m/%Y").date().isoformat() if data else None,
            "situacao": sit.group(1).strip() if sit else None,
            "ementa": limpar(eme.group(1)) if eme else None,
            "link_visualizar": portal + (vis.group(1) if vis else f"/portal/leis_decretos/{idn.group(1)}/") if (vis or idn) else None,
            "link_pdf": portal + bai.group(1) if bai else None,
        })
    return saida


def tipo_evento(ementa: str) -> str | None:
    tipos = [n for n, rx in EVENTOS if re.search(rx, ementa or "", re.I)]
    return "; ".join(tipos) or None


def main() -> None:
    ap = argparse.ArgumentParser(description="Decretos municipais sobre situação anormal no portal de legislação.")
    ap.add_argument("--portal", default="https://www.uruguaiana.rs.gov.br", help="endereço do portal da prefeitura")
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--ano-inicio", type=int, default=2014)
    ap.add_argument("--ano-fim", type=int, default=date.today().year)
    a = ap.parse_args()
    portal = a.portal.rstrip("/")

    robots = rp.RobotFileParser(portal + "/robots.txt")
    robots.read()
    s = requests.Session()
    s.headers.update(UA)

    registros, consultas, recusa = {}, [], None
    try:
        for palavra in PALAVRAS:
            pagina, vistos_antes = 1, len(registros)
            while True:
                u = url_busca(portal, pagina, palavra, a.ano_inicio, a.ano_fim)
                if not robots.can_fetch(UA["User-Agent"], u):
                    raise Recusa(f"robots.txt proíbe {u}")
                t = obter(s, u)
                tot = re.search(r'sw_qtde_resultados">\s*([\d.]+)', t)
                itens = itens_da_listagem(t, portal)
                novos = 0
                for it in itens:
                    chave = it["id_norma"] or f"{it['numero']}|{it['data']}"
                    if chave not in registros:
                        registros[chave] = {**it, "palavras": []}
                        novos += 1
                    if palavra not in registros[chave]["palavras"]:
                        registros[chave]["palavras"].append(palavra)
                consultas.append({"palavra": palavra, "pagina": pagina, "url": u,
                                  "total_informado": int(tot.group(1).replace(".", "")) if tot else None, "itens": len(itens)})
                total = consultas[-1]["total_informado"] or 0
                vistos = sum(c["itens"] for c in consultas if c["palavra"] == palavra)
                if not itens or vistos >= total:
                    break
                pagina += 1
            log.info("%-24s total %s, novos %d", palavra, consultas[-1]["total_informado"], len(registros) - vistos_antes)

        # só decretos do período (a busca já filtra por ano, mas confere)
        df = pd.DataFrame(registros.values())
        n_descartados = int((~df["ementa"].fillna("").str.contains(RX_RELEVANTE)).sum())
        df = df[df["ementa"].fillna("").str.contains(RX_RELEVANTE)]
        df = df[df["categoria"].str.lower().eq("decreto") & df["data"].str[:4].astype(int).between(a.ano_inicio, a.ano_fim)]
        df["palavras"] = df["palavras"].map("; ".join)
        df["menciona_situacao_anormal"] = df["ementa"].fillna("").str.contains(RX_ANORMAL)
        df["declaracao_situacao_anormal"] = df["ementa"].fillna("").str.contains(RX_DECLARA)
        df["tipo_evento"] = df["ementa"].map(tipo_evento)
        # o portal deu a mesma data a muitos atos antigos (carga em lote): data suspeita
        por_data = pd.DataFrame(registros.values())["data"].value_counts()
        df["data_portal_suspeita"] = df["data"].map(por_data).gt(5)

        # para as declarações, a página "Visualizar" (permitida) dá o título com a data por extenso
        titulos = {}
        for _, r in df[df["declaracao_situacao_anormal"]].iterrows():
            if r["link_visualizar"] and robots.can_fetch(UA["User-Agent"], r["link_visualizar"]):
                t = obter(s, r["link_visualizar"])
                m = re.search(r'sw_pagina_atual"><span class="sw_lato_bold">([^<]+)<', t)
                titulos[r["link_visualizar"]] = limpar(m.group(1)) if m else None
        df["titulo_visualizar"] = df["link_visualizar"].map(titulos)
        df["pdf_baixado"] = False
        df["pdf_motivo"] = "robots.txt do portal proíbe /portal/download/"
    except Recusa as e:
        recusa = str(e)
        log.error("coleta interrompida: %s", e)
        df = pd.DataFrame(registros.values())

    ini_fim = f"{a.ano_inicio}-{a.ano_fim}"
    agora = datetime.now(timezone.utc).isoformat()
    raw = RAIZ / "data" / "raw" / f"decretos-municipais_portal-municipal_{ini_fim}_listagem.csv"
    bruto = pd.DataFrame(registros.values())
    if len(bruto):
        bruto = bruto[bruto["ementa"].fillna("").str.contains(RX_RELEVANTE)].assign(palavras=lambda d: d["palavras"].map("; ".join))
    bruto.to_csv(raw, index=False, encoding="utf-8")
    raw.with_suffix(".json").write_text(json.dumps({
        "fonte": f"Portal da Prefeitura — legislação ({portal}/portal/leis_decretos)",
        "padrao_url": "/portal/leis_decretos/{pagina}/{dataInicio}/{dataFinal}/{assunto}/{categoria}/{numero}/{ano}/{palavra}/"
                      "{situacao}/{autor}/{vereador}/{mesa}/{comissao}/{nome}/{numeroInicio}/{numeroFinal}/{anoInicio}/"
                      "{anoFinal}/{opcoesFiltro}/{ordenacao}/{tipoBusca}/{secretaria}",
        "valores": {"categoria": CATEGORIA_DECRETO, "opcoesFiltro": "A (ementa e texto)", "ordenacao": "data-crescente",
                    "tipoBusca": "avancada", "anoInicio": a.ano_inicio, "anoFinal": a.ano_fim},
        "palavras": PALAVRAS, "consultas": consultas,
        "descartados_sem_termo_na_ementa": locals().get("n_descartados"),
        "nota_descartados": "atos achados só pelo texto (ex.: 'seca' casa com SECAD) e sem termo de desastre na ementa; "
                            "não são gravados porque trazem nome de pessoa", "codigo_ibge": a.codigo_ibge,
        "pdf": "não baixado: robots.txt proíbe /portal/download/", "recusa": recusa,
        "pausa_s": PAUSA_S, "user_agent": UA["User-Agent"], "data_acesso": agora, "data_processamento": agora,
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    proc = RAIZ / "data" / "processed" / f"decretos-municipais_portal-municipal_{ini_fim}_municipal.csv"
    if "data" in df:
        df = df.sort_values(["data", "numero"])
    df.to_csv(proc, index=False, encoding="utf-8")
    proc.with_suffix(".json").write_text(json.dumps({
        "fonte": f"Portal da Prefeitura — legislação ({portal})",
        "origem": str(raw.relative_to(RAIZ)),
        "transformacao": ("decretos de {ini}–{fim} achados por palavra-chave (ementa e texto); "
                          "declaracao_situacao_anormal = ementa com declara/decreta + situação de emergência ou "
                          "calamidade; tipo_evento pela ementa").format(ini=a.ano_inicio, fim=a.ano_fim),
        "codigo_ibge": a.codigo_ibge, "linhas": len(df), "recusa": recusa, "data_processamento": agora,
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("decretos: %d; declarações: %s; recusa: %s", len(df),
             int(df["declaracao_situacao_anormal"].sum()) if "declaracao_situacao_anormal" in df else "?", recusa)


if __name__ == "__main__":
    main()
