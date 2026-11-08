"""
Camadas de contexto regional para o mapa de localização (figura 1.1 do livro).

- IBGE, API de Malhas: limites das UFs do Brasil e municípios da UF do
  município de estudo (UF = dois primeiros dígitos do código IBGE).
- Natural Earth 1:10m (domínio público): países e localidades, para mostrar o
  outro lado da fronteira (Argentina, Uruguai) sem camada com restrição.

Idempotente: não baixa de novo o que já existe (use --forcar). Grava cada
arquivo em data/raw/vetor/ com .json irmão (fonte, URL, data, tamanho). Os
dados ficam no CRS original (IBGE: EPSG:4674; Natural Earth: EPSG:4326); a
reprojeção para EPSG:31981 acontece em quem lê.

Uso:
    python scripts/download/contexto_regional.py [--codigo-ibge 4322400] [--forcar]
"""

from __future__ import annotations

import argparse
import json
import logging
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import requests
from shapely.geometry import box

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("contexto_regional")

RAIZ = Path(__file__).resolve().parents[2]
SAIDA = RAIZ / "data" / "raw" / "vetor"
MALHAS = "https://servicodados.ibge.gov.br/api/v3/malhas"
NE = "https://naciscdn.org/naturalearth/10m/cultural/{nome}.zip"
# Recorte do Natural Earth: Cone Sul em volta do RS (lon/lat). Evita gravar o mundo inteiro.
QUADRO_NE = (-66.0, -36.0, -46.0, -24.0)


def _get(url: str, **params) -> requests.Response:
    try:
        r = requests.get(url, params=params, timeout=120, headers={"User-Agent": "climapampa-figuras/1.0"})
        r.raise_for_status()
    except requests.RequestException as erro:
        raise RuntimeError(f"falha ao baixar {url}: {erro}") from erro
    logger.info("baixado %s (%.1f KB)", r.url, len(r.content) / 1024)
    return r


def _meta(destino: Path, fonte: str, url: str, licenca: str, n: int, transf: str) -> None:
    destino.with_suffix(".json").write_text(json.dumps({
        "fonte": fonte, "url": url, "licenca": licenca, "feicoes": n,
        "tamanho_bytes": destino.stat().st_size,
        "data_acesso": datetime.now(timezone.utc).isoformat(),
        "data_processamento": datetime.now(timezone.utc).isoformat(),
        "transformacao_aplicada": transf,
    }, ensure_ascii=False, indent=2), encoding="utf-8")


def malha_ibge(caminho: str, destino: Path, forcar: bool, **params) -> None:
    if destino.exists() and not forcar:
        logger.info("já existe %s", destino.name)
        return
    r = _get(f"{MALHAS}/{caminho}", formato="application/vnd.geo+json", **params)
    g = gpd.GeoDataFrame.from_features(r.json()["features"], crs="EPSG:4674")
    g.to_file(destino, driver="GPKG")
    _meta(destino, "IBGE — API de Malhas Territoriais", r.url, "dados abertos (IBGE)", len(g),
          "sem transformação (GeoJSON da API gravado em GPKG, EPSG:4674)")


def natural_earth(nome: str, destino: Path, forcar: bool) -> None:
    if destino.exists() and not forcar:
        logger.info("já existe %s", destino.name)
        return
    url = NE.format(nome=nome)
    r = _get(url)
    with tempfile.TemporaryDirectory() as tmp:  # zip fora do repositório; leitura sem executar nada
        z = Path(tmp) / f"{nome}.zip"
        z.write_bytes(r.content)
        with zipfile.ZipFile(z) as zf:
            zf.extractall(tmp)
        g = gpd.read_file(Path(tmp) / f"{nome}.shp")
    g = g[g.intersects(box(*QUADRO_NE))].copy()
    g.to_file(destino, driver="GPKG")
    _meta(destino, "Natural Earth 1:10m (v5)", url, "domínio público (Natural Earth)", len(g),
          f"recorte às feições que tocam o quadro lon/lat {QUADRO_NE}; EPSG:4326")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--forcar", action="store_true")
    a = ap.parse_args()
    uf = a.codigo_ibge[:2]
    SAIDA.mkdir(parents=True, exist_ok=True)
    malha_ibge("paises/BR", SAIDA / "limites-uf_ibge-malhas_atual_vetorial.gpkg", a.forcar,
               intrarregiao="UF", qualidade="intermediaria")
    malha_ibge(f"estados/{uf}", SAIDA / f"municipios-uf-{uf}_ibge-malhas_atual_vetorial.gpkg", a.forcar,
               intrarregiao="municipio", qualidade="intermediaria")
    natural_earth("ne_10m_admin_0_countries", SAIDA / "paises_natural-earth_v5_10m.gpkg", a.forcar)
    natural_earth("ne_10m_populated_places", SAIDA / "localidades_natural-earth_v5_10m.gpkg", a.forcar)


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.error("%s", erro)
        raise SystemExit(1)
