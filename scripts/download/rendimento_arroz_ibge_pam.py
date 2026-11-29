"""Rendimento médio do arroz em casca (kg/ha), valor PUBLICADO pelo IBGE — rodada A60.

IBGE, Produção Agrícola Municipal, SIDRA tabela 5457, variável 112 ("Rendimento médio da produção",
kg/ha), classificação 782, categoria 40102 ("Arroz (em casca)"), para o município, na mesma série de
anos do bruto da PAM já baixado (scripts/download/agropecuaria_ibge_pam_ppm.py).

Não se calcula rendimento por divisão: o valor é o publicado. A conferência contra produção / área
colhida fica no relatório da rodada, sem ajustar nada.

Boas práticas: agente identificado, 2 s entre pedidos, idempotente (não baixa de novo se o arquivo
existe; --forcar para refazer). O robots.txt de servicodados.ibge.gov.br não respondeu em 2026-11-24
(timeout); a API é a mesma já usada pelos demais downloads SIDRA do projeto.

Gera (data/raw, fora do git):
    rendimento-arroz_ibge-sidra-tabela5457-v112_{inicio}-{fim}_municipal.csv  (+ .json)

Uso:
    python scripts/download/rendimento_arroz_ibge_pam.py [--codigo-ibge 4322400] [--forcar]
"""

import argparse
import json
import logging
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

RAIZ = Path(__file__).resolve().parents[2]
RAW = RAIZ / "data" / "raw"
URL = "https://servicodados.ibge.gov.br/api/v3/agregados/5457/periodos/{ini}-{fim}/variaveis/112"
HEADERS = {"User-Agent": "uruguaiana-clima-saude/1.0 (pesquisa academica)"}
PAUSA_S = 2.0
CATEGORIA_ARROZ = "40102"  # classificação 782, "Arroz (em casca)" (metadados da tabela 5457)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("rendimento_arroz_ibge_pam")


def valor(s: str) -> float | None:
    # mesma convenção do bruto da PAM: "-" = zero real; "..", "...", "X" = ausente
    if s == "-":
        return 0.0
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--forcar", action="store_true")
    a = ap.parse_args()

    # mesma série do bruto da PAM já no projeto (anos de início e fim tirados do nome do arquivo)
    pams = sorted(RAW.glob("producao-agricola_ibge-sidra-tabela5457_*_municipal.csv"))
    if not pams:
        sys.exit("bruto da PAM ausente — rodar scripts/download/agropecuaria_ibge_pam_ppm.py")
    ini, fim = map(int, re.search(r"_(\d{4})-(\d{4})_municipal", pams[-1].name).groups())
    saida = RAW / f"rendimento-arroz_ibge-sidra-tabela5457-v112_{ini}-{fim}_municipal.csv"
    if saida.exists() and not a.forcar:
        log.info("já existe, não baixo de novo: %s", saida.relative_to(RAIZ))
        return

    url = URL.format(ini=ini, fim=fim)
    params = {"localidades": f"N6[{a.codigo_ibge}]", "classificacao": f"782[{CATEGORIA_ARROZ}]"}
    time.sleep(PAUSA_S)
    log.info("consultando %s %s", url, params)
    try:
        r = requests.get(url, params=params, headers=HEADERS, timeout=120)
        r.raise_for_status()
    except requests.RequestException as e:
        sys.exit(f"falha na consulta à SIDRA: {e}")
    bloco = r.json()[0]
    res = bloco["resultados"][0]
    cat = list(res["classificacoes"][0]["categoria"].values())[0]
    serie = res["series"][0]["serie"]
    df = pd.DataFrame([{"ano": int(p), "rendimento_medio_kg_ha": valor(v), "valor_na_fonte": v} for p, v in serie.items()])
    df.to_csv(saida, index=False, encoding="utf-8")
    saida.with_suffix(".json").write_text(json.dumps({
        "fonte": "IBGE — SIDRA, tabela 5457 (Produção Agrícola Municipal), variável 112 'Rendimento médio da produção'",
        "url_api": r.url, "tabela_sidra": 5457, "variavel": {"id": bloco["id"], "nome": bloco["variavel"], "unidade": bloco["unidade"]},
        "classificacao": {"id": 782, "categoria_id": CATEGORIA_ARROZ, "categoria": cat},
        "codigo_ibge": a.codigo_ibge, "periodo": f"{ini}-{fim}", "n_anos": int(len(df)),
        "anos_sem_valor": [int(x) for x in df.loc[df.rendimento_medio_kg_ha.isna(), "ano"]],
        "natureza": "valor publicado pelo IBGE, não calculado pelo projeto",
        "convencao_valores": {"-": "zero real", "..  ...  X": "ausente (null)"},
        "licenca": "dados abertos (IBGE)",
        "data_acesso": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "script": "scripts/download/rendimento_arroz_ibge_pam.py",
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("gravado %s (%d anos)", saida.relative_to(RAIZ), len(df))


if __name__ == "__main__":
    main()
