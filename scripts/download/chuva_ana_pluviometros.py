"""
Série histórica de chuva diária de pluviômetros da ANA (HidroWeb) e medida
de cobertura.

Fonte: serviço legado e público da ANA, sem cadastro, o mesmo usado em
scripts/download/nivel_rio_ana.py:
    GET https://telemetriaws1.ana.gov.br/ServiceANA.asmx/HidroSerieHistorica
        ?codEstacao=...&tipoDados=2&dataInicio=&dataFim=&nivelConsistencia=
tipoDados=2 = chuva. Cada registro é um mês, com Chuva01..Chuva31 e o nível
de consistência (1 = bruto, 2 = consistido). Quando o mesmo mês vem nos dois
níveis, fica o consistido.

Saídas:
    data/raw/ana_hidroweb/chuva_{codigo}.xml              resposta bruta
    data/processed/precipitacao_ana-{codigo}_{a0}-{a1}_diario.csv   (+ .json)
    data/processed/precipitacao_ana-pluviometros_cobertura-decada.csv (+ .json)

Mês completo = todos os dias do mês com valor (o campo vazio é falta; 0 é
"sem chuva").

Uso:
    python scripts/download/chuva_ana_pluviometros.py --estacoes 02957001 02957004
"""

import argparse
import calendar
import json
import logging
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("chuva_ana_pluviometros")

RAIZ = Path(__file__).resolve().parents[2]
DIR_RAW = RAIZ / "data" / "raw" / "ana_hidroweb"
DIR_PROC = RAIZ / "data" / "processed"
URL = "https://telemetriaws1.ana.gov.br/ServiceANA.asmx/HidroSerieHistorica"
HEADERS = {"User-Agent": "uruguaiana-clima-saude/1.0 (pesquisa academica)"}


def baixar(codigo: str, forcar: bool) -> Path:
    destino = DIR_RAW / f"chuva_{codigo}.xml"
    if destino.exists() and not forcar:
        logger.info("Já existe %s (%d bytes)", destino.name, destino.stat().st_size)
        return destino
    params = {"codEstacao": codigo, "dataInicio": "", "dataFim": "", "tipoDados": "2", "nivelConsistencia": ""}
    r = requests.get(URL, params=params, headers=HEADERS, timeout=600)
    r.raise_for_status()
    destino.write_bytes(r.content)
    logger.info("Baixado %s (%d bytes)", destino.name, len(r.content))
    return destino


def ler(caminho: Path) -> pd.DataFrame:
    raiz = ET.parse(caminho).getroot()
    linhas = []
    for el in raiz.iter():
        if not el.tag.endswith("SerieHistorica"):
            continue
        campos = {c.tag.split("}")[-1]: (c.text or "").strip() for c in el}
        mes = pd.Timestamp(campos["DataHora"][:10])
        for d in range(1, calendar.monthrange(mes.year, mes.month)[1] + 1):
            v = campos.get(f"Chuva{d:02d}", "")
            linhas.append({"data": mes.replace(day=d).date(), "chuva_mm": float(v) if v else None,
                           "nivel_consistencia": int(campos["NivelConsistencia"]),
                           "status": campos.get(f"Chuva{d:02d}Status")})
    df = pd.DataFrame(linhas)
    if df.empty:
        return df
    # mesmo dia em bruto (1) e consistido (2): fica o consistido
    return (df.sort_values("nivel_consistencia").drop_duplicates("data", keep="last")
              .sort_values("data").reset_index(drop=True))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--estacoes", nargs="+", default=["02957001", "02957004"])
    ap.add_argument("--forcar", action="store_true")
    ap.add_argument("--cobertura", default="precipitacao_ana-pluviometros_cobertura-decada.csv",
                    help="nome do CSV de cobertura por década em data/processed (lote 124: estação nova vai para arquivo "
                         "próprio, sem regravar o das estações já usadas no livro)")
    a = ap.parse_args()
    DIR_RAW.mkdir(parents=True, exist_ok=True)
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    cobertura = []
    for cod in a.estacoes:
        try:
            df = ler(baixar(cod, a.forcar))
        except (requests.RequestException, ET.ParseError, KeyError) as erro:
            logger.error("Estação %s: %s", cod, erro)
            continue
        if df.empty:
            logger.warning("Estação %s sem registros de chuva", cod)
            cobertura.append({"codigo": cod, "decada": None, "meses_com_registro": 0})
            continue
        df["data"] = pd.to_datetime(df["data"])
        validos = df[df["chuva_mm"].notna()]
        a0, a1 = df["data"].dt.year.min(), df["data"].dt.year.max()
        destino = DIR_PROC / f"precipitacao_ana-{cod}_{a0}-{a1}_diario.csv"
        df.to_csv(destino, index=False)
        destino.with_suffix(".json").write_text(json.dumps({
            "fonte": "ANA — HidroWeb, série histórica de chuva (serviço HidroSerieHistorica, tipoDados=2)",
            "url": URL, "parametros": {"codEstacao": cod, "tipoDados": 2}, "data_acesso": agora[:10],
            "data_processamento_utc": agora, "primeira_data_valida": str(validos["data"].min().date()),
            "ultima_data_valida": str(validos["data"].max().date()), "dias_validos": int(len(validos)),
            "niveis_consistencia": {int(k): int(v) for k, v in df["nivel_consistencia"].value_counts().items()},
            "transformacao": "registros mensais (Chuva01..31) expandidos para um dia por linha; consistido "
                             "prevalece sobre bruto",
            "script": "scripts/download/chuva_ana_pluviometros.py", "licenca": "dados abertos (ANA)",
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        m = df.assign(mes=df["data"].dt.to_period("M")).groupby("mes").agg(
            dias=("data", "count"), validos=("chuva_mm", "count"))
        m["completo"] = m["dias"] == m["validos"]
        m["decada"] = (m.index.year // 10) * 10
        for dec, g in m.groupby("decada"):
            cobertura.append({"codigo": cod, "decada": int(dec), "meses_com_registro": int(len(g)),
                              "meses_completos": int(g["completo"].sum()),
                              "pct_meses_completos_sobre_120": round(100 * g["completo"].sum() / 120, 1)})
        logger.info("%s: %s a %s, %d dias válidos", cod, validos["data"].min().date(),
                    validos["data"].max().date(), len(validos))
    cob = pd.DataFrame(cobertura)
    p = DIR_PROC / a.cobertura
    cob.to_csv(p, index=False)
    p.with_suffix(".json").write_text(json.dumps({
        "fonte": "ANA — HidroWeb", "url": URL, "data_processamento_utc": agora, "estacoes": a.estacoes,
        "transformacao": "mês completo = todos os dias com valor; percentual sobre os 120 meses da década "
                         "(década parcial no início ou no fim da série fica abaixo de 100% por construção)",
        "script": "scripts/download/chuva_ana_pluviometros.py",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(cob.to_string(index=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:  # registra e devolve erro sem traceback longo
        logger.error("%s", erro)
        sys.exit(1)
