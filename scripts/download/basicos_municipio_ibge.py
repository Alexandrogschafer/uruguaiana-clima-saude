"""Dados básicos do município no IBGE — rodada A58.

Baixa, do geoftp do IBGE (organização do território):
  1. a tabela oficial de Áreas Territoriais do ano (AR_BR_RG_UF_RGINT_RGI_MUN_{ano}.xls),
     da qual se guarda o arquivo nacional (bruto) e a linha do município;
  2. a Malha Municipal digital do mesmo ano, recorte da UF (`{UF}_Municipios_{ano}.zip`),
     base dos cálculos de perímetro, limítrofes e divisa (scripts/processamento/basicos_municipio.py).

As áreas oficiais do IBGE são calculadas sobre essa mesma malha (nota da publicação), por isso o
ano das duas é o mesmo. Nada de Uruguaiana fica fixo: código IBGE e ano entram por argumento.

Boas práticas: agente identificado, 2 s entre pedidos ao mesmo servidor, idempotente (não baixa de
novo o que já existe). O geoftp.ibge.gov.br não publica robots.txt (404 em 2026-11-24): sem regra a
respeitar além da pausa.

Gera (data/raw, fora do git):
    data/raw/tabular/area-territorial_ibge_{ano}_brasil.xls  (+ .json)
    data/raw/vetor/municipios-uf-{uf}_ibge-malha-municipal_{ano}_vetorial.zip  (+ .json)

Uso:
    python scripts/download/basicos_municipio_ibge.py --codigo-ibge 4322400 --ano 2025
"""

import argparse
import hashlib
import json
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

RAIZ = Path(__file__).resolve().parents[2]
RAW_TAB = RAIZ / "data" / "raw" / "tabular"
RAW_VET = RAIZ / "data" / "raw" / "vetor"

HEADERS = {"User-Agent": "uruguaiana-clima-saude/1.0 (pesquisa academica)"}
PAUSA_S = 2.0
GEOFTP = "https://geoftp.ibge.gov.br/organizacao_do_territorio"
URL_AREAS = GEOFTP + "/estrutura_territorial/areas_territoriais/{ano}/AR_BR_RG_UF_RGINT_RGI_MUN_{ano}.xls"
URL_MALHA_UF = GEOFTP + "/malhas_territoriais/malhas_municipais/municipio_{ano}/UFs/{uf}/{uf}_Municipios_{ano}.zip"
# código IBGE da UF (2 primeiros dígitos do município) -> sigla, para montar o caminho do geoftp
UF_SIGLA = {"11": "RO", "12": "AC", "13": "AM", "14": "RR", "15": "PA", "16": "AP", "17": "TO", "21": "MA", "22": "PI",
            "23": "CE", "24": "RN", "25": "PB", "26": "PE", "27": "AL", "28": "SE", "29": "BA", "31": "MG", "32": "ES",
            "33": "RJ", "35": "SP", "41": "PR", "42": "SC", "43": "RS", "50": "MS", "51": "MT", "52": "GO", "53": "DF"}

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("basicos_municipio_ibge")
_ultimo_pedido = 0.0


def baixar(url: str, destino: Path) -> dict:
    """Baixa url para destino (se ainda não existe), com pausa de 2 s entre pedidos; devolve metadados do arquivo."""
    global _ultimo_pedido
    if destino.exists():
        log.info("já existe, não baixo de novo: %s", destino.relative_to(RAIZ))
        novo = False
    else:
        espera = PAUSA_S - (time.monotonic() - _ultimo_pedido)
        if espera > 0:
            time.sleep(espera)
        log.info("baixando %s", url)
        try:
            r = requests.get(url, headers=HEADERS, timeout=180)
            r.raise_for_status()
        except requests.RequestException as e:
            sys.exit(f"falha ao baixar {url}: {e}")
        finally:
            _ultimo_pedido = time.monotonic()
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(r.content)
        novo = True
    dados = destino.read_bytes()
    log.info("%s: %.1f KB", destino.name, len(dados) / 1024)
    return {"url": url, "arquivo": str(destino.relative_to(RAIZ)), "tamanho_bytes": len(dados),
            "sha256": hashlib.sha256(dados).hexdigest(), "baixado_nesta_execucao": novo}


def gravar_meta(destino: Path, meta: dict) -> None:
    caminho = destino.with_suffix(".json")
    anterior = json.loads(caminho.read_text(encoding="utf-8")) if caminho.exists() else {}
    if not meta.pop("baixado_nesta_execucao") and "data_acesso" in anterior:
        meta["data_acesso"] = anterior["data_acesso"]  # a data de acesso é a da coleta, não a da reexecução
    caminho.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--ano", default="2025", help="ano da publicação de áreas e da malha municipal")
    a = ap.parse_args()
    uf = UF_SIGLA[a.codigo_ibge[:2]]
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")

    # 1. áreas territoriais (xls nacional)
    xls = RAW_TAB / f"area-territorial_ibge_{a.ano}_brasil.xls"
    m = baixar(URL_AREAS.format(ano=a.ano), xls)
    tab = pd.read_excel(xls, dtype=str)
    col_cod = next(c for c in tab.columns if c.upper().startswith("CD_MUN"))
    linha = tab[tab[col_cod].str.strip() == a.codigo_ibge]
    if len(linha) != 1:
        sys.exit(f"município {a.codigo_ibge} não encontrado (ou repetido) na tabela de áreas {a.ano}")
    gravar_meta(xls, {**m,
        "fonte": f"IBGE — Áreas Territoriais {a.ano} (Diretoria de Geociências, Coordenação de Estruturas Territoriais)",
        "pagina": "https://www.ibge.gov.br/geociencias/organizacao-do-territorio/estrutura-territorial/15761-areas-dos-municipios.html",
        "licenca": "dados abertos (IBGE)", "data_acesso": agora,
        "colunas": list(tab.columns), "n_linhas": int(len(tab)),
        "linha_do_municipio": {k: (None if pd.isna(v) else str(v)) for k, v in linha.iloc[0].items()},
        "transformacao_aplicada": "nenhuma: arquivo nacional como publicado; a linha do município é só copiada aqui"})

    # 2. malha municipal da UF
    zp = RAW_VET / f"municipios-uf-{uf.lower()}_ibge-malha-municipal_{a.ano}_vetorial.zip"
    m = baixar(URL_MALHA_UF.format(ano=a.ano, uf=uf), zp)
    gravar_meta(zp, {**m,
        "fonte": f"IBGE — Malha Municipal digital {a.ano}, recorte {uf} (shapefile, SIRGAS 2000 geográfico)",
        "pagina": "https://www.ibge.gov.br/geociencias/organizacao-do-territorio/malhas-territoriais/15774-malhas.html",
        "licenca": "dados abertos (IBGE)", "data_acesso": agora,
        "transformacao_aplicada": "nenhuma: zip como publicado"})


if __name__ == "__main__":
    main()
