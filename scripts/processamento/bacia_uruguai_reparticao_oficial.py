"""
Repartição da bacia do rio Uruguai por país com limites nacionais OFICIAIS (lote 142).

O lote 139 repartiu a bacia (HydroBASINS v1c) pelos polígonos do Natural Earth
1:10 milhões. Aqui a mesma bacia (camada "bacia" de data/processed/
bacia_uruguai_tres_paises.gpkg, sem alteração) é cruzada com os limites de cada órgão
nacional, baixados por scripts/download/limites-nacionais_oficiais.py:

  - Brasil: IBGE, união das UF. Três versões, porque diferem em generalização:
      * malha_municipal_2025  — Malha Municipal digital 2025, BR_UF_2025 (1:250.000);
      * api_intermediaria     — API de Malhas, qualidade "intermediaria" (a camada do
                                repositório, usada na conferência do lote 139: 174.149 km²);
      * api_maxima            — API de Malhas, qualidade "maxima".
  - Argentina: IGN, capa "País" (WFS ign:pais).
  - Uruguai: IGM, LimitesDepartamentalesA (união dos 19 departamentos; inclui as duas
    áreas que o IGM marca como "Contestado": Rincón de Artigas e Ilha Brasileira).

Medidas (todas em ESRI:102033, South America Albers Equal Area Conic):
  - área da bacia dentro de cada país;
  - FENDA: parte da bacia fora de todos os polígonos oficiais;
  - SOBREPOSIÇÃO: parte da bacia em mais de um polígono oficial, por par de países.
Fendas e sobreposições são o desencontro entre levantamentos nacionais diferentes
(cada órgão traça a fronteira à sua maneira e com sua escala), e as reivindicações
em litígio aparecem como sobreposição. Nada é corrigido nem repartido: só medido.

Não escolhe qual conjunto o livro adota (decisão do responsável). O produto é rascunho.

Saídas (data/processed/, fora do git; .json irmão por scripts/utils/conferencia.py):
  - bacia_uruguai_reparticao_oficial.gpkg  (camadas: por_pais, fendas, sobreposicoes; EPSG:4326)
  - bacia_uruguai_reparticao_oficial_medicoes.json

Uso:
  python scripts/processamento/bacia_uruguai_reparticao_oficial.py [--brasil malha_municipal_2025]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

import geopandas as gpd
import shapely
from shapely.geometry import box

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "utils"))
import conferencia  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2]
V = RAIZ / "data" / "raw" / "vetor"
P = RAIZ / "data" / "processed"
CRS_AREA = "ESRI:102033"
BACIA = P / "bacia_uruguai_tres_paises.gpkg"
MEDICOES_139 = P / "bacia_uruguai_tres_paises_medicoes.json"
ENTRADAS = {
    "ARG": V / "limite-nacional-argentina_ign_2019_vetorial.gpkg",
    "URY": V / "limites-departamentais-uruguai_igm_atual_vetorial.gpkg",
    "BRA:malha_municipal_2025": V / "limites-uf_ibge-malha-municipal_2025_vetorial.zip",
    "BRA:api_intermediaria": V / "limites-uf_ibge-malhas_atual_vetorial.gpkg",
    "BRA:api_maxima": V / "limites-uf_ibge-malhas-maxima_atual_vetorial.gpkg",
}
NOMES = {"BRA": "Brasil", "ARG": "Argentina", "URY": "Uruguai"}
FONTE_TXT = {
    "ARG": "IGN (Argentina), capa País, WFS ign:pais (metadado: criação 2019-04-16)",
    "URY": "IGM (Uruguai), LimitesDepartamentalesA, união dos departamentos",
    "BRA:malha_municipal_2025": "IBGE, Malha Municipal digital 2025, BR_UF_2025 (1:250.000), união das UF",
    "BRA:api_intermediaria": "IBGE, API de Malhas, qualidade intermediária, união das UF",
    "BRA:api_maxima": "IBGE, API de Malhas, qualidade máxima, união das UF",
}
PECAS_MIN_KM2 = 1.0  # peças de fenda/sobreposição listadas no .json a partir deste tamanho

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def km2(g) -> float:
    return float(shapely.area(g) / 1e6)


def ler_pais(chave: str, quadro: tuple) -> shapely.Geometry:
    """Polígono único do país, recortado ao quadro da bacia (lon/lat) e levado a ESRI:102033."""
    p = ENTRADAS[chave]
    alvo = f"zip://{p}" if p.suffix == ".zip" else p
    g = gpd.read_file(alvo, bbox=quadro)
    if g.empty:
        raise SystemExit(f"{chave}: nenhuma feição no quadro da bacia")
    g = g.to_crs("EPSG:4326")
    g["geometry"] = shapely.make_valid(g.geometry.values)
    # recorte ao quadro em graus só para aliviar o polígono do IGN (Antártida, ilhas); o quadro
    # tem folga de 1° em volta da bacia, então não corta nada que a interseção usaria
    geo = shapely.clip_by_rect(shapely.union_all(g.geometry.values), *quadro)
    return gpd.GeoSeries([geo], crs="EPSG:4326").to_crs(CRS_AREA).iloc[0]


def pecas(geo, rotulo: str, extra: dict | None = None) -> list[dict]:
    """Peças (partes conexas) de uma geometria, com área e ponto representativo em lon/lat."""
    out = []
    if geo.is_empty:
        return out
    partes = [g for g in shapely.get_parts(geo) if g.geom_type in ("Polygon", "MultiPolygon")]
    if not partes:
        return out
    rep = gpd.GeoSeries([shapely.point_on_surface(g) for g in partes], crs=CRS_AREA).to_crs("EPSG:4326")
    for g, pt in zip(partes, rep):
        out.append({"tipo": rotulo, **(extra or {}), "area_km2": km2(g),
                    "lon": round(pt.x, 4), "lat": round(pt.y, 4), "geometry": g})
    return out


def medir(bacia, paises: dict) -> tuple[dict, list[dict], list[dict], dict]:
    total = km2(bacia)
    por = {}
    dentro = {}
    for k, g in paises.items():
        dentro[k] = shapely.intersection(bacia, g)
        a = km2(dentro[k])
        por[k] = {"pais": NOMES[k], "area_km2": round(a, 1), "pct_da_bacia": round(100 * a / total, 2)}
    uniao = shapely.union_all(list(dentro.values()))
    fenda = shapely.difference(bacia, uniao)
    sob_pares = {}
    pecas_sob = []
    for a, b in combinations(sorted(paises), 2):
        s = shapely.intersection(dentro[a], dentro[b])
        s = shapely.union_all([p for p in shapely.get_parts(s) if p.geom_type in ("Polygon", "MultiPolygon")]) \
            if not s.is_empty else s
        sob_pares[f"{a}-{b}"] = round(km2(s), 2)
        pecas_sob += pecas(s, "sobreposicao", {"paises": f"{a}-{b}"})
    soma = sum(km2(g) for g in dentro.values())
    coberta = km2(uniao)
    resumo = {
        "area_bacia_km2": round(total, 1),
        "fenda_fora_de_todos_km2": round(km2(fenda), 2),
        "fenda_pct_da_bacia": round(100 * km2(fenda) / total, 3),
        "sobreposicao_total_km2": round(soma - coberta, 2),
        "sobreposicao_pct_da_bacia": round(100 * (soma - coberta) / total, 3),
        "sobreposicao_por_par_km2": sob_pares,
        "soma_dos_paises_km2": round(soma, 1),
        "conferencia_soma_menos_sobreposicao_mais_fenda_km2": round(soma - (soma - coberta) + km2(fenda), 1),
    }
    return por, pecas(fenda, "fenda"), pecas_sob, resumo


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--brasil", default="malha_municipal_2025",
                    choices=["malha_municipal_2025", "api_intermediaria", "api_maxima"],
                    help="versão do IBGE que entra no conjunto principal (as outras saem como sensibilidade)")
    a = ap.parse_args(argv)
    for k, p in {**ENTRADAS, "bacia": BACIA, "medicoes_139": MEDICOES_139}.items():
        if not p.exists():
            raise SystemExit(f"entrada ausente ({k}): {p} — rode scripts/download/limites-nacionais_oficiais.py")

    bacia_gdf = gpd.read_file(BACIA, layer="bacia")
    x0, y0, x1, y1 = bacia_gdf.to_crs("EPSG:4326").total_bounds
    quadro = (x0 - 1, y0 - 1, x1 + 1, y1 + 1)
    bacia = shapely.make_valid(bacia_gdf.to_crs(CRS_AREA).geometry.union_all())

    arg = ler_pais("ARG", quadro)
    ury = ler_pais("URY", quadro)
    versoes_br = {v: ler_pais(f"BRA:{v}", quadro) for v in ("malha_municipal_2025", "api_intermediaria", "api_maxima")}

    resultados = {}
    for v, bra in versoes_br.items():
        por, pf, ps, res = medir(bacia, {"BRA": bra, "ARG": arg, "URY": ury})
        resultados[v] = {"por_pais": por, "resumo": res, "pf": pf, "ps": ps}
        log.info("%s: BRA %.1f ARG %.1f URY %.1f fenda %.1f sobreposição %.1f", v, por["BRA"]["area_km2"],
                 por["ARG"]["area_km2"], por["URY"]["area_km2"], res["fenda_fora_de_todos_km2"],
                 res["sobreposicao_total_km2"])

    principal = resultados[a.brasil]
    ne = json.loads(MEDICOES_139.read_text(encoding="utf-8"))["passo1_por_pais"]
    total = principal["resumo"]["area_bacia_km2"]
    comparacao = {}
    for k in ("BRA", "ARG", "URY"):
        of = principal["por_pais"][k]["area_km2"]
        n = ne[k]["area_km2"]
        comparacao[k] = {"pais": NOMES[k], "natural_earth_km2": n, "natural_earth_pct": ne[k]["pct"],
                         "oficial_km2": of, "oficial_pct": principal["por_pais"][k]["pct_da_bacia"],
                         "diferenca_km2": round(of - n, 1),
                         "diferenca_pontos_percentuais": round(principal["por_pais"][k]["pct_da_bacia"] - ne[k]["pct"], 2),
                         "diferenca_relativa_pct": round(100 * (of - n) / n, 2)}

    def para_gdf(lista):
        if not lista:
            return gpd.GeoDataFrame({"tipo": [], "area_km2": []}, geometry=[], crs=CRS_AREA).to_crs("EPSG:4326")
        return gpd.GeoDataFrame(lista, crs=CRS_AREA).to_crs("EPSG:4326")

    pp = gpd.GeoDataFrame(
        [{"pais_cod": k, "pais": NOMES[k], "fonte_limite": FONTE_TXT[k if k != "BRA" else f"BRA:{a.brasil}"],
          "area_km2": principal["por_pais"][k]["area_km2"], "pct_da_bacia": principal["por_pais"][k]["pct_da_bacia"],
          "geometry": shapely.intersection(bacia, g)}
         for k, g in {"BRA": versoes_br[a.brasil], "ARG": arg, "URY": ury}.items()], crs=CRS_AREA).to_crs("EPSG:4326")
    fendas = para_gdf(principal["pf"])
    sobre = para_gdf(principal["ps"])

    entradas = {str(p.relative_to(RAIZ)): sha256(p) for p in [BACIA, MEDICOES_139, *ENTRADAS.values()]}
    base = {"script": "scripts/processamento/bacia_uruguai_reparticao_oficial.py", "lote": "142",
            "status": "rascunho; aguarda decisão do responsável sobre qual conjunto o livro adota; não congelar",
            "projecao_area": f"{CRS_AREA} (South America Albers Equal Area Conic, equivalente de área)",
            "entradas_sha256": entradas}

    def escrever(p: Path) -> None:
        pp.to_file(p, layer="por_pais", driver="GPKG")
        fendas.to_file(p, layer="fendas", driver="GPKG")
        sobre.to_file(p, layer="sobreposicoes", driver="GPKG")

    s1 = P / "bacia_uruguai_reparticao_oficial.gpkg"
    r = conferencia.gravar_produto(s1, escrever, {
        **base, "descricao": "bacia do rio Uruguai (HydroBASINS v1c, lote 139) por país com limites oficiais, "
                             "fendas (fora de todos) e sobreposições (em mais de um); EPSG:4326 para gravação, "
                             f"áreas em {CRS_AREA}",
        "fonte": "; ".join(FONTE_TXT[k] for k in ("ARG", "URY", f"BRA:{a.brasil}")),
        "camadas": ["por_pais", "fendas", "sobreposicoes"]})
    log.info("gpkg: %s (%s)", s1.name, r)

    def limpar(lista):
        return sorted([{k: (round(v, 2) if isinstance(v, float) else v) for k, v in d.items() if k != "geometry"}
                       for d in lista if d["area_km2"] >= PECAS_MIN_KM2], key=lambda d: -d["area_km2"])

    med = {**base,
           "descricao": "repartição da bacia do Uruguai por país: Natural Earth 1:10 milhões (lote 139) x limites "
                        "oficiais (IBGE, IGN, IGM), com fendas e sobreposições",
           "fontes_limites": FONTE_TXT,
           "brasil_no_conjunto_principal": a.brasil,
           "comparacao_natural_earth_x_oficial": comparacao,
           "natural_earth_lote139_fora_dos_paises_km2": ne.get("---", {}).get("area_km2"),
           "natural_earth_lote139_ilha_brasileira_km2": ne.get("BRI", {}).get("area_km2"),
           "oficial_resumo": principal["resumo"],
           "oficial_fendas_pecas_maiores": limpar(principal["pf"]),
           "oficial_sobreposicoes_pecas_maiores": limpar(principal["ps"]),
           "sensibilidade_versao_ibge": {v: {"por_pais": r_["por_pais"], "resumo": r_["resumo"]}
                                         for v, r_ in resultados.items()},
           "pecas_listadas_a_partir_de_km2": PECAS_MIN_KM2,
           "data_processamento": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    s2 = P / "bacia_uruguai_reparticao_oficial_medicoes.json"
    r = conferencia.gravar_json_produto(s2, json.loads(json.dumps(med, default=float)))
    log.info("medições: %s (%s)", s2.name, r)
    print(json.dumps({k: med[k] for k in ("comparacao_natural_earth_x_oficial", "oficial_resumo",
                                          "oficial_fendas_pecas_maiores", "oficial_sobreposicoes_pecas_maiores",
                                          "sensibilidade_versao_ibge")}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
