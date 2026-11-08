"""
SISDEPEN (Senappen/MJSP) — Levantamento de Informações Penais, base de
dados por estabelecimento, em https://www.gov.br/senappen/pt-br/servicos/sisdepen/bases-de-dados
(CSV público, sem cadastro; um arquivo por ciclo semestral).

Extrai, para cada estabelecimento do município: capacidade (soma dos
campos 1.3 por sexo), população prisional (4.1, total e por sexo) e
população por faixa etária e sexo (5.1). Não grava endereço, telefone nem
CEP.

Saídas:
    data/raw/sisdepen/{arquivo do ciclo}.csv
    data/processed/prisional_sisdepen_atual_estabelecimento.csv (+ .json)

Uso:
    python scripts/download/prisional_sisdepen.py --codigo-ibge 4322400
"""

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("prisional_sisdepen")

RAIZ = Path(__file__).resolve().parents[2]
DIR_RAW = RAIZ / "data" / "raw" / "sisdepen"
DIR_PROC = RAIZ / "data" / "processed"
HEADERS = {"User-Agent": "uruguaiana-clima-saude/1.0 (pesquisa academica)"}
BASE = "https://www.gov.br/senappen/pt-br/servicos/sisdepen/bases-de-dados/"
# ciclo mais recente publicado em 2026-11-07 (19º ciclo, 2º semestre de 2025)
CICLO = "2025/19o-ciclo-base-de-dados-2025-2-semestre.csv"


def num(s: pd.Series) -> float:
    # o CSV usa ponto decimal ("71.0"); vírgula, se aparecer, vira ponto
    return pd.to_numeric(s.astype(str).str.replace(",", ".", regex=False), errors="coerce").sum(min_count=1)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--ciclo", default=CICLO, help="caminho do CSV relativo à página de bases de dados")
    ap.add_argument("--forcar", action="store_true")
    a = ap.parse_args()
    DIR_RAW.mkdir(parents=True, exist_ok=True)
    bruto = DIR_RAW / Path(a.ciclo).name
    url = BASE + a.ciclo + "/@@download/file"
    if a.forcar or not bruto.exists():
        r = requests.get(url, headers=HEADERS, timeout=300)
        r.raise_for_status()
        bruto.write_bytes(r.content)
        logger.info("Baixado %s (%d bytes)", bruto.name, len(r.content))
    df = pd.read_csv(bruto, sep=";", dtype=str, low_memory=False)
    u = df[df["Código IBGE"].astype(str).str[:6] == a.codigo_ibge[:6]]
    if u.empty:
        logger.warning("Nenhum estabelecimento no município")

    linhas = []
    cap = [c for c in df.columns if c.startswith("1.3 Capacidade")]
    pop = [c for c in df.columns if c.startswith("4.1 População prisional |")]
    idade = [c for c in df.columns if c.startswith("5.1 ") and c.count("|") == 2]
    for _, e in u.iterrows():
        base = {"ciclo": e["ciclo"], "referencia": e["Referência"], "estabelecimento": e["Nome do Estabelecimento"],
                "tipo": e["Tipo do Estabelecimento"], "situacao": e["Situação do Estabelecimento"],
                "preenchimento": e["Situação de Preenchimento"], "ambito": e["Âmbito"],
                "destinacao_sexo": e.get("1.1 Estabelecimento originalmente destinado a pessoa privadas de liberdade do sexo")}
        linha = dict(base)
        for sexo in ["Masculino", "Feminino", "Total"]:
            linha[f"capacidade_{sexo.lower()}"] = num(e[[c for c in cap if c.endswith(f"| {sexo}")]])
            linha[f"populacao_{sexo.lower()}"] = num(e[[c for c in pop if c.endswith(sexo)
                                                        and c != "4.1 População prisional | Total"]])
        # a soma das colunas 1.3 terminadas em "Total" conta um subtotal duas vezes; total = M + F
        linha["capacidade_total"] = linha["capacidade_masculino"] + linha["capacidade_feminino"]
        linha["populacao_total_campo_4_1"] = num(e[["4.1 População prisional | Total"]])
        linha["faixa_etaria_informada"] = e.get("5.1 Quantidade de pessoas privadas de liberdade por faixa "
                                                "etária | O estabelecimento tem condições de obter estas "
                                                "informações em seus registros?")
        for c in idade:
            _, faixa, sexo = [p.strip() for p in c.split("|")]
            linha[f"idade_{faixa.replace(' ', '_')}_{sexo.lower()}"] = num(e[[c]])
        linhas.append(linha)
    tab = pd.DataFrame(linhas)
    destino = DIR_PROC / "prisional_sisdepen_atual_estabelecimento.csv"
    tab.to_csv(destino, index=False)
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    destino.with_suffix(".json").write_text(json.dumps({
        "fonte": "SISDEPEN — Senappen/MJSP, Levantamento de Informações Penais", "url": url,
        "ciclo": a.ciclo, "referencia": sorted(tab["referencia"].unique().tolist()) if len(tab) else None,
        "codigo_ibge": a.codigo_ibge, "data_acesso": agora[:10], "data_processamento_utc": agora,
        "licenca": "dados abertos (gov.br)", "autodeclarado": "preenchido pelas unidades e validado pela Senappen",
        "transformacao": "capacidade = soma dos campos 1.3 por sexo, total = masculino + feminino; população = soma dos campos 4.1 por sexo "
                         "(e o total 4.1 publicado, para conferência); faixa etária = campos 5.1; sem endereço, "
                         "CEP ou telefone",
        "script": "scripts/download/prisional_sisdepen.py",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(tab.T.to_string())


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.error("%s", erro)
        sys.exit(1)
