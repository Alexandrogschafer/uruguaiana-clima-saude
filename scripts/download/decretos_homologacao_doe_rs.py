"""Decretos estaduais de homologação de situação anormal (Diário Oficial do RS)
que citam o município — rodada A41.

O Diário Oficial Eletrônico do RS (diariooficial.rs.gov.br) é um aplicativo
Angular cujo back-end público responde JSON em
https://doe-backend.pro.rs.gov.br/public/ (endereço lido de
/environments/environment.json do próprio sítio). Rotas usadas:

    materias/?page=N&tipoDiario=DOE&queryString=Q&dataIni=AAAA-MM-DD&dataFim=AAAA-MM-DD
        busca textual; aceita AND e frase entre aspas; dataIni/dataFim obrigatórias
    materias/{id}                      matéria com o HTML do ato (conteudo)
    diarios/consultar/?tipoDiario=1&data=AAAA-MM-DD&tipoRetorno=2
        edição do dia com os ids das páginas (diários antigos, origem PAGINA)
    paginas/download/{id}/pdf          PDF de uma página (texto extraído com pdftotext)

Até 2016 a busca devolve páginas inteiras (origem PAGINA), sem id de matéria;
a partir daí devolve matérias. Para as páginas, o texto é o do PDF da página.

Sintaxe da busca (testada na A41): AND funciona; termo com várias palavras SEM
aspas é tratado como frase; COM aspas a busca se desfaz e devolve tudo o que
cita o primeiro termo (2019: 615 resultados, os mesmos de "Uruguaiana" sozinho).
Por isso as frases vão sem aspas.

Consultas, por ano (2014 até o ano corrente):
    <município> AND Homologa Situação de Emergência
    <município> AND Homologa Estado de Calamidade
    <município> AND Homologa                    (só tipo de matéria "Decretos")
    <município> AND Situação de Emergência      (só até 2016, diários por página)
A busca faz radical (Homologa casa com homologados), por isso a terceira
consulta pega decretos cujo título não cita o município; a quarta faz o mesmo
nos diários antigos, que não têm tipo de matéria. Fica só o ato cujo texto
traz "homolog", situação de emergência ou calamidade e o nome do município.

Coleta: 2 s de pausa entre requisições, agente identificado, cache em
data/raw/cache_doe_rs/ (rodar de novo não repete o que já veio).

Gera:
    data/raw/decretos-homologacao_doe-rs_{ini}-{fim}_atos.jsonl   texto integral dos atos
    data/raw/decretos-homologacao_doe-rs_{ini}-{fim}_atos.json
    data/processed/decretos-homologacao_doe-rs_{ini}-{fim}_municipal.csv  (+ .json)

Uso:
    python scripts/download/decretos_homologacao_doe_rs.py --codigo-ibge 4322400
"""

import argparse
import hashlib
import html
import json
import logging
import re
import subprocess
import time
import unicodedata
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

RAIZ = Path(__file__).resolve().parents[2]
CACHE = RAIZ / "data" / "raw" / "cache_doe_rs"
API = "https://doe-backend.pro.rs.gov.br/public/"
SITIO = "https://www.diariooficial.rs.gov.br"
UA = {"User-Agent": "uruguaiana-clima-saude/0.1 (coleta de atos publicos para pesquisa academica; python-requests)"}
PAUSA_S = 2.0
URL_IBGE = "https://servicodados.ibge.gov.br/api/v1/localidades/municipios/{codigo}"

MESES = {m: i for i, m in enumerate(["janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto",
                                     "setembro", "outubro", "novembro", "dezembro"], start=1)}
_ultimo = [0.0]


class Recusa(RuntimeError):
    """O servidor recusou (403/429 ou bloqueio): a coleta para e registra."""


def sem_acento(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def obter(url: str, params: dict | None = None, binario: bool = False):
    """GET com cache em disco e pausa de 2 s; 403/429 interrompem a coleta."""
    chave = hashlib.sha1((url + json.dumps(params or {}, sort_keys=True)).encode()).hexdigest()
    arq = CACHE / (chave + (".bin" if binario else ".txt"))
    if arq.exists():
        return arq.read_bytes() if binario else arq.read_text(encoding="utf-8")
    espera = PAUSA_S - (time.monotonic() - _ultimo[0])
    if espera > 0:
        time.sleep(espera)
    r = requests.get(url, params=params, headers=UA, timeout=120)
    _ultimo[0] = time.monotonic()
    if r.status_code in (401, 403, 429):
        raise Recusa(f"{r.status_code} em {r.url}")
    r.raise_for_status()
    CACHE.mkdir(parents=True, exist_ok=True)
    if binario:
        arq.write_bytes(r.content)
        return r.content
    arq.write_text(r.text, encoding="utf-8")
    return r.text


def buscar(q: str, ini: str, fim: str, tipo_materia: str | None = None) -> list[dict]:
    itens, pagina = [], 1
    while True:
        p = {"page": pagina, "tipoDiario": "DOE", "queryString": q, "dataIni": ini, "dataFim": fim}
        if tipo_materia:
            p["tipoMateria"] = tipo_materia
        d = json.loads(obter(API + "materias/", p))
        itens += d["collection"]
        if pagina * d["pageSize"] >= d["collectionSize"] or not d["collection"]:
            return itens
        pagina += 1


def html_para_texto(h: str) -> str:
    h = re.sub(r"<\s*(br|/p|/tr|/td|/th|/div)[^>]*>", lambda m: "\n" if m.group(1) in ("br", "/p", "/tr", "/div") else " | ", h, flags=re.I)
    t = html.unescape(re.sub(r"<[^>]+>", " ", h))
    return re.sub(r"[ \t\xa0]+", " ", t)


def texto_materia(id_: str) -> tuple[dict, str]:
    m = json.loads(obter(API + f"materias/{id_}"))
    return m, html_para_texto(m.get("conteudo") or "")


def texto_pagina(data_url: str, nro: int) -> tuple[int | None, str]:
    d = json.loads(obter(API + "diarios/consultar/", {"tipoDiario": 1, "data": data_url, "tipoRetorno": 2}))
    paginas = list(d.get("paginas") or [])
    for ed in d.get("edicoes") or []:
        paginas += ed.get("paginas") or []
    pid = next((p["id"] for p in paginas if p.get("nroPagina") == nro), None)
    if pid is None:
        return None, ""
    pdf = obter(API + f"paginas/download/{pid}/pdf", binario=True)
    tmp = CACHE / f"pagina_{pid}.pdf"
    tmp.write_bytes(pdf)
    try:
        out = subprocess.run(["pdftotext", "-layout", str(tmp), "-"], capture_output=True, text=True, timeout=120).stdout
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("pdftotext falhou na página %s: %s", pid, e)
        out = ""
    return pid, out


def data_extenso(s: str) -> str | None:
    m = re.search(r"(\d{1,2})[º°o]?\s+de\s+([a-zç]+)\s+de\s+(\d{4})", sem_acento(s.lower()))
    if not m or m.group(2) not in MESES:
        return None
    try:
        return date(int(m.group(3)), MESES[m.group(2)], int(m.group(1))).isoformat()
    except ValueError:
        return None


RX_DECRETO = re.compile(r"DECRETO\s+N[º°o.]*\s*([\d.]+)\s*,?\s*DE\s+(\d{1,2}[º°]?\s+DE\s+[A-ZÇÃÉÍÓÚÂÊÔ]+\s+DE\s+\d{4})", re.I)
RX_PROC = re.compile(r"\b\d{2}/\d{4}-\d{7}-\d\b|\b\d{4,6}-\d{2}\.\d{2}/\d{2}-\d\b")
RX_COBRADE = re.compile(r"\b(\d\.\d\.\d\.\d\.\d)\b")


# início de ato numa página: "DECRETO Nº 52.123, DE ..." em maiúsculas (a tabela cita
# "alterado pelo Decreto nº ..." em caixa baixa, que não pode cortar o ato)
RX_INICIO_ATO = re.compile(r"DECRETO\s+N[º°O.]*\s*[\d.]+\s*,?\s*DE\s+\d{1,2}[º°]?\s+DE\s+[A-ZÇÃÉÍÓÚÂÊÔ]+\s+DE\s+\d{4}")


def atos_no_texto(texto: str) -> list[tuple[int, int]]:
    """Fatias (início, fim) de cada decreto dentro de uma página (pode ter vários)."""
    inicios = [m.start() for m in RX_INICIO_ATO.finditer(texto)]
    return [(a, inicios[i + 1] if i + 1 < len(inicios) else len(texto)) for i, a in enumerate(inicios)]


def extrair(ato: str, municipio: str) -> list[dict]:
    """Linhas da tabela do decreto que citam o município."""
    cab = RX_DECRETO.search(ato)
    titulo = re.search(r"(Homologa[^\n.]*?(?:RS|Rio Grande do Sul)|Declara[^\n.]*?(?:RS|Rio Grande do Sul)|Homologa[^\n]{0,200})", ato, re.I)
    plano = re.sub(r"\s+", " ", ato)
    alvo = sem_acento(municipio).upper()
    saida = []
    for m in re.finditer(re.escape(alvo), sem_acento(plano).upper()):
        ini = max(0, m.start() - 60)
        trecho = plano[ini:m.end() + 320]
        proc = None
        antes = list(RX_PROC.finditer(plano[max(0, m.start() - 60):m.start()]))
        if antes:
            proc = antes[-1].group(0)
        depois = plano[m.end():m.end() + 320]
        corte = RX_PROC.search(depois)
        if corte:
            depois = depois[:corte.start()]
        corte = re.search(r"Art\.\s*2", depois)
        if corte:
            depois = depois[:corte.start()]
        dm = re.match(r"\s*[-–|]*\s*(?:Decreto\s*(?:Municipal)?\s*n?[º°.]*\s*)?([\d./-]+)\s*,?\s*(?:de\s+)?(\d{1,2}[º°]?\s+de\s+[a-zçã]+\s+de\s+\d{4}|\d{2}/\d{2}/\d{4})", depois, re.I)
        cob = RX_COBRADE.search(depois)
        evento = None
        if cob:
            pre = depois[dm.end() if dm else 0:cob.start()]
            evento = re.sub(r"^[\s|,–-]+|[\s|,–(-]+$", "", pre) or None
        area = None
        if cob:
            area = re.sub(r"^[\s|)–-]+", "", depois[cob.end():]).strip(" |.") or None
            area = re.split(r"\s{2,}|\|\s*\|", area)[0][:200] if area else None
        data_mun = None
        if dm:
            g2 = dm.group(2)
            data_mun = data_extenso(g2) if "de" in g2.lower() else datetime.strptime(g2, "%d/%m/%Y").date().isoformat()
        saida.append({
            "decreto_estadual": cab.group(1) if cab else None,
            "data_decreto_estadual": data_extenso(cab.group(2)) if cab else None,
            "ementa": re.sub(r"\s+", " ", titulo.group(1)).strip() if titulo else None,
            "processo": proc,
            "decreto_municipal": dm.group(1).strip(" ./-") if dm else None,
            "data_decreto_municipal": data_mun,
            "cobrade": cob.group(1) if cob else None,
            "evento": evento,
            "area_atingida": area,
            "trecho": trecho.strip(),
        })
    return saida


def main() -> None:
    ap = argparse.ArgumentParser(description="Decretos estaduais de homologação (DOE-RS) que citam o município.")
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--ano-inicio", type=int, default=2014)
    ap.add_argument("--ano-fim", type=int, default=date.today().year)
    a = ap.parse_args()

    try:
        mun = requests.get(URL_IBGE.format(codigo=a.codigo_ibge), headers=UA, timeout=30).json()["nome"]
    except (requests.RequestException, KeyError, ValueError) as e:
        raise SystemExit(f"não consegui obter o nome do município no IBGE: {e}")
    log.info("município: %s (%s)", mun, a.codigo_ibge)

    consultas = [(f"{mun} AND Homologa Situação de Emergência", None, None),
                 (f"{mun} AND Homologa Estado de Calamidade", None, None),
                 (f"{mun} AND Homologa", "Decretos", None),
                 (f"{mun} AND Situação de Emergência", None, 2016)]  # ano máximo: diários por página
    hits, recusa = {}, None
    try:
        for ano in range(a.ano_inicio, a.ano_fim + 1):
            ini, fim = f"{ano}-01-01", min(date(ano, 12, 31), date.today()).isoformat()
            for q, tm, ano_max in consultas:
                if ano_max and ano > ano_max:
                    continue
                for h in buscar(q, ini, fim, tm):
                    chave = str(h["id"]) if h.get("id") else f"{h['dataUrl']}#p{h['nroPagina']}"
                    hits.setdefault(chave, {**h, "consultas": []})["consultas"].append(q)
            log.info("%d: %d ocorrências acumuladas", ano, len(hits))

        atos, linhas = [], []
        for chave, h in sorted(hits.items(), key=lambda kv: str(kv[0])):
            if h.get("id"):
                meta, texto = texto_materia(h["id"])
                pub = datetime.strptime(meta["dataPublicacao"], "%d-%m-%Y").date().isoformat()
                fonte = {"origem": "materia", "id_materia": h["id"], "protocolo_doe": meta.get("protocolo"),
                         "pagina": meta.get("pagina"), "link": f"{SITIO}/materia?id={h['id']}"}
            else:
                pid, texto = texto_pagina(h["dataUrl"], int(h["nroPagina"]))
                pub = h["dataUrl"]
                fonte = {"origem": "pagina", "id_pagina": pid, "pagina": h["nroPagina"],
                         "link": f"{SITIO}/diario?td=DOE&dt={h['dataUrl']}&pg={h['nroPagina']}"}
            fatias = [(0, len(texto))] if fonte["origem"] == "materia" else (atos_no_texto(texto) or [(0, len(texto))])
            for i0, i1 in fatias:
                ato = texto[i0:i1]
                if "homolog" not in ato.lower() or sem_acento(mun).upper() not in sem_acento(ato).upper():
                    continue
                if not re.search(r"situa[çc][ãa]o de emerg|calamidade p", ato, re.I):
                    continue
                atos.append({"chave": chave, "data_publicacao": pub, **fonte, "texto": ato})
                achadas = extrair(ato, mun)
                # a menção no título não é linha da tabela; fica só se a tabela não foi lida
                tabela = [x for x in achadas if x["processo"] or x["cobrade"]]
                for ln in tabela or achadas[:1]:
                    linhas.append({"data_publicacao": pub, **{k: v for k, v in fonte.items()}, **ln})
    except Recusa as e:
        recusa = str(e)
        log.error("servidor recusou: %s — coleta interrompida, nada mais é tentado", e)
        atos, linhas = locals().get("atos", []), locals().get("linhas", [])

    ini_fim = f"{a.ano_inicio}-{a.ano_fim}"
    agora = datetime.now(timezone.utc).isoformat()
    raw = RAIZ / "data" / "raw" / f"decretos-homologacao_doe-rs_{ini_fim}_atos.jsonl"
    with raw.open("w", encoding="utf-8") as f:
        for at in atos:
            f.write(json.dumps(at, ensure_ascii=False) + "\n")
    raw.with_suffix(".json").write_text(json.dumps({
        "fonte": "Diário Oficial Eletrônico do Estado do RS (PROCERGS) — https://www.diariooficial.rs.gov.br",
        "api": API, "consultas": [{"q": c[0], "tipoMateria": c[1], "ate_ano": c[2]} for c in consultas],
        "periodo": ini_fim, "codigo_ibge": a.codigo_ibge, "municipio": mun,
        "ocorrencias_da_busca": len(hits), "atos_de_homologacao_com_o_municipio": len(atos),
        "recusa": recusa, "pausa_s": PAUSA_S, "user_agent": UA["User-Agent"],
        "data_acesso": agora, "data_processamento": agora,
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    df = pd.DataFrame(linhas)
    if not df.empty:
        df["tipo_ato"] = "homologação"
        df["extracao"] = "texto do ato por expressão regular"
    # complemento: páginas só imagem (2014–2017) transcritas à vista e decretos estaduais
    # de declaração de 2024 (anexos do próprio Estado); arquivo à parte, com .json irmão
    for comp in sorted((RAIZ / "data" / "raw").glob("decretos-estaduais_doe-rs_*_complemento.csv")):
        df = pd.concat([df, pd.read_csv(comp, dtype=str)], ignore_index=True)
    if not df.empty:
        df = df.drop_duplicates(subset=["decreto_estadual", "processo", "decreto_municipal", "trecho"])
        df = df.sort_values(["data_publicacao", "decreto_estadual"])
    proc = RAIZ / "data" / "processed" / f"decretos-homologacao_doe-rs_{ini_fim}_municipal.csv"
    df.to_csv(proc, index=False, encoding="utf-8")
    proc.with_suffix(".json").write_text(json.dumps({
        "fonte": "Diário Oficial Eletrônico do Estado do RS — decretos do Governador que homologam decretos municipais",
        "origem": str(raw.relative_to(RAIZ)),
        "transformacao": ("linha da tabela do decreto estadual em que aparece o município; processo, decreto "
                          "municipal, COBRADE, evento e área por expressão regular sobre o texto (matéria HTML ou "
                          "PDF da página até 2016); 'trecho' guarda o texto usado, para conferência"),
        "complemento": "data/raw/decretos-estaduais_doe-rs_*_complemento.csv (transcrição visual 2014–2017 e declarações estaduais de 2024; coluna 'extracao')",
        "codigo_ibge": a.codigo_ibge, "linhas": len(df), "recusa": recusa,
        "data_processamento": agora,
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("atos: %d; linhas do município: %d; recusa: %s", len(atos), len(df), recusa)


if __name__ == "__main__":
    main()
