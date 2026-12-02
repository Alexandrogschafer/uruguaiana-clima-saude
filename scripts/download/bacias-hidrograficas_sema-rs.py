"""
Bacias hidrográficas do RS (unidades de planejamento G/L/U, 25 bacias) da SEMA-RS, pela IEDE-RS. Lote 153.

Três camadas do Departamento de Recursos Hídricos (DRH/DIPLA) da SEMA, servidas pelo ArcGIS da IEDE-RS:

1. DRH/Bacias_Hidrograficas — as 25 bacias (código G010…U110, nome, região), camada inteira;
       data/raw/vetor/bacias-hidrograficas_sema-rs_atual_vetorial.gpkg
2. DRH/Limites_bacias_hidrograficas — a mesma divisão, em outro serviço (pedida para conferir se é a mesma geometria);
       data/raw/vetor/limites-bacias-hidrograficas_sema-rs_atual_vetorial.gpkg
3. DRH/Municipio_por_bacia_hidrografica — o cruzamento que a própria SEMA fez entre limite municipal e bacias,
   só as feições do município pedido (filtro cd_mun);
       data/raw/vetor/municipio-por-bacia_sema-rs_atual_{codigo}_vetorial.gpkg

Geometria pedida em EPSG:4674 (outSR), como as bacias estão na fonte; a camada 3 está em ESRI:102015 na fonte e é
reprojetada pelo servidor. Data da camada: a IEDE não publica data de edição nos serviços; o .json registra o
"created"/"modified" do item do portal quando ele é público (o item da camada 1 responde 403 e fica registrado
assim). robots.txt de iede.rs.gov.br: 404 em 2026-12-02, sem restrição (RFC 9309).

Idempotente: arquivo existente com sha256 igual ao do .json não é pedido de novo (--forcar pede).

Uso:
    python scripts/download/bacias-hidrograficas_sema-rs.py --codigo-ibge 4322400
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import requests

RAIZ = Path(__file__).resolve().parents[2]
PASTA = RAIZ / "data" / "raw" / "vetor"
UA = "uruguaiana-clima-saude/1.0 (pesquisa academica; coleta de dados abertos)"
BASE = "https://iede.rs.gov.br/server/rest/services/DRH"
PORTAL = "https://iede.rs.gov.br/portal/sharing/rest/content/items"
ROBOTS = "https://iede.rs.gov.br/robots.txt"
CAMADAS = {
    "bacias": ("Bacias_Hidrograficas", "bacias-hidrograficas_sema-rs_atual_vetorial.gpkg", 25),
    "limites": ("Limites_bacias_hidrograficas", "limites-bacias-hidrograficas_sema-rs_atual_vetorial.gpkg", 25),
    "municipio": ("Municipio_por_bacia_hidrografica", "municipio-por-bacia_sema-rs_atual_{codigo}_vetorial.gpkg", None),
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def get_json(url: str, params: dict | None = None) -> dict:
    """GET com 3 tentativas; o ArcGIS devolve erro como JSON com status 200, então ele é conferido aqui."""
    ultimo = None
    for tentativa in range(3):
        try:
            r = requests.get(url, params=params, headers={"User-Agent": UA}, timeout=180)
            r.raise_for_status()
            d = r.json()
            if isinstance(d, dict) and "error" in d and "features" not in d:
                return {"_erro": d["error"]}
            return d
        except (requests.RequestException, ValueError) as e:
            ultimo = e
            time.sleep(3 * (tentativa + 1))
    raise RuntimeError(f"falha em {url}: {ultimo}")


def conferir_robots() -> str:
    r = requests.get(ROBOTS, headers={"User-Agent": UA}, timeout=60)
    if r.status_code == 200 and "disallow" in r.text.lower():
        # há regra: só seguimos se nenhuma alcançar /server/ (conferência simples, conservadora)
        for linha in r.text.splitlines():
            ln = linha.strip().lower()
            if ln.startswith("disallow:") and ln.split(":", 1)[1].strip() in ("/", "/server", "/server/"):
                raise RuntimeError(f"robots.txt de iede.rs.gov.br proíbe {ln}; parar e registrar")
    return f"{r.status_code} em {datetime.now(timezone.utc).date().isoformat()}"


def item_portal(servico: str) -> dict:
    """created/modified/licença do item do portal; sem nome de pessoa (o campo owner não é guardado)."""
    info = get_json(f"{BASE}/{servico}/FeatureServer", {"f": "json"})
    sid = info.get("serviceItemId")
    out = {"copyright_do_servico": info.get("copyrightText"), "descricao_do_servico": info.get("serviceDescription")}
    if not sid:
        return out | {"item_portal": "sem serviceItemId"}
    it = get_json(f"{PORTAL}/{sid}", {"f": "json"})
    if "_erro" in it:
        return out | {"item_portal": sid, "item_portal_acesso": f"recusado ({it['_erro'].get('code')}): item não público"}

    def data(ms):
        return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="seconds") if ms else None
    return out | {"item_portal": sid, "item_titulo": it.get("title"), "item_criado_em": data(it.get("created")),
                  "item_modificado_em": data(it.get("modified")), "item_licenca": it.get("licenseInfo"),
                  "item_credito": it.get("accessInformation")}


def baixar(chave: str, codigo: str, forcar: bool) -> Path:
    servico, nome, esperado = CAMADAS[chave]
    destino = PASTA / nome.format(codigo=codigo)
    j = destino.with_suffix(".json")
    if not forcar and destino.exists() and j.exists() and json.loads(j.read_text(encoding="utf-8")).get("sha256") == sha256(destino):
        log.info("%s já em disco e confere", destino.name)
        return destino
    url = f"{BASE}/{servico}/FeatureServer/0/query"
    where = f"cd_mun={int(codigo)}" if chave == "municipio" else "1=1"
    feats, offset = [], 0
    while True:  # paginação (maxRecordCount 3000; aqui basta uma página, mas não se supõe)
        params = {"where": where, "outFields": "*", "returnGeometry": "true", "outSR": "4674", "orderByFields": "objectid",
                  "resultOffset": offset, "resultRecordCount": 1000, "f": "geojson"}
        d = get_json(url, params)
        if "_erro" in d:
            raise RuntimeError(f"{servico}: {d['_erro']}")
        feats += d["features"]
        if not d.get("exceededTransferLimit") and not d.get("properties", {}).get("exceededTransferLimit"):
            break
        offset += len(d["features"])
        time.sleep(2)
    gdf = gpd.GeoDataFrame.from_features(feats, crs="EPSG:4674")
    if esperado is not None and len(gdf) != esperado:
        raise RuntimeError(f"{servico}: esperava {esperado} feições, vieram {len(gdf)}")
    if gdf.empty:
        raise RuntimeError(f"{servico}: nenhuma feição para {where}")
    invalidas = int((~gdf.geometry.is_valid).sum())
    if destino.exists():
        destino.unlink()
    gdf.to_file(destino, driver="GPKG")
    meta = {"fonte": f"SEMA-RS (DRH/DIPLA), serviço {servico} da IEDE-RS", "url": url,
            "parametros": {k: v for k, v in params.items() if k not in ("resultOffset", "resultRecordCount")},
            "crs": "EPSG:4674 (pedido com outSR=4674)", "n_feicoes": len(gdf), "geometrias_invalidas_na_fonte": invalidas,
            "robots_txt": ROBOTS_STATUS, "data_acesso": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "versao_declarada": "a fonte não declara versão nem data de edição no serviço; ver item_criado_em/item_modificado_em",
            **item_portal(servico),
            "transformacao": "nenhuma (gravado como servido, em GeoPackage)",
            "tamanho_bytes": destino.stat().st_size, "sha256": sha256(destino),
            "script": "scripts/download/bacias-hidrograficas_sema-rs.py"}
    j.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    log.info("%s: %d feições, %d bytes", destino.name, len(gdf), meta["tamanho_bytes"])
    return destino


ROBOTS_STATUS = ""


def main(argv=None) -> int:
    global ROBOTS_STATUS
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--codigo-ibge", required=True)
    ap.add_argument("--forcar", action="store_true")
    a = ap.parse_args(argv)
    try:
        ROBOTS_STATUS = conferir_robots()
        for chave in CAMADAS:
            baixar(chave, a.codigo_ibge, a.forcar)
            time.sleep(2)
    except (requests.RequestException, RuntimeError, OSError) as erro:
        raise SystemExit(f"ERRO: {erro}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
