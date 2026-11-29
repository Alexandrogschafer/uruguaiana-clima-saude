"""
Série ANUAL de uso e cobertura do solo do MapBiomas Brasil, recortada pelo
município, extraída pelo Google Earth Engine em duas coleções (rodada A79):

    Coleção 10, coverage_v2 — 1985 a 2024
        projects/mapbiomas-public/assets/brazil/lulc/collection10/mapbiomas_brazil_collection10_coverage_v2
    Coleção 11, coverage_v3 — 1985 a 2025
        projects/mapbiomas-public/assets/brazil/lulc/collection11/mapbiomas_brazil_collection11_coverage_v3

Saídas (uma por coleção e ano, cada uma com .json irmão):

    data/raw/raster/mapbiomas_anual/uso-solo_mapbiomas-c10-v2_<ano>_30m.tif
    data/raw/raster/mapbiomas_anual/uso-solo_mapbiomas-c11-v3_<ano>_30m.tif

e as legendas oficiais de cada coleção, como baixadas:

    data/raw/tabular/mapbiomas_legendas/legenda_mapbiomas-c10_oficial.csv
    data/raw/tabular/mapbiomas_legendas/legenda_mapbiomas-c11_oficial.csv

Nome: coleção e versão do asset ficam explícitas (c10-v2, c11-v3). O site chama
de "Coleção 10.1" o asset collection10_1/coverage_v1; ele NÃO é usado aqui.

Decisões
--------
- Por que Earth Engine: desde a A73 o bucket público nega leitura anônima
  (HTTP 403), e o asset do EE é o único acesso às duas coleções.
- Projeto do EE: lido de EE_PROJECT. O valor nunca é escrito em log, .json,
  catálogo ou relatório. A URL de download do EE contém o projeto, por isso
  ela não é logada nem gravada e mensagens de erro são sanitizadas.
- Grade: 30 m em EPSG:31981, origem alinhada a múltiplos de 30 m e cobrindo o
  retângulo envolvente do município. O EE reprojeta do EPSG:4326 nativo
  (~30 m) por vizinho mais próximo (padrão do EE; adequado a classes). As duas
  coleções caem exatamente na MESMA grade, o que permite a comparação pixel a
  pixel sem reamostragem local.
- Recorte: malha de setores do Censo 2022 do IBGE dissolvida pelo código do
  município (carregar_municipio_censo2022). Pixel entra se o centro está no
  polígono. Fora do polígono grava 0 (nodata); 0 não é classe do MapBiomas.
  Pixel dentro do polígono sem classe no asset também vem 0 do EE e é contado
  no .json como "sem_classe_dentro_km2".
- Idempotência: arquivo existente é aceito se abre, tem a grade esperada e o
  SHA-256 confere com o .json irmão; senão, é baixado de novo.
- Pausa de 2 s entre requisições (regra de coleta do projeto).

Uso:
    export EE_PROJECT=...   # fora do repositório
    python scripts/download/uso-solo_mapbiomas_ee_anual.py --codigo-ibge 4322400
    python scripts/download/uso-solo_mapbiomas_ee_anual.py --codigo-ibge 4322400 --colecoes c11-v3 --anos 2020,2024
"""

import argparse
import hashlib
import io
import json
import logging
import math
import os
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
import requests
from rasterio.features import geometry_mask
from rasterio.transform import Affine

sys.path.append(str(Path(__file__).resolve().parents[1] / "utils"))
from recorte_municipio import CRS_PADRAO, carregar_municipio_censo2022  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

RAIZ = Path(__file__).resolve().parents[2]
DIR_RASTER = RAIZ / "data" / "raw" / "raster" / "mapbiomas_anual"
DIR_LEGENDA = RAIZ / "data" / "raw" / "tabular" / "mapbiomas_legendas"

RESOLUCAO_M = 30
PAUSA_S = 2.0
USER_AGENT = "script-pesquisa-ClimaPampa/1.0"
PROCEDENCIA_PROJETO_EE = "projeto do Earth Engine informado por variável de ambiente"

COLECOES = {
    "c10-v2": {
        "nome": "MapBiomas Brasil — Coleção 10, coverage_v2",
        "asset": "projects/mapbiomas-public/assets/brazil/lulc/collection10/mapbiomas_brazil_collection10_coverage_v2",
        "anos": (1985, 2024),
        "legenda_url": "https://brasil.mapbiomas.org/wp-content/uploads/sites/4/2025/08/Codigos-da-legenda-colecao-10.zip",
        "legenda_arquivo": "legenda_mapbiomas-c10_oficial.csv",
        "observacao": ("não é a 'Coleção 10.1' (asset collection10_1/coverage_v1); "
                       "a A78 mostrou que os nove rasters municipais do bucket collection_10 correspondem a esta v2"),
    },
    "c11-v3": {
        "nome": "MapBiomas Brasil — Coleção 11, coverage_v3",
        "asset": "projects/mapbiomas-public/assets/brazil/lulc/collection11/mapbiomas_brazil_collection11_coverage_v3",
        "anos": (1985, 2025),
        "legenda_url": "https://brasil.mapbiomas.org/wp-content/uploads/sites/3/2026/08/legend_code_mapbiomas_brazil_collection_11.csv",
        "legenda_arquivo": "legenda_mapbiomas-c11_oficial.csv",
        "observacao": "propriedade do asset class_remap '13->77'",
    },
}
LICENCA = ("CC-BY, conforme os fact sheets da Coleção 10 (p. 59) e da Coleção 11 "
           "(Factsheet-Colecao-11-12082026-1.pdf, p. 33): dados públicos, abertos e gratuitos mediante "
           "referência da fonte; versão da CC-BY não declarada; a página geral de termos do MapBiomas "
           "fala em CC-BY-SA (divergência registrada no catálogo)")


def _sanitizar(texto: str) -> str:
    """Remove o identificador do projeto do EE de qualquer mensagem antes de logar."""
    projeto = os.environ.get("EE_PROJECT")
    return texto.replace(projeto, "<EE_PROJECT>") if projeto else texto


def inicializar_ee():
    """ee.Initialize com o projeto de EE_PROJECT; falha clara se faltar a variável ou a credencial."""
    if not os.environ.get("EE_PROJECT"):
        raise SystemExit("ERRO: variável de ambiente EE_PROJECT não definida. Defina-a fora do repositório "
                         "(ex.: export EE_PROJECT=...) e rode de novo.")
    import ee
    try:
        ee.Initialize(project=os.environ["EE_PROJECT"])
    except Exception as erro:  # credencial ausente/expirada: parar, sem contornar
        raise SystemExit("ERRO: ee.Initialize() falhou (credencial do Earth Engine?). "
                         f"Rode 'earthengine authenticate' fora do script. Detalhe: {_sanitizar(str(erro))}")
    return ee


def sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def baixar_legenda(chave: str, sessao: requests.Session) -> Path:
    """Baixa (uma vez) a legenda oficial da coleção e grava CSV normalizado + .json irmão."""
    cfg = COLECOES[chave]
    destino = DIR_LEGENDA / cfg["legenda_arquivo"]
    if destino.exists() and destino.with_suffix(".json").exists():
        logger.info("Legenda %s já em disco (%s)", chave, destino.name)
        return destino
    DIR_LEGENDA.mkdir(parents=True, exist_ok=True)
    time.sleep(PAUSA_S)
    r = sessao.get(cfg["legenda_url"], timeout=60)
    r.raise_for_status()
    if cfg["legenda_url"].endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            nome = [n for n in z.namelist() if n.lower().endswith(".csv")][0]
            bruto = z.read(nome).decode("utf-8")
        df = pd.read_csv(io.StringIO(bruto), sep="\t")
        df = df.rename(columns={"Class_ID": "class_id", "Descricao": "class_name_pt_br",
                                "Description": "class_name_en", "Color": "hex_code", "Level": "nivel"})
    else:
        df = pd.read_csv(io.BytesIO(r.content))
    for col in ("class_name_pt_br", "class_name_en"):
        df[col] = df[col].astype(str).str.strip()
    df.to_csv(destino, index=False)
    destino.with_suffix(".json").write_text(json.dumps({
        "fonte": cfg["nome"] + " — legenda oficial de códigos",
        "url": cfg["legenda_url"], "bytes_baixados": len(r.content),
        "data_acesso": datetime.now(timezone.utc).isoformat(),
        "transformacao_aplicada": "colunas renomeadas para class_id, class_name_pt_br, class_name_en, hex_code; "
                                  "espaços nas pontas dos nomes removidos",
        "n_codigos": int(len(df)),
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info("Legenda %s: %d códigos, %d bytes, de %s", chave, len(df), len(r.content), cfg["legenda_url"])
    return destino


def grade_municipio(municipio) -> tuple[Affine, int, int]:
    """Grade de 30 m alinhada a múltiplos de 30 m, cobrindo o retângulo do município."""
    minx, miny, maxx, maxy = municipio.total_bounds
    x0 = math.floor(minx / RESOLUCAO_M) * RESOLUCAO_M
    y1 = math.ceil(maxy / RESOLUCAO_M) * RESOLUCAO_M
    largura = math.ceil((maxx - x0) / RESOLUCAO_M)
    altura = math.ceil((y1 - miny) / RESOLUCAO_M)
    return Affine(RESOLUCAO_M, 0, x0, 0, -RESOLUCAO_M, y1), largura, altura


def arquivo_integro(tif: Path, transform: Affine, largura: int, altura: int) -> bool:
    meta_p = tif.with_suffix(".json")
    if not (tif.exists() and meta_p.exists()):
        return False
    try:
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        with rasterio.open(tif) as src:
            ok = (src.crs.to_epsg() == 31981 and src.width == largura and src.height == altura
                  and src.transform.almost_equals(transform))
        return ok and meta.get("sha256") == sha256(tif)
    except Exception as erro:
        logger.warning("%s ilegível (%s): será baixado de novo", tif.name, erro)
        return False


def baixar_ano(ee, chave, ano, transform, largura, altura, dentro, codigo_ibge, sessao) -> bool:
    cfg = COLECOES[chave]
    tif = DIR_RASTER / f"uso-solo_mapbiomas-{chave}_{ano}_30m.tif"
    if arquivo_integro(tif, transform, largura, altura):
        logger.info("%s já existe e está íntegro — pulando", tif.name)
        return False
    banda = f"classification_{ano}"
    imagem = ee.Image(cfg["asset"]).select(banda).toUint8()
    params = {"bands": [banda], "crs": CRS_PADRAO,
              "crs_transform": [transform.a, 0, transform.c, 0, transform.e, transform.f],
              "dimensions": f"{largura}x{altura}", "format": "GEO_TIFF"}
    time.sleep(PAUSA_S)
    try:
        url = imagem.getDownloadURL(params)  # contém o projeto do EE: não logar
        time.sleep(PAUSA_S)
        r = sessao.get(url, timeout=600)
        r.raise_for_status()
    except Exception as erro:
        raise RuntimeError(f"Falha ao baixar {chave} {ano} do Earth Engine: {_sanitizar(str(erro))}") from None
    with rasterio.MemoryFile(r.content) as mem, mem.open() as src:
        dados = src.read(1)
        if (src.width, src.height) != (largura, altura) or not src.transform.almost_equals(transform):
            raise RuntimeError(f"{chave} {ano}: grade devolvida pelo EE difere da pedida")
    sem_classe_dentro = int(((dados == 0) & dentro).sum())
    dados = np.where(dentro, dados, 0).astype("uint8")  # fora do município -> 0 (nodata)

    DIR_RASTER.mkdir(parents=True, exist_ok=True)
    perfil = {"driver": "GTiff", "dtype": "uint8", "count": 1, "width": largura, "height": altura,
              "crs": CRS_PADRAO, "transform": transform, "nodata": 0, "compress": "lzw",
              "tiled": True, "blockxsize": 256, "blockysize": 256}
    tmp = tif.with_suffix(".tmp.tif")
    with rasterio.open(tmp, "w", **perfil) as dst:
        dst.write(dados, 1)
        dst.update_tags(1, colecao=chave, ano=str(ano), banda_origem=banda)
    tmp.replace(tif)

    area_px = RESOLUCAO_M * RESOLUCAO_M / 1e6
    meta = {
        "fonte": cfg["nome"],
        "colecao": chave, "asset_earth_engine": cfg["asset"], "banda": banda, "ano": ano,
        "observacao_colecao": cfg["observacao"],
        "licenca": LICENCA,
        "metodo_acesso": ("Google Earth Engine, ee.Image.getDownloadURL (GEO_TIFF) na grade pedida; "
                          + PROCEDENCIA_PROJETO_EE),
        "codigo_ibge": codigo_ibge,
        "recorte": "malha de setores do IBGE, Censo 2022, dissolvida por CD_MUN; pixel dentro se o centro está no polígono",
        "crs_processado": CRS_PADRAO,
        "resolucao_m": RESOLUCAO_M,
        "reamostragem": "vizinho mais próximo (padrão do EE) de EPSG:4326 (~30 m) para a grade de 30 m em EPSG:31981",
        "grade": {"transform": list(transform)[:6], "largura": largura, "altura": altura},
        "nodata": 0,
        "pixels_dentro_municipio": int(dentro.sum()),
        "area_municipio_km2_pixels": round(int(dentro.sum()) * area_px, 4),
        "sem_classe_dentro_km2": round(sem_classe_dentro * area_px, 4),
        "bytes_recebidos": len(r.content),
        "sha256": sha256(tif),
        "data_acesso": datetime.now(timezone.utc).isoformat(),
        "data_processamento": datetime.now(timezone.utc).isoformat(),
        "transformacao_aplicada": "reprojeção e grade pelo EE; máscara do município aplicada localmente; GeoTIFF LZW",
        "script": "scripts/download/uso-solo_mapbiomas_ee_anual.py",
    }
    tif.with_suffix(".json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info("%s gravado (%.1f MB recebidos, %.2f km² sem classe dentro do município)",
                tif.name, len(r.content) / 1e6, meta["sem_classe_dentro_km2"])
    return True


def parse_anos(valor: str) -> list[int]:
    return sorted({int(v) for v in valor.split(",") if v.strip()})


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--codigo-ibge", required=True, help="código IBGE do município (ex.: 4322400)")
    ap.add_argument("--colecoes", default=",".join(COLECOES), help="lista separada por vírgula: c10-v2,c11-v3")
    ap.add_argument("--anos", type=parse_anos, default=None, help="anos (padrão: série completa de cada coleção)")
    args = ap.parse_args()

    chaves = [c.strip() for c in args.colecoes.split(",") if c.strip()]
    desconhecidas = set(chaves) - set(COLECOES)
    if desconhecidas:
        raise SystemExit(f"coleção desconhecida: {sorted(desconhecidas)}")

    ee = inicializar_ee()
    sessao = requests.Session()
    sessao.headers["User-Agent"] = USER_AGENT

    municipio = carregar_municipio_censo2022(args.codigo_ibge)
    transform, largura, altura = grade_municipio(municipio)
    dentro = geometry_mask(municipio.geometry, out_shape=(altura, largura), transform=transform, invert=True)
    logger.info("Grade %dx%d a 30 m; %d pixels dentro do município (%.2f km²); polígono %.2f km²",
                largura, altura, dentro.sum(), dentro.sum() * 9e-4, municipio.area.sum() / 1e6)

    novos = 0
    for chave in chaves:
        baixar_legenda(chave, sessao)
        a0, a1 = COLECOES[chave]["anos"]
        anos = [a for a in (args.anos or range(a0, a1 + 1)) if a0 <= a <= a1]
        for ano in anos:
            novos += baixar_ano(ee, chave, ano, transform, largura, altura, dentro, args.codigo_ibge, sessao)
    logger.info("Concluído: %d arquivos novos", novos)


if __name__ == "__main__":
    main()
