"""Renda do Censo 2022 abaixo do município — rodada A63.

Baixa (idempotente, cache fora do git em data/raw/cache_renda_censo2022/):

1. Setor censitário — produto "Agregados por Setores Censitários: Rendimento do Responsável"
   (questionário básico, universo), arquivo nacional em CSV:
   ftp.ibge.gov.br/Censos/Censo_Demografico_2022/Agregados_por_Setores_Censitarios_Rendimento_do_Responsavel/
2. Área de ponderação (APOND) — "Resultados Gerais da Amostra por Áreas de Ponderação",
   zip das tabelas em xlsx de 23/11/2026 (posterior à errata de 06/11/2026); só as tabelas
   8.1, 8.2 e 8.3 (rendimento) são extraídas do zip.
3. Malha das APONDs 2022 da UF (gpkg) e o de-para setor 2022 → APOND 2022 da UF:
   geoftp.ibge.gov.br/recortes_para_fins_estatisticos/malha_de_areas_de_ponderacao/censo_demografico_2022/
4. Dicionários de dados (renda do responsável; malha das APONDs).

O recorte para o município (prefixo do código do setor / CD_MUN) é feito no processamento
(scripts/processamento/renda_censo2022_setor_apond.py); o nacional não é versionado.

Boas práticas: agente identificado, 2 s entre pedidos ao mesmo servidor, robots.txt
conferido em 2026-11-24 (ftp e geoftp: 404, sem restrição publicada).

Uso:
    python scripts/download/renda_censo2022_setor_apond.py [--uf 43] [--forcar]
"""

import argparse
import hashlib
import json
import logging
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests

RAIZ = Path(__file__).resolve().parents[2]
CACHE = RAIZ / "data" / "raw" / "cache_renda_censo2022"
HEADERS = {"User-Agent": "uruguaiana-clima-saude/1.0 (pesquisa academica)"}
PAUSA_S = 2.0

FTP = "https://ftp.ibge.gov.br/Censos/Censo_Demografico_2022/"
GEOFTP = "https://geoftp.ibge.gov.br/recortes_para_fins_estatisticos/malha_de_areas_de_ponderacao/censo_demografico_2022/"
SIGLAS_UF = {"43": "RS"}  # ampliar ao replicar para outra UF (nome do arquivo do IBGE usa a sigla)

ARQUIVOS = [
    # (chave, url, nome local)
    ("renda_setor_br", FTP + "Agregados_por_Setores_Censitarios_Rendimento_do_Responsavel/"
     "Agregados_por_setores_renda_responsavel_BR_20260508_csv.zip", "Agregados_por_setores_renda_responsavel_BR_20260508_csv.zip"),
    ("dicionario_renda", FTP + "Agregados_por_Setores_Censitarios_Rendimento_do_Responsavel/"
     "dicionario_de_dados_renda_responsavel_20260508.xlsx", "dicionario_de_dados_renda_responsavel_20260508.xlsx"),
    ("tabelas_apond", FTP + "Microdados_e_Areas_de_Ponderacao/Areas_de_Ponderacao/tabelas_xlsx_20261123.zip",
     "tabelas_xlsx_20261123.zip"),
    ("malha_apond_uf", GEOFTP + "APONDs2022_Geometrias/APONDs2022_{uf}_{sigla}.gpkg", "APONDs2022_{uf}_{sigla}.gpkg"),
    ("dicionario_malha_apond", GEOFTP + "APONDs2022_Geometrias/APONDs2022_DICIONARIO.xlsx", "APONDs2022_DICIONARIO.xlsx"),
    ("depara_setor_apond_uf", GEOFTP + "DePara_SetorCensit22xAPOND22/CSV/DePara_SetorCensit22xAPOND22_{uf}_{sigla}.csv",
     "DePara_SetorCensit22xAPOND22_{uf}_{sigla}.csv"),
    # A64: erro amostral publicado pelo IBGE para as APONDs (documentação dos microdados)
    ("coeficientes_variacao_apond", FTP + "Microdados_e_Areas_de_Ponderacao/Documentacao/%C3%81reas%20de%20pondera%C3%A7%C3%A3o/"
     "Coeficientes%20de%20varia%C3%A7%C3%A3o%20e%20de%20regress%C3%A3o.xlsx", "Coeficientes_de_variacao_e_de_regressao.xlsx"),
]
TABELAS_RENDIMENTO = ("Tab8_1.xlsx", "Tab8_2.xlsx", "Tab8_3.xlsx")

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("renda_censo2022_setor_apond")
_ultimo: dict[str, float] = {}


def _pausa(url: str) -> None:
    host = urlparse(url).netloc
    espera = PAUSA_S - (time.time() - _ultimo.get(host, 0))
    if espera > 0:
        time.sleep(espera)
    _ultimo[host] = time.time()


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def baixar(url: str, destino: Path, forcar: bool) -> dict:
    if destino.exists() and not forcar:
        log.info("já existe, não baixo de novo: %s", destino.name)
        meta = destino.with_name(destino.name + ".json")
        if meta.exists():
            return json.loads(meta.read_text(encoding="utf-8"))
    _pausa(url)
    log.info("baixando %s", url)
    tmp = destino.with_name(destino.name + ".parcial")
    try:
        with requests.get(url, headers=HEADERS, stream=True, timeout=300) as r:
            r.raise_for_status()
            ultima_mod = r.headers.get("Last-Modified")
            with open(tmp, "wb") as f:
                for b in r.iter_content(1 << 20):
                    f.write(b)
    except requests.RequestException as e:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"falha ao baixar {url}: {e}") from e
    tmp.replace(destino)
    reg = {"url": url, "arquivo": str(destino.relative_to(RAIZ)), "tamanho_bytes": destino.stat().st_size,
           "sha256": _sha256(destino), "last_modified_servidor": ultima_mod,
           "data_acesso": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "licenca": "dados públicos do IBGE (uso livre com citação da fonte)",
           "script": "scripts/download/renda_censo2022_setor_apond.py"}
    destino.with_name(destino.name + ".json").write_text(json.dumps(reg, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("gravado %s (%.1f MB)", destino.name, destino.stat().st_size / 1e6)
    return reg


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--uf", default="43", help="código IBGE da UF (malha e de-para das APONDs são por UF)")
    ap.add_argument("--forcar", action="store_true")
    a = ap.parse_args()
    sigla = SIGLAS_UF.get(a.uf)
    if not sigla:
        sys.exit(f"UF {a.uf} sem sigla em SIGLAS_UF")
    CACHE.mkdir(parents=True, exist_ok=True)
    for chave, url, nome in ARQUIVOS:
        url, nome = url.format(uf=a.uf, sigla=sigla), nome.format(uf=a.uf, sigla=sigla)
        baixar(url, CACHE / nome, a.forcar)
    # só as tabelas de rendimento saem do zip das APONDs (as demais ficam no zip, em cache)
    with zipfile.ZipFile(CACHE / "tabelas_xlsx_20261123.zip") as z:
        for membro in z.namelist():
            if Path(membro).name in TABELAS_RENDIMENTO:
                alvo = CACHE / "tabelas_apond_20261123" / Path(membro).name
                if not alvo.exists() or a.forcar:
                    alvo.parent.mkdir(parents=True, exist_ok=True)
                    alvo.write_bytes(z.read(membro))
                    log.info("extraída %s", alvo.relative_to(RAIZ))


if __name__ == "__main__":
    main()
