"""
Baixa as planilhas públicas de resultados do SINISA (Sistema Nacional de
Informações em Saneamento Básico, Ministério das Cidades), que substituiu o
SNIS a partir da coleta de 2024.

Publicações (páginas oficiais, conferidas em 2026-11-07):
- SINISA 2024, ano de referência 2023:
  https://www.gov.br/cidades/pt-br/acesso-a-informacao/acoes-e-programas/saneamento/sinisa/resultados-sinisa
- SINISA 2025, ano de referência 2024:
  https://www.gov.br/cidades/pt-br/acesso-a-informacao/acoes-e-programas/saneamento/sinisa/resultados-sinisa/resultados-sinisa-2025

Acesso: público, sem login. O login gov.br só existe na "Área do prestador",
que serve para declarar dados, não para consultar. Observação técnica: o
servidor responde 403 a requisições HEAD nesses arquivos, mas 200 a GET;
por isso o script não usa HEAD.

Legado SNIS: as planilhas anuais de Água e Esgoto (Planilhas_AE{ano}.zip)
estão públicas no caminho /cidades/ do gov.br só para os anos de referência
2020, 2021 e 2022 (testado de 1995 a 2023 em 2026-11-07). O caminho antigo
/mdr/ continua redirecionando para login. A série 1995-2019 só existe no
app público "Série Histórica" (app4.cidades.gov.br/serieHistorica, JSF,
sem exportação por URL), que este script não automatiza.

Saída: data/raw/sinisa/ref{ano}/ e data/raw/snis/ref{ano}/ {arquivo original} + _manifesto.json
(URL, bytes, sha256, data de acesso). Idempotente: não rebaixa o que já
existe, salvo com --forcar.

Uso:
    python scripts/download/saneamento_sinisa.py
    python scripts/download/saneamento_sinisa.py --forcar
"""

import argparse
import hashlib
import json
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("saneamento_sinisa")

RAIZ = Path(__file__).resolve().parents[2]
DIR_RAW = RAIZ / "data" / "raw" / "sinisa"
MANIFESTO = DIR_RAW / "_manifesto.json"
HEADERS = {"User-Agent": "uruguaiana-clima-saude/1.0 (pesquisa academica)"}
BASE = "https://www.gov.br/cidades/pt-br/acesso-a-informacao/acoes-e-programas/saneamento/sinisa/"
BASE_SNIS = "https://www.gov.br/cidades/pt-br/acesso-a-informacao/acoes-e-programas/saneamento/snis/produtos-do-snis/diagnosticos/"

# (ano de referência, módulo, caminho relativo a BASE) — como linkado nas páginas de resultados
ARQUIVOS = [
    (2024, "gestao_municipal", "resultados-sinisa/copy_of_SINISA_GESTAO_MUNICIPAL_Informacoes_2024.xlsx"),
    (2024, "agua", "resultados-sinisa/SINISA_Resultados_Ref2024.zip"),
    (2024, "esgoto", "resultados-sinisa/SINISA_ESGOTO_Planilhas_2024.zip"),
    (2024, "residuos", "resultados-sinisa/SINISA_RESIDUOS_planilhas_2024.zip"),
    (2024, "aguas_pluviais", "resultados-sinisa/SINISA_AGUASPLUVIAIS_Informacoes_Indicadores_2025.zip"),
    (2023, "gestao_municipal", "resultados-sinisa/SINISA_GESTAOMUNICIPAL_Informacoes_2023.xlsx"),
    (2023, "agua", "arquivos/SINISA_Resultados_Ref2023.zip"),
    (2023, "residuos", "resultados-sinisa/SINISA_RESIDUOS_Planilhas_2023.rar"),
    (2023, "aguas_pluviais", "resultados-sinisa/SINISA_AGUASPLUVIAIS_PLANILHAS_2023_V224042025.rar"),
]
# legado SNIS, Água e Esgoto (sistema, ano de referência, arquivo)
ARQUIVOS_SNIS = [(2020, "Planilhas_AE2020.zip"), (2021, "Planilhas_AE2021.zip"), (2022, "Planilhas_AE2022.zip")]


def baixar(url: str, destino: Path, sessao: requests.Session) -> requests.Response:
    """GET com 3 tentativas; grava em .parcial e renomeia só no fim (nada de arquivo truncado)."""
    for tentativa in range(1, 4):
        try:
            with sessao.get(url, timeout=120, stream=True) as r:
                r.raise_for_status()
                tipo = r.headers.get("content-type", "")
                if "html" in tipo:  # página de erro/login no lugar do arquivo
                    raise RuntimeError(f"{url} devolveu HTML ({tipo}), não o arquivo")
                tmp = destino.with_suffix(destino.suffix + ".parcial")
                with open(tmp, "wb") as f:
                    for bloco in r.iter_content(1 << 20):
                        f.write(bloco)
                tmp.replace(destino)
                return r
        except (requests.RequestException, RuntimeError) as erro:
            logger.warning("Falha em %s (tentativa %d/3): %s", url, tentativa, erro)
            if tentativa == 3:
                raise
            time.sleep(2 ** tentativa)


def main() -> None:
    ap = argparse.ArgumentParser(description="Baixa as planilhas públicas do SINISA")
    ap.add_argument("--forcar", action="store_true")
    a = ap.parse_args()

    manifesto = json.loads(MANIFESTO.read_text(encoding="utf-8")) if MANIFESTO.exists() else {}
    sessao = requests.Session()
    sessao.headers.update(HEADERS)
    falhas = 0
    alvos = [(DIR_RAW / f"ref{ano}", ano, modulo, BASE + rel) for ano, modulo, rel in ARQUIVOS]
    alvos += [(RAIZ / "data" / "raw" / "snis" / f"ref{ano}", ano, "snis_agua_esgoto", BASE_SNIS + nome)
              for ano, nome in ARQUIVOS_SNIS]
    for pasta, ano, modulo, url in alvos:
        pasta.mkdir(parents=True, exist_ok=True)
        destino = pasta / url.rsplit("/", 1)[-1]
        if destino.exists() and not a.forcar:
            logger.info("Já existe: %s (%d bytes)", destino.relative_to(RAIZ), destino.stat().st_size)
            continue
        try:
            r = baixar(url, destino, sessao)
        except Exception as erro:  # registra e segue para os outros módulos
            logger.error("Não baixado: %s — %s", url, erro)
            falhas += 1
            continue
        manifesto[str(destino.relative_to(RAIZ))] = {
            "url": url, "ano_referencia": ano, "modulo": modulo, "bytes": destino.stat().st_size,
            "sha256": hashlib.sha256(destino.read_bytes()).hexdigest(),
            "last_modified": r.headers.get("last-modified"),
            "acesso_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        logger.info("Baixado: %s <- %s (%d bytes)", destino.relative_to(RAIZ), url, destino.stat().st_size)
    MANIFESTO.write_text(json.dumps(manifesto, ensure_ascii=False, indent=2), encoding="utf-8")
    sys.exit(1 if falhas else 0)


if __name__ == "__main__":
    main()
