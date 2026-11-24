"""Série longa de desastres e danos do S2ID e do Atlas Digital — rodada A42.

Consultas públicas do S2ID (s2id.mi.gov.br), todas sem cadastro, levantadas na A42:

1. Relatórios > "Relatório Gerencial - Danos informados" (/paginas/relatorios/)
   Um registro por desastre informado (protocolo), com status (Registro,
   Reconhecido, Não reconhecido...), COBRADE, população e os danos humanos
   (DH_Mortos, DH_Feridos, DH_Enfermos, DH_Desabrigados, DH_Desalojados,
   DH_Desaparecidos, DH_Outros Afetados), danos materiais (DM_), ambientais
   (DA_) e prejuízos públicos/privados (PEPL_/PEPR_). Filtro: período de no
   máximo 365 dias, tipologia, UF. Saída CSV ou XLS. No RS há registros desde
   1970 (1960-1969 vazios); protocolo UF-{P|F}-{IBGE}-{COBRADE}-{AAAAMMDD}:
   P = documento em papel digitalizado (antes do FIDE eletrônico), F = FIDE.
   O período filtra a data do protocolo (data do desastre).
2. Relatórios > "Reconhecimentos realizados" — já coletado por
   scripts/download/desastres_s2id.py (2013 em diante, sem danos). Aqui só se
   baixa de novo o ano corrente, num cache à parte, sem tocar no cache antigo
   (o painel publicado lê o produto antigo).
3. Série Histórica (/paginas/series/): reconhecimentos de 2003 a 2016 por UF e
   ano, com XLS por linha (nº e data do decreto, evento, SE/ECP, portaria, DOU).
   Único lugar do S2ID com os reconhecimentos anteriores a 2013.
4. Reconhecimentos vigentes e Visão Geral: retratos do momento; não usados.

Atlas Digital de Desastres no Brasil (atlasdigital.mdr.gov.br, Sedec/MIDR +
Ceped/UFSC): base consolidada 1991-2025 em arquivo direto (CSV com valores
corrigidos para dez/2022), manual e log de correções. É a base citada pelo
Atlas de Risco de Inundações da ANA.

Nenhum dos dois sítios tem robots.txt (404). Pausa de 2 s entre requisições ao
mesmo servidor; agente identificado. O S2ID é JSF/PrimeFaces sem endpoint por
querystring, daí o Playwright (mesma decisão de desastres_s2id.py).

O formulário filtra por UF, não por município: baixa-se a UF do município alvo
(derivada do código IBGE pela API de localidades) e o filtro local é feito na
etapa de processamento (scripts/processamento/desastres_serie_longa_danos.py).

Gera (data/raw/):
    cache_s2id_danos/danos_{UF}_{ano}_p{n}.csv                (como baixado)
    cache_s2id_series/serie-historica_{UF}_{ano}.xls          (como baixado)
    cache_s2id/reconhecimentos_{UF}_{ano}_p0_{AAAA-MM-DD}.csv (ano corrente)
    atlas_digital/<arquivos originais>
    desastres-danos_s2id_{ini}-{fim}_estadual.csv  (+ .json)   juntado, nível UF
    desastres-serie-historica_s2id_2003-2016_estadual.csv (+ .json)

Uso:
    python scripts/download/desastres_s2id_danos_serie_longa.py --codigo-ibge 4322400
"""

import argparse
import calendar
import hashlib
import json
import logging
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import requests
from playwright.sync_api import sync_playwright

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "download"))
import desastres_s2id as rec  # noqa: E402  (reaproveita a navegação dos reconhecimentos)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

UA = "uruguaiana-clima-saude/0.1 (coleta de dados publicos para pesquisa academica; playwright)"
PAUSA_S = 2.0

URL_REL = "https://s2id.mi.gov.br/paginas/relatorios/"
URL_SERIE = "https://s2id.mi.gov.br/paginas/series/"
URL_ATLAS = "https://atlasdigital.mdr.gov.br/"
URL_ATLAS_DL = "https://atlasdigital.mdr.gov.br/paginas/downloads.xhtml"

CACHE_DANOS = RAIZ / "data" / "raw" / "cache_s2id_danos"
CACHE_SERIE = RAIZ / "data" / "raw" / "cache_s2id_series"
CACHE_REC = RAIZ / "data" / "raw" / "cache_s2id"
DIR_ATLAS = RAIZ / "data" / "raw" / "atlas_digital"

# seletores do acordeão "Danos informados" (ids lidos da página em 2026-11-24)
SEL_D_INI = "#abas\\:sanfonas\\:j_idt74_input"
SEL_D_FIM = "#abas\\:sanfonas\\:dt_final_danos_input"
SEL_D_TODOS = "#abas\\:sanfonas\\:selecionar_todos_cobrades3"
SEL_D_UF = 'input[name="abas:sanfonas:estadosDanosInformados"][value="{uf}"]'
SEL_S_UF = "#j_idt30_input"
SEL_S_PESQ = "#j_idt34"

ANO_INICIO_DANOS = 1940  # varredura: no RS o primeiro registro é de 1970
ANOS_SERIE = range(2003, 2017)  # o módulo Série Histórica só vai de 2003 a 2016


def agora() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def periodos(ano: int, hoje: date) -> list[tuple[date, date]]:
    """Mesma regra de desastres_s2id.py: até 365 dias; bissexto em 2 semestres."""
    return rec.periodos_do_ano(ano, hoje)


def _set(pg, sel, val):
    pg.eval_on_selector(
        sel,
        "(el,v)=>{el.value=v;['input','change','blur'].forEach(e=>el.dispatchEvent(new Event(e,{bubbles:true})))}",
        val,
    )


def baixar_danos(pg, uf: str, ini: date, fim: date, destino: Path) -> None:
    pg.goto(URL_REL, wait_until="networkidle", timeout=60000)
    pg.get_by_text("Relatório Gerencial - Danos informados", exact=True).click()
    pg.wait_for_timeout(800)
    _set(pg, SEL_D_INI, ini.strftime("%d/%m/%Y"))
    _set(pg, SEL_D_FIM, fim.strftime("%d/%m/%Y"))
    pg.check(SEL_D_TODOS)
    pg.wait_for_timeout(400)
    pg.check(SEL_D_UF.format(uf=uf))
    pg.wait_for_timeout(400)
    with pg.expect_download(timeout=300000) as d:
        # o 1º botão "Exportar CSV" visível é o do acordeão aberto (Danos informados)
        pg.locator('button:visible:has-text("Exportar CSV")').first.click(no_wait_after=True)
    destino.parent.mkdir(parents=True, exist_ok=True)
    d.value.save_as(destino)


def ler_danos(p: Path) -> tuple[pd.DataFrame, dict]:
    """Export em latin-1, ';', 4 linhas de cabeçalho (órgão, secretaria, título,
    período/UF) antes da linha de colunas."""
    linhas = p.read_text(encoding="latin1").splitlines()
    cab = {"periodo_declarado": linhas[3].strip() if len(linhas) > 3 else ""}
    if len(linhas) <= 5:
        return pd.DataFrame(), cab
    df = pd.read_csv(p, sep=";", encoding="latin1", skiprows=4, dtype=str, keep_default_na=False)
    df = df[df["UF"].str.len().eq(2)]
    return df, cab


def coletar_danos(pg, uf: str, ano_ini: int, hoje: date, forcar: bool) -> list[dict]:
    consultas = []
    for ano in range(ano_ini, hoje.year + 1):
        for i, (a, b) in enumerate(periodos(ano, hoje)):
            destino = CACHE_DANOS / f"danos_{uf}_{ano}_p{i}.csv"
            # ano corrente sempre de novo (o arquivo cresce); anos fechados ficam no cache
            if forcar or ano == hoje.year or not destino.exists():
                log.info("danos %s %s a %s", uf, a, b)
                try:
                    baixar_danos(pg, uf, a, b, destino)
                except Exception:
                    log.exception("falhou danos %s %s; fica para a próxima execução", uf, a)
                    continue
                finally:
                    time.sleep(PAUSA_S)
            df, cab = ler_danos(destino)
            consultas.append({"arquivo": destino.name, "inicio": a.isoformat(), "fim": b.isoformat(),
                              "registros": len(df), **cab, "bytes": destino.stat().st_size})
    return consultas


def coletar_serie(pg, uf: str, forcar: bool) -> list[dict]:
    faltam = [a for a in ANOS_SERIE if forcar or not (CACHE_SERIE / f"serie-historica_{uf}_{a}.xls").exists()]
    out = []
    if faltam:
        pg.goto(URL_SERIE, wait_until="networkidle", timeout=60000)
        pg.select_option(SEL_S_UF, uf, force=True)
        pg.wait_for_timeout(1500)
        pg.get_by_text(str(min(ANOS_SERIE)), exact=True).first.click()  # ano inicial → lista até 2016
        pg.wait_for_timeout(500)
        pg.locator(SEL_S_PESQ).click()
        pg.wait_for_timeout(6000)
        time.sleep(PAUSA_S)
        for ano in faltam:
            destino = CACHE_SERIE / f"serie-historica_{uf}_{ano}.xls"
            linha = pg.locator(f'tr.row-serie:has(td:text-is("{ano}"))')
            if linha.count() == 0:
                log.warning("série histórica: sem linha para %s", ano)
                continue
            try:
                with pg.expect_download(timeout=180000) as d:
                    linha.locator('a[title="Exportar XLS"]').click()
                destino.parent.mkdir(parents=True, exist_ok=True)
                d.value.save_as(destino)
                log.info("série histórica %s %s -> %s", uf, ano, destino.name)
            except Exception:
                log.exception("falhou série histórica %s", ano)
            time.sleep(PAUSA_S)
    for ano in ANOS_SERIE:
        p = CACHE_SERIE / f"serie-historica_{uf}_{ano}.xls"
        if p.exists():
            out.append({"arquivo": p.name, "ano": ano, "bytes": p.stat().st_size})
    return out


# o layout do XLS muda entre anos (2010-2012 sem UF e com "Evento"; 2016 com
# coluna vazia à esquerda e datas em texto): normaliza para nomes únicos
NOMES_SERIE = {
    "código ibge": "codigo_ibge", "cód. ibge": "codigo_ibge", "município": "municipio",
    "nº do decreto": "decreto", "data do decreto": "data_decreto", "desastre": "desastre",
    "evento": "desastre", "se/ecp": "se_ecp", "nº da portaria": "portaria",
    "data da portaria": "data_portaria", "nº do d.o.u.": "dou", "nº do dou": "dou",
    "data do d.o.u.": "data_dou", "data do dou": "data_dou", "rito": "rito", "uf": "uf",
}


def ler_serie(p: Path, ano: int) -> pd.DataFrame:
    x = pd.read_excel(p, header=None, dtype=str)
    eh_cab = x.apply(lambda r: r.astype(str).str.strip().str.lower().isin(["município"]).any(), axis=1)
    i = x.index[eh_cab][0]
    cab = [NOMES_SERIE.get(str(c).strip().lower()) for c in x.iloc[i]]
    df = x.iloc[i + 1:].copy()
    df.columns = [c or f"_x{k}" for k, c in enumerate(cab)]
    df = df[[c for c in df.columns if not c.startswith("_x")]]
    df = df[df["codigo_ibge"].astype(str).str.strip().str.fullmatch(r"\d{7}")].copy()
    df["codigo_ibge"] = df["codigo_ibge"].str.strip()
    for c in ("data_decreto", "data_portaria", "data_dou"):
        if c in df:
            s = df[c].astype(str).str.strip().str.slice(0, 10)
            iso = pd.to_datetime(s, format="%Y-%m-%d", errors="coerce")
            br = pd.to_datetime(s, format="%d/%m/%Y", errors="coerce")
            df[c] = iso.fillna(br).dt.date.astype("string")
    df.insert(0, "ano_serie", ano)
    return df


def coletar_reconhecimentos_ano_corrente(pg, uf: str, hoje: date) -> Path | None:
    """Reconhecimentos realizados do ano corrente até hoje, em arquivo novo (não
    substitui o cache usado pelo produto publicado)."""
    destino = CACHE_REC / f"reconhecimentos_{uf}_{hoje.year}_p0_{hoje.isoformat()}.csv"
    if destino.exists():
        return destino
    try:
        rec.baixar_periodo(pg, uf, date(hoje.year, 1, 1), hoje, destino)
        log.info("reconhecimentos %s %s -> %s", uf, hoje.year, destino.name)
    except Exception:
        log.exception("falhou reconhecimentos do ano corrente")
        return None
    finally:
        time.sleep(PAUSA_S)
    return destino


def coletar_atlas(forcar: bool) -> list[dict]:
    """Lê a página de downloads (links dos arquivos mudam a cada versão) e baixa
    a base CSV, o log de correções e o manual."""
    s = requests.Session()
    s.headers["User-Agent"] = UA
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(user_agent=UA)
        pg.goto(URL_ATLAS_DL, wait_until="networkidle", timeout=60000)
        hrefs = pg.eval_on_selector_all("a[href]", "els=>els.map(e=>e.getAttribute('href'))")
        b.close()
    time.sleep(PAUSA_S)
    # a base em XLSX (71 MB) repete o CSV com duas abas a mais; fica de fora
    alvos = [h for h in hrefs if h and h.startswith("/arquivos/")
             and not (h.endswith(".xlsx") and "Consolidado" in h)]
    out = []
    DIR_ATLAS.mkdir(parents=True, exist_ok=True)
    for h in sorted(set(alvos)):
        destino = DIR_ATLAS / Path(h).name
        url = URL_ATLAS.rstrip("/") + h
        if forcar or not destino.exists():
            log.info("atlas digital: %s", url)
            with s.get(url, stream=True, timeout=600) as r:
                r.raise_for_status()
                tmp = destino.with_suffix(destino.suffix + ".parcial")
                with open(tmp, "wb") as f:
                    for bloco in r.iter_content(1 << 20):
                        f.write(bloco)
                tmp.replace(destino)
                ultima = r.headers.get("Last-Modified")
            time.sleep(PAUSA_S)
        else:
            ultima = None
        out.append({"arquivo": destino.name, "url": url, "bytes": destino.stat().st_size,
                    "sha256": sha256(destino), "last_modified": ultima})
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--ano-inicio", type=int, default=ANO_INICIO_DANOS)
    ap.add_argument("--forcar", action="store_true")
    ap.add_argument("--sem-atlas", action="store_true")
    a = ap.parse_args()

    hoje = date.today()
    nome, uf, uf_nome = rec.obter_municipio_uf(a.codigo_ibge)
    log.info("município %s (%s), código %s", nome, uf, a.codigo_ibge)

    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(user_agent=UA)
        consultas = coletar_danos(pg, uf, a.ano_inicio, hoje, a.forcar)
        serie = coletar_serie(pg, uf, a.forcar)
        rec_novo = coletar_reconhecimentos_ano_corrente(pg, uf, hoje)
        b.close()

    # --- danos, juntado (nível UF)
    tabelas = [ler_danos(CACHE_DANOS / c["arquivo"])[0] for c in consultas]
    danos = pd.concat([t for t in tabelas if len(t)], ignore_index=True).drop_duplicates()
    saida = RAIZ / "data" / "raw" / f"desastres-danos_s2id_{a.ano_inicio}-{hoje.year}_estadual.csv"
    danos.to_csv(saida, index=False, encoding="utf-8")
    meta = {
        "fonte": "S2ID / SEDEC-MIDR — Relatórios > Relatório Gerencial - Danos informados",
        "url": URL_REL,
        "metodo": "Playwright no formulário (período ≤ 365 dias; todas as tipologias; UF); um CSV por ano (bissexto em 2 semestres)",
        "uf": uf, "uf_nome": uf_nome,
        "periodo_consultado": f"{a.ano_inicio}-01-01 a {hoje.isoformat()}",
        "nivel_agregacao": "estadual — todos os registros da UF; filtro municipal no processamento",
        "registros": len(danos),
        "consultas": consultas,
        "observacao": "anos fechados ficam no cache; o ano corrente é baixado de novo a cada execução",
        "data_acesso": agora(),
        "script": "scripts/download/desastres_s2id_danos_serie_longa.py",
        "rodada": "A42",
    }
    saida.with_suffix(".json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("danos: %s (%d registros)", saida.name, len(danos))

    # --- série histórica, juntada
    if serie:
        sh = pd.concat([ler_serie(CACHE_SERIE / s["arquivo"], s["ano"]) for s in serie], ignore_index=True)
        saida_s = RAIZ / "data" / "raw" / "desastres-serie-historica_s2id_2003-2016_estadual.csv"
        sh.to_csv(saida_s, index=False, encoding="utf-8")
        saida_s.with_suffix(".json").write_text(json.dumps({
            "fonte": "S2ID / SEDEC-MIDR — Série Histórica (reconhecimentos de SE/ECP por UF e ano, XLS por linha)",
            "url": URL_SERIE, "uf": uf, "anos": [s["ano"] for s in serie], "registros": len(sh),
            "arquivos": serie, "data_acesso": agora(), "rodada": "A42",
            "observacao": "o módulo só cobre 2003-2016; 'ano_serie' é o ano da portaria de reconhecimento",
        }, indent=2, ensure_ascii=False), encoding="utf-8")
        log.info("série histórica: %s (%d linhas)", saida_s.name, len(sh))

    # --- reconhecimentos do ano corrente
    if rec_novo:
        rec_novo.with_suffix(".json").write_text(json.dumps({
            "fonte": "S2ID — Relatório Gerencial - Reconhecimentos realizados",
            "periodo": f"{hoje.year}-01-01 a {hoje.isoformat()}", "uf": uf,
            "bytes": rec_novo.stat().st_size, "data_acesso": agora(), "rodada": "A42",
            "observacao": "atualização do ano corrente em arquivo à parte; o cache antigo (até 11/08/2026), que alimenta o produto publicado, não foi tocado",
        }, indent=2, ensure_ascii=False), encoding="utf-8")

    # --- atlas digital
    if not a.sem_atlas:
        arqs = coletar_atlas(a.forcar)
        (DIR_ATLAS / "atlas-digital_mdr_arquivos.json").write_text(json.dumps({
            "fonte": "Atlas Digital de Desastres no Brasil — Sedec/MIDR e Ceped/UFSC",
            "pagina": URL_ATLAS_DL, "arquivos": arqs, "data_acesso": agora(), "rodada": "A42",
            "licenca": "dados públicos oficiais (sem licença declarada na página)",
        }, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("concluído")


if __name__ == "__main__":
    main()
