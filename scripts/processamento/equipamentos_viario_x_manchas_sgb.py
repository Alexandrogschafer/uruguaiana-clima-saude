"""
Escolas, rodovias federais (DNIT) e demais equipamentos contra as manchas cumulativas do SGB (lote 83).

Três cruzamentos, só contagem e extensão agregadas (nenhuma linha por endereço ou por escola):
  1.1 escolas do INEP com coordenada × mancha cumulativa por cota;
  1.2 linhas do DNIT (SNV 202607A) × mancha cumulativa: km dentro por rodovia, superfície e cota;
  1.3 equipamentos de mobilidade do Plano Diretor (Mapa 2, 9 pontos) e equipamentos do OSM (amenity) × mancha.

Mancha cumulativa da cota X = união dos polígonos de todas as cotas <= X (mesma regra de
scripts/processamento/acessibilidade_inundacao.py, rodada 08). Tudo em EPSG:31981. O município vem da
malha de setores do Censo 2022 por código IBGE (scripts/utils/recorte_municipio.py).

Uso:
    python scripts/processamento/equipamentos_viario_x_manchas_sgb.py --codigo-ibge 4322400
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
from recorte_municipio import CRS_PADRAO, carregar_municipio_censo2022  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("equipamentos_x_manchas")

RAW, PROC = RAIZ / "data" / "raw", RAIZ / "data" / "processed"
ARQ_COTAS = RAW / "vetor" / "cotas-inundacao_sgb_atual_vetorial.gpkg"
ARQ_ESCOLAS = RAW / "vetor" / "escolas_inep-catalogo-censo_atual_vetorial.gpkg"
ARQ_DNIT = RAW / "vetor" / "malha-viaria_dnit-snv_202607A_vetorial.gpkg"
ARQ_MOB = PROC / "vetorizado" / "equipamentos-de-mobilidade_plano-diretor-uruguaiana_2013_vetorial_extraido-de-pdf.gpkg"
ARQ_OSM = RAW / "osm_levantamento" / "osm_completo_2026-10-21.gpkg"
ARQ_ESCOLAS_JSON = RAW / "vetor" / "escolas_inep-catalogo-censo_atual_vetorial.json"

# amenity do OSM tratados como equipamento público ou de serviço (mesma lista do extrato 80)
AMENITY = {"school": "escola", "kindergarten": "creche", "university": "universidade ou faculdade",
           "college": "universidade ou faculdade", "hospital": "hospital", "clinic": "clínica",
           "police": "polícia", "fire_station": "bombeiros", "townhall": "prefeitura", "courthouse": "fórum",
           "post_office": "correio", "prison": "prisão", "shelter": "abrigo"}

SAIDAS = {
    "escolas": PROC / "escolas-x-manchas_inep-sgb_atual_cota.csv",
    "dnit": PROC / "malha-dnit-x-manchas_dnit-sgb_202607A_cota.csv",
    "equip": PROC / "equipamentos-x-manchas_plano-diretor-osm-sgb_atual_cota.csv",
}


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def manchas_cumulativas() -> dict[int, object]:
    g = gpd.read_file(ARQ_COTAS).to_crs(CRS_PADRAO)
    g["geometry"] = g.geometry.buffer(0)  # polígonos do SGB têm autointerseção; mesma correção da rodada 08
    d = g.dissolve(by="cota_cm").sort_index()
    cotas = list(d.index.astype(int))
    return {k: d.loc[cotas[: i + 1], "geometry"].union_all() for i, k in enumerate(cotas)}


def escolas_contagem() -> dict:
    """Totais do catálogo registrados no .json da coleta (rodada de 2026-08-11)."""
    j = json.loads(ARQ_ESCOLAS_JSON.read_text(encoding="utf-8"))
    return {k: j[k] for k in ("n_escolas_catalogo", "n_escolas_sem_coordenada", "n_escolas_na_camada_espacial")}


def cruzar_escolas(mun, M) -> pd.DataFrame:
    e = gpd.read_file(ARQ_ESCOLAS, columns=["TP_DEPENDENCIA", "TP_LOCALIZACAO"]).to_crs(CRS_PADRAO)
    e = e[e.within(mun)]
    # TP_DEPENDENCIA vem como texto no gpkg ("1".."4"): converte antes de mapear
    cod = pd.to_numeric(e["TP_DEPENDENCIA"], errors="coerce")
    dep = cod.map({1: "federal", 2: "estadual", 3: "municipal", 4: "privada"}).fillna("sem informação")
    if (dep == "sem informação").any():
        raise ValueError("escola sem dependência administrativa reconhecida")
    linhas = []
    for k, m in M.items():
        dentro = e.within(m)
        for d in ["municipal", "estadual", "privada", "federal"]:
            s = dep == d
            linhas.append({"nivel": "unidade", "cota_cm": k, "grupo": f"dependência {d}", "escolas_com_coordenada": int(s.sum()),
                           "escolas_dentro_da_mancha": int((dentro & s).sum())})
        linhas.append({"nivel": "agregado", "cota_cm": k, "grupo": "total com coordenada", "escolas_com_coordenada": len(e),
                       "escolas_dentro_da_mancha": int(dentro.sum())})
    return pd.DataFrame(linhas)


def cruzar_dnit(mun, M) -> pd.DataFrame:
    d = gpd.read_file(ARQ_DNIT).to_crs(CRS_PADRAO)
    d = gpd.clip(d, mun)
    d["rodovia"] = "BR-" + d["vl_br"].astype(float).astype(int).astype(str).str.zfill(3)
    d["superficie"] = d["ds_superfi"].astype(str).str.upper().map({"PAV": "pavimentada", "PLA": "planejada"}).fillna("outra")
    linhas = []
    uniao = d.geometry.union_all()
    for k, m in M.items():
        for (br, sup), g in d.groupby(["rodovia", "superficie"]):
            geo = g.geometry.union_all()
            linhas.append({"nivel": "unidade", "cota_cm": k, "rodovia": br, "superficie": sup,
                           "km_no_municipio": round(geo.length / 1000, 2),
                           "km_dentro_da_mancha": round(geo.intersection(m).length / 1000, 3)})
        linhas.append({"nivel": "agregado", "cota_cm": k, "rodovia": "traçado único (união)", "superficie": "todas",
                       "km_no_municipio": round(uniao.length / 1000, 2),
                       "km_dentro_da_mancha": round(uniao.intersection(m).length / 1000, 3)})
    return pd.DataFrame(linhas)


def cruzar_equipamentos(mun, M) -> pd.DataFrame:
    mob = gpd.read_file(ARQ_MOB).to_crs(CRS_PADRAO)
    mob = mob[mob.within(mun)]
    pts = gpd.read_file(ARQ_OSM, layer="pontos", columns=["amenity"]).to_crs(CRS_PADRAO)
    pol = gpd.read_file(ARQ_OSM, layer="poligonos", columns=["amenity"]).to_crs(CRS_PADRAO)
    pol["geometry"] = pol.geometry.representative_point()  # polígono vira um ponto interno
    pts["forma"], pol["forma"] = "ponto", "polígono"
    osm = pd.concat([pts, pol], ignore_index=True)
    osm = osm[osm["amenity"].isin(AMENITY)]
    osm = gpd.GeoDataFrame(osm, crs=CRS_PADRAO)
    osm = osm[osm.within(mun)]
    osm["tipo"] = osm["amenity"].map(AMENITY)
    linhas = []
    for k, m in M.items():
        dm = mob.within(m)
        linhas.append({"nivel": "agregado", "cota_cm": k, "base": "Plano Diretor, Mapa 2 (não oficial)", "tipo": "equipamentos de mobilidade",
                       "forma": "ponto", "n": len(mob), "dentro_da_mancha": int(dm.sum()),
                       "nomes_dentro": "; ".join(mob.loc[dm, "nome"].astype(str))})
        do = osm.within(m)
        for (t, f), g in osm.groupby(["tipo", "forma"]):
            linhas.append({"nivel": "unidade", "cota_cm": k, "base": "OpenStreetMap (não oficial)", "tipo": t, "forma": f,
                           "n": len(g), "dentro_da_mancha": int(do.loc[g.index].sum()), "nomes_dentro": ""})
    return pd.DataFrame(linhas)


def gravar(df: pd.DataFrame, chave: str, meta: dict, entradas: list[Path]) -> None:
    arq = SAIDAS[chave]
    df.to_csv(arq, index=False, encoding="utf-8")
    meta = {**meta, "entradas": [{"arquivo": str(p.relative_to(RAIZ)), "sha256": sha256(p)} for p in entradas],
            "crs": CRS_PADRAO, "mancha": "cumulativa: união das cotas <= X (cotas 833, 952, 1205, 1252 cm do SGB)",
            "script": "scripts/processamento/equipamentos_viario_x_manchas_sgb.py",
            "data_processamento_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "linhas": len(df), "sha256": sha256(arq)}
    arq.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("gravado %s (%d linhas)", arq.relative_to(RAIZ), len(df))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo-ibge", required=True)
    a = ap.parse_args()
    mun = carregar_municipio_censo2022(a.codigo_ibge).to_crs(CRS_PADRAO).geometry.union_all()
    M = manchas_cumulativas()
    log.info("cotas: %s", list(M))

    e = cruzar_escolas(mun, M)
    tot = escolas_contagem()
    gravar(e, "escolas", {
        "fonte": "INEP, Catálogo de Escolas (localização) + Censo Escolar 2024; SGB, manchas de inundação por cota",
        "codigo_ibge": a.codigo_ibge,
        "transformacao": "contagem de escolas com coordenada dentro da mancha cumulativa de cada cota, por dependência; ponto dentro do polígono",
        "fora_do_cruzamento": (f"{tot['n_escolas_sem_coordenada']} das {tot['n_escolas_catalogo']} escolas do catálogo não têm "
                               "coordenada na fonte e ficam fora; o resultado vale só para as "
                               f"{tot['n_escolas_na_camada_espacial']} com coordenada"),
        "privacidade": "só contagens; nenhum nome, código ou endereço de escola no produto",
    }, [ARQ_COTAS, ARQ_ESCOLAS, ARQ_ESCOLAS_JSON])

    d = cruzar_dnit(mun, M)
    gravar(d, "dnit", {
        "fonte": "DNIT, Sistema Nacional de Viação (SNV 202607A); SGB, manchas de inundação por cota",
        "codigo_ibge": a.codigo_ibge,
        "transformacao": "linhas do DNIT recortadas pelo município; km dentro da mancha cumulativa por rodovia e superfície; trecho coincidente entra em cada BR (a soma por BR passa da união)",
        "ressalva": "a mancha diz onde alaga, não a profundidade; km dentro da mancha não afirma que o trecho fica intransitável",
    }, [ARQ_COTAS, ARQ_DNIT])

    q = cruzar_equipamentos(mun, M)
    gravar(q, "equip", {
        "fonte": "Plano Diretor de Uruguaiana (LC 3/2014), Mapa 2, pontos extraídos do PDF (não oficiais); © colaboradores do OpenStreetMap (ODbL), extrato Geofabrik de 2026-10-21; SGB, manchas por cota",
        "codigo_ibge": a.codigo_ibge,
        "transformacao": "pontos dentro do município × mancha cumulativa; polígonos do OSM entram pelo ponto interno (representative_point); ponto e polígono podem ser o mesmo equipamento (não somar)",
        "ressalva": "nenhuma das duas bases é cadastro oficial: o Mapa 2 é extração de PDF, o OSM é colaborativo e incompleto",
        "amenity": AMENITY,
    }, [ARQ_COTAS, ARQ_MOB, ARQ_OSM])


if __name__ == "__main__":
    try:
        main()
    except Exception as err:
        log.exception("%s", err)
        sys.exit(1)
