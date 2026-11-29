"""
Chuva telemétrica da ANA numa plataforma de telemetria (lote 124): série de 15 em 15 minutos e totais diários.

Por que existe: a entrada de chuva da grade BR-DWGD no pixel urbano de Uruguaiana é a estação 02957003
"URUGUAIANA" (ANA, operada pelo SGB-CPRM, telemétrica desde 03/1996), no sítio da régua 77150000 (lote 123). O
serviço de telemetria não devolve dado pelo código pluviométrico 02957003, mas a plataforma da régua 77150000 publica
o campo de chuva; a comparação dia a dia com a entrada do BR-DWGD (observed_data/pr.npz, coluna 7668 = 2957003) dá
correlação 0,995 (lote 123). É a chuva medida na cidade que o projeto tinha em disco sem uso.

Fonte: serviço legado e público da ANA, sem cadastro (o mesmo de scripts/download/nivel_rio_ana.py):
    GET https://telemetriaws1.ana.gov.br/ServiceANA.asmx/DadosHidrometeorologicos?codEstacao=...&dataInicio=&dataFim=
Pedido mensal; se o serviço falhar (erro 500 em janela longa), o mês é pedido em blocos de 10 e depois de 3 dias.
Cada resposta fica em cache (data/raw/ana_telemetria/<codigo>/<AAAA-MM>.xml): rodar de novo não baixa o que já existe,
exceto o mês corrente e o anterior (que ainda recebem leituras); --forcar refaz tudo.

Saídas:
    data/raw/ana_telemetria/<codigo>/<AAAA-MM>.xml                      respostas brutas
    data/raw/chuva_ana-telemetria-<codigo>_<ini>-a-<fim>_15min.csv (+ .json)    leituras com chuva (bruto)
    data/processed/precipitacao_ana-<pluv>-telemetria_<a0>-<a1>_diario.csv (+ .json)   total diário e cobertura
    data/processed/precipitacao_ana-<pluv>-telemetria_<a0>-<a1>_mensal.csv (+ .json)   total mensal e cobertura

ATENÇÃO: os produtos são a série BRUTA da telemetria, sem controle de qualidade (lote 124): há dias espúrios
(ex.: 983 mm em 24/09/2012) que a entrada do BR-DWGD substituiu por zero. O .json lista os dias acima de 200 mm.

Regras do dia (declaradas, e conferidas contra a entrada do BR-DWGD no lote 123):
  - o horário do serviço é tratado como UTC (o melhor acordo com a entrada do BR-DWGD sai com o dia fechando às 10h
    deste horário, isto é, 7h de Brasília, a hora de leitura da rede pluviométrica);
  - dia D = leituras de D−1 10:00 até antes de D 10:00, atribuídas ao dia da leitura (convenção da ANA);
  - dia válido = pelo menos 20 das 24 horas do dia com alguma leitura de chuva (mesma régua de 20 h do projeto);
  - mês: total dos dias válidos, dias válidos e fração de dias válidos; total de mês com dia faltando é parcial.

Uso:
    python scripts/download/chuva_ana_telemetria.py --codigo 77150000 --pluviometrico 02957003 --inicio 1996-03
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

RAIZ = Path(__file__).resolve().parents[1].parent
sys.path.insert(0, str(RAIZ / "scripts" / "download"))
sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
from nivel_rio_ana import BASE_URL_ANA, HEADERS  # noqa: E402
import conferencia  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("chuva_ana_telemetria")
PAUSA_S = 1.5
CORTE_UTC_H = 10
HORAS_MIN = 20
SCRIPT = "scripts/download/chuva_ana_telemetria.py"


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def pedir(codigo: str, ini: date, fim: date) -> str:
    r = requests.get(f"{BASE_URL_ANA}/DadosHidrometeorologicos", headers=HEADERS, timeout=180,
                     params={"codEstacao": codigo, "dataInicio": ini.strftime("%d/%m/%Y"), "dataFim": fim.strftime("%d/%m/%Y")})
    r.raise_for_status()
    return r.text


def linhas(xml: str) -> list[dict]:
    root = ET.fromstring(xml)
    return [{"data_hora": (t.findtext("DataHora") or "").strip(), "chuva_mm": t.findtext("Chuva"), "nivel_cm": t.findtext("Nivel")}
            for t in root.iter("DadosHidrometereologicos")]


def baixar_mes(codigo: str, ano: int, mes: int, cache: Path, forcar: bool) -> list[dict]:
    arq = cache / f"{ano:04d}-{mes:02d}.xml"
    hoje = date.today()
    recente = (ano, mes) >= ((hoje.replace(day=1) - timedelta(days=1)).year, (hoje.replace(day=1) - timedelta(days=1)).month)
    if arq.exists() and not forcar and not recente:
        return linhas(arq.read_text(encoding="utf-8"))
    ini = date(ano, mes, 1)
    fim = (date(ano + (mes == 12), mes % 12 + 1, 1) - timedelta(days=1))
    for passo in (None, 10, 3):
        try:
            if passo is None:
                txt = pedir(codigo, ini, fim)
                arq.write_text(txt, encoding="utf-8")
                time.sleep(PAUSA_S)
                return linhas(txt)
            partes, d = [], ini
            while d <= fim:
                f = min(d + timedelta(days=passo - 1), fim)
                partes.append(pedir(codigo, d, f))
                time.sleep(PAUSA_S)
                d = f + timedelta(days=1)
            out = [l for p in partes for l in linhas(p)]
            arq.write_text("\n".join(partes), encoding="utf-8")  # blocos concatenados: relidos um a um abaixo
            return out
        except (requests.RequestException, ET.ParseError) as e:
            log.warning("%04d-%02d em blocos de %s: %s", ano, mes, passo or "mês", e)
            time.sleep(5)
    raise RuntimeError(f"{ano:04d}-{mes:02d}: serviço falhou em todos os tamanhos de bloco")


def ler_cache(arq: Path) -> list[dict]:
    txt = arq.read_text(encoding="utf-8")
    if txt.count("<?xml") <= 1:
        return linhas(txt)
    return [l for p in txt.split("<?xml")[1:] for l in linhas("<?xml" + p)]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--codigo", default="77150000", help="código da plataforma telemétrica no serviço")
    ap.add_argument("--pluviometrico", default="02957003", help="código pluviométrico da estação no inventário da ANA")
    ap.add_argument("--inicio", default="1996-03", help="AAAA-MM")
    ap.add_argument("--fim", default=None, help="AAAA-MM (padrão: mês corrente)")
    ap.add_argument("--forcar", action="store_true")
    a = ap.parse_args()
    cache = RAIZ / "data" / "raw" / "ana_telemetria" / a.codigo
    cache.mkdir(parents=True, exist_ok=True)
    i0 = pd.Period(a.inicio, "M")
    i1 = pd.Period(a.fim, "M") if a.fim else pd.Period(date.today(), "M")
    todas = []
    for per in pd.period_range(i0, i1, freq="M"):
        arq = cache / f"{per.year:04d}-{per.month:02d}.xml"
        try:
            ls = baixar_mes(a.codigo, per.year, per.month, cache, a.forcar)
            if arq.exists() and arq.read_text(encoding="utf-8").count("<?xml") > 1:
                ls = ler_cache(arq)
        except RuntimeError as e:
            log.error("%s", e)
            continue
        todas += ls
        if per.month == 1 or per == i1:
            log.info("%s: %d leituras acumuladas", per, len(todas))
    if not todas:
        raise SystemExit("nenhuma leitura")
    df = pd.DataFrame(todas)
    df["data_hora"] = pd.to_datetime(df["data_hora"])
    df = df.drop_duplicates("data_hora").sort_values("data_hora")
    df["chuva_mm"] = pd.to_numeric(df["chuva_mm"], errors="coerce")
    df["nivel_cm"] = pd.to_numeric(df["nivel_cm"], errors="coerce")
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    ini_s, fim_s = df.data_hora.min().date(), df.data_hora.max().date()
    raw = RAIZ / "data" / "raw" / f"chuva_ana-telemetria-{a.codigo}_{ini_s}-a-{fim_s}_15min.csv"
    df[["data_hora", "chuva_mm", "nivel_cm"]].to_csv(raw, index=False)
    raw.with_suffix(".json").write_text(json.dumps({
        "arquivo": raw.name, "fonte": "ANA — Web Service legado telemetriaws1.ana.gov.br/ServiceANA.asmx, sem autenticação",
        "endereco_consultado": f"{BASE_URL_ANA}/DadosHidrometeorologicos", "codigo_plataforma": a.codigo,
        "codigo_pluviometrico_inventario": a.pluviometrico, "data_acesso": agora, "periodo_pedido": [str(i0), str(i1)],
        "n_leituras": int(len(df)), "n_leituras_com_chuva": int(df.chuva_mm.notna().sum()),
        "primeira_leitura_com_chuva": str(df.loc[df.chuva_mm.notna(), "data_hora"].min()),
        "ultima_leitura_com_chuva": str(df.loc[df.chuva_mm.notna(), "data_hora"].max()),
        "tamanho_bytes": raw.stat().st_size, "sha256": sha256(raw), "script": SCRIPT, "licenca": "dados abertos (ANA)",
        "campos": {"data_hora": "como o serviço devolve; tratado como UTC (ver docstring)", "chuva_mm": "chuva no intervalo",
                   "nivel_cm": "nível da régua (mesma plataforma)"},
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("bruto: %s (%d leituras)", raw.relative_to(RAIZ), len(df))

    c = df[df.chuva_mm.notna()].copy()
    c["dia"] = (c.data_hora - pd.Timedelta(hours=CORTE_UTC_H)).dt.normalize() + pd.Timedelta(days=1)
    c["hora"] = (c.data_hora - pd.Timedelta(hours=CORTE_UTC_H)).dt.floor("h")
    d = c.groupby("dia").agg(chuva_mm=("chuva_mm", "sum"), leituras=("chuva_mm", "size"), horas_com_leitura=("hora", "nunique"))
    dias = pd.date_range(d.index.min(), min(d.index.max(), pd.Timestamp(fim_s)), freq="D")
    d = d.reindex(dias)
    d.index.name = "data"
    d["leituras"] = d["leituras"].fillna(0).astype(int)
    d["horas_com_leitura"] = d["horas_com_leitura"].fillna(0).astype(int)
    d["dia_valido"] = d["horas_com_leitura"] >= HORAS_MIN
    d.loc[~d.dia_valido, "chuva_mm"] = float("nan")
    a0, a1 = d.index.min().year, d.index.max().year
    base = f"precipitacao_ana-{a.pluviometrico}-telemetria_{a0}-{a1}"
    regra = {"corte_do_dia_utc_h": CORTE_UTC_H, "atribuicao": "dia da leitura (D−1 10:00 até antes de D 10:00, horário do serviço tratado como UTC)",
             "dia_valido": f"≥ {HORAS_MIN} das 24 horas com alguma leitura de chuva; dia inválido fica sem total (nunca zero)"}
    meta = {"codigo_ibge": "4322400", "script": SCRIPT, "status": conferencia.STATUS_PENDENTE, "ligado_ao_portal": False,
            "fonte": "ANA, telemetria da plataforma 77150000 (régua de Uruguaiana), campo de chuva; estação pluviométrica 02957003 "
                     "\"URUGUAIANA\" no inventário (responsável ANA, operadora SGB-CPRM, telemétrica desde 03/1996)",
            "entrada": {"arquivo": str(raw.relative_to(RAIZ)), "sha256": sha256(raw)}, "regra": regra, "data_acesso": agora[:10],
            "licenca": "dados abertos (ANA)", "lote": "124",
            "aviso_qualidade": ("SÉRIE BRUTA, SEM CONTROLE DE QUALIDADE. A telemetria tem valores espúrios (ex.: 983 mm em "
                                "24/09/2012; 2012 soma mais de 4.000 mm) que a entrada do BR-DWGD (observed_data/pr.npz) "
                                "substituiu por zero; não usar em cálculo sem controle de qualidade (lote 124)"),
            "dias_com_total_acima_de_200_mm": {str(k.date()): float(v) for k, v in d.chuva_mm[d.chuva_mm > 200].items()},
            "conferencia_previa": "lote 123: total diário igual, em 87 % dos dias, à entrada 2957003 do BR-DWGD (observed_data/pr.npz); r = 0,995"}
    pd_ = RAIZ / "data" / "processed" / f"{base}_diario.csv"
    conferencia.gravar_produto(pd_, lambda p: d.reset_index().to_csv(p, index=False), {
        **meta, "descricao": "total diário de chuva da estação 02957003 (telemetria) e cobertura do dia",
        "periodo": [str(d.index.min().date()), str(d.index.max().date())], "dias_validos": int(d.dia_valido.sum()),
        "colunas": {"chuva_mm": "total do dia (vazio se o dia não é válido)", "leituras": "leituras de chuva no dia",
                    "horas_com_leitura": "horas com ao menos uma leitura", "dia_valido": regra["dia_valido"]}})
    m = d.groupby(d.index.to_period("M")).agg(chuva_mm=("chuva_mm", "sum"), dias_validos=("dia_valido", "sum"), dias=("dia_valido", "size"))
    m["fracao_dias_validos"] = m.dias_validos / m.index.days_in_month
    m["completo"] = m.dias_validos == m.index.days_in_month
    m.loc[m.dias_validos == 0, "chuva_mm"] = float("nan")
    m.index = m.index.astype(str)
    m.index.name = "mes"
    pm = RAIZ / "data" / "processed" / f"{base}_mensal.csv"
    conferencia.gravar_produto(pm, lambda p: m.reset_index().to_csv(p, index=False), {
        **meta, "descricao": "total mensal de chuva da estação 02957003 (telemetria), dias válidos e fração do mês",
        "colunas": {"chuva_mm": "soma dos dias válidos (parcial quando completo = False)", "dias_validos": "dias válidos no mês",
                    "fracao_dias_validos": "dias válidos / dias do mês", "completo": "todos os dias do mês válidos"}})
    log.info("produtos: %s e %s", pd_.relative_to(RAIZ), pm.relative_to(RAIZ))


if __name__ == "__main__":
    main()
