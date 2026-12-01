"""
Limites nacionais oficiais dos três países da bacia do rio Uruguai (lote 142), para
medir de novo a repartição da bacia por país, que no lote 139 saiu do Natural Earth
1:10 milhões.

- Argentina: Instituto Geográfico Nacional (IGN), entidade "País" do WFS institucional
  (wms.ign.gob.ar/geoserver, camada ign:pais). Metadado oficial da capa: criação
  16-04-2019, atualização mensal, "Libre uso de la información, cumpliendo con la cita
  adecuada del IGN". Escala não declarada no metadado.
- Uruguai: Instituto Geográfico Militar (IGM), serviço ArcGIS Limites/LimitesDepartamentalesA
  (polígonos dos departamentos, "mantenidos y actualizados por la división Geodesia y
  Topografía en conformidad con las leyes vigentes"). A IDE Uruguay não publica limite
  nacional próprio: o guia da IDE aponta o IGM como referência de limites nacionais e
  departamentais. O país = união dos departamentos. O serviço não declara licença, escala
  nem data; a camada inclui o Rincón de Artigas e a Ilha Brasileira como "Contestado".
- Brasil, conferência de resolução: (a) IBGE, Malha Municipal digital 2025, BR_UF_2025
  (shapefile, escala 1:250.000), zip gravado como publicado; (b) IBGE, API de Malhas,
  país por UF em qualidade "maxima". A camada já no repositório (contexto_regional.py)
  é a "intermediaria" da API.

Idempotente: não baixa de novo o que já existe (use --forcar). Grava em data/raw/vetor/
como baixado (sem recorte), no CRS original (EPSG:4326 nos dois vizinhos, EPSG:4674 no
IBGE), com .json irmão. A reprojeção para ESRI:102033 acontece em quem mede.

robots.txt: wms.ign.gob.ar e srvgis.igm.gub.uy não têm robots.txt (404); o IBGE
servicodados é API pública. Uma requisição por camada.

Uso:
    python scripts/download/limites-nacionais_oficiais.py [--forcar]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("limites_nacionais_oficiais")

RAIZ = Path(__file__).resolve().parents[2]
SAIDA = RAIZ / "data" / "raw" / "vetor"
UA = {"User-Agent": "climapampa-pesquisa/1.0"}

FONTES = {
    "ARG": {
        "arquivo": "limite-nacional-argentina_ign_2019_vetorial.gpkg",
        "url": "https://wms.ign.gob.ar/geoserver/ows",
        "params": {"service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": "ign:pais",
                   "outputFormat": "application/json", "srsName": "EPSG:4326"},
        "crs": "EPSG:4326",
        "orgao": "Instituto Geográfico Nacional (IGN), República Argentina",
        "produto": "Capa SIG 'País' (Territorio de la República Argentina), WFS ign:pais",
        "escala": "não declarada no metadado da capa",
        "ano": "criação 2019-04-16; atualização mensal (metadado)",
        "licenca": "Libre uso de la información, cumpliendo con la cita adecuada del Instituto Geográfico Nacional "
                   "(metadato de la capa País); WFS: Ley 27.275, art. 2 (reutilización libre)",
        "metadado": "https://www.ign.gob.ar/capas-sig/metadata/pais.pdf",
    },
    "URY": {
        "arquivo": "limites-departamentais-uruguai_igm_atual_vetorial.gpkg",
        "url": "https://srvgis.igm.gub.uy/arcgis/rest/services/Limites/LimitesDepartamentalesA/MapServer/0/query",
        "params": {"where": "1=1", "outFields": "objectid,codigo,depto,descripcio,def,txt,obs,fcode,acc",
                   "outSR": "4326", "f": "geojson"},
        "crs": "EPSG:4326",
        "orgao": "Instituto Geográfico Militar (IGM), República Oriental del Uruguay",
        "produto": "LimitesDepartamentalesA (polígonos dos departamentos; país = união)",
        "escala": "não declarada no serviço (o serviço de linhas irmão chama-se LimiteDepartamental250)",
        "ano": "não declarado no serviço (campos de data vazios); versão vigente no acesso",
        "licenca": "não declarada no serviço; termos da IDE Uruguay: informação de caráter público salvo "
                   "indicação em contrário",
        "metadado": "https://srvgis.igm.gub.uy/arcgis/rest/services/Limites/LimitesDepartamentalesA/MapServer/info/itemInfo?f=json",
    },
    "BRA_MM2025": {
        "arquivo": "limites-uf_ibge-malha-municipal_2025_vetorial.zip",
        "url": "https://geoftp.ibge.gov.br/organizacao_do_territorio/malhas_territoriais/malhas_municipais/"
               "municipio_2025/Brasil/BR_UF_2025.zip",
        "zip": True,
        "orgao": "Instituto Brasileiro de Geografia e Estatística (IBGE)",
        "produto": "Malha Municipal digital 2025, Unidades da Federação (BR_UF_2025, shapefile, SIRGAS 2000)",
        "escala": "1:250.000 (Malha Municipal digital)",
        "ano": "2025",
        "licenca": "dados abertos (IBGE)",
        "metadado": "https://www.ibge.gov.br/geociencias/organizacao-do-territorio/malhas-territoriais/15774-malhas.html",
    },
    "BRA_MAXIMA": {
        "arquivo": "limites-uf_ibge-malhas-maxima_atual_vetorial.gpkg",
        "url": "https://servicodados.ibge.gov.br/api/v3/malhas/paises/BR",
        "params": {"formato": "application/vnd.geo+json", "intrarregiao": "UF", "qualidade": "maxima"},
        "crs": "EPSG:4674",
        "orgao": "Instituto Brasileiro de Geografia e Estatística (IBGE)",
        "produto": "API de Malhas Territoriais v3, país por UF, qualidade máxima",
        "escala": "qualidade 'maxima' da API (malha territorial vigente)",
        "ano": "versão vigente da API no acesso",
        "licenca": "dados abertos (IBGE)",
        "metadado": "https://servicodados.ibge.gov.br/api/docs/malhas",
    },
}


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def baixar(chave: str, forcar: bool) -> None:
    f = FONTES[chave]
    destino = SAIDA / f["arquivo"]
    if destino.exists() and not forcar:
        logger.info("já existe %s (sha256 %s…)", destino.name, sha256(destino)[:12])
        return
    if f.get("zip"):
        baixar_zip(f, destino)
        return
    try:
        # o país do IGN tem ~110 MB em GeoJSON (inclui Antártida e ilhas); prazo longo
        r = requests.get(f["url"], params=f["params"], headers=UA, timeout=1800)
        r.raise_for_status()
        dados = r.json()
    except (requests.RequestException, ValueError) as erro:
        raise RuntimeError(f"{chave}: falha ao baixar {f['url']}: {erro}") from erro
    logger.info("%s: baixado %.1f MB de %s", chave, len(r.content) / 1e6, f["url"])
    g = gpd.GeoDataFrame.from_features(dados["features"], crs=f["crs"])
    if g.empty:
        raise RuntimeError(f"{chave}: resposta sem feições")
    g.to_file(destino, driver="GPKG")
    agora = datetime.now(timezone.utc).isoformat()
    destino.with_suffix(".json").write_text(json.dumps({
        "fonte": f["orgao"], "produto": f["produto"], "url": r.url, "metadado": f["metadado"],
        "escala_ou_resolucao_declarada": f["escala"], "ano": f["ano"], "licenca": f["licenca"],
        "feicoes": len(g), "tamanho_bytes": destino.stat().st_size, "sha256": sha256(destino),
        "data_acesso": agora, "data_processamento": agora,
        "transformacao_aplicada": f"sem transformação (GeoJSON do serviço gravado em GPKG, {f['crs']}); sem recorte",
        "script": "scripts/download/limites-nacionais_oficiais.py", "lote": 142,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("%s: gravado %s (%d feições, %.1f MB)", chave, destino.name, len(g), destino.stat().st_size / 1e6)


def baixar_zip(f: dict, destino: Path) -> None:
    """Zip gravado como publicado (lido depois com geopandas, sem extrair código)."""
    try:
        r = requests.get(f["url"], headers=UA, timeout=600)
        r.raise_for_status()
    except requests.RequestException as erro:
        raise RuntimeError(f"falha ao baixar {f['url']}: {erro}") from erro
    destino.write_bytes(r.content)
    agora = datetime.now(timezone.utc).isoformat()
    destino.with_suffix(".json").write_text(json.dumps({
        "fonte": f["orgao"], "produto": f["produto"], "url": f["url"], "metadado": f["metadado"],
        "escala_ou_resolucao_declarada": f["escala"], "ano": f["ano"], "licenca": f["licenca"],
        "tamanho_bytes": destino.stat().st_size, "sha256": sha256(destino),
        "data_acesso": agora, "transformacao_aplicada": "nenhuma: zip como publicado",
        "script": "scripts/download/limites-nacionais_oficiais.py", "lote": 142,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("gravado %s (%.1f MB)", destino.name, destino.stat().st_size / 1e6)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--forcar", action="store_true")
    ap.add_argument("--so", nargs="*", choices=list(FONTES), default=list(FONTES))
    a = ap.parse_args()
    SAIDA.mkdir(parents=True, exist_ok=True)
    falhas = []
    for k in a.so:  # um país que falha não impede os outros
        try:
            baixar(k, a.forcar)
        except Exception as erro:  # noqa: BLE001
            logger.error("%s", erro)
            falhas.append(k)
    if falhas:
        raise SystemExit(f"falhou: {', '.join(falhas)}")


if __name__ == "__main__":
    main()
