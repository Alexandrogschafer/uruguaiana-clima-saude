"""
Cobertura móvel (ANATEL) × manchas de inundação do SGB × endereços do CNEFE
2022 já usados na contagem de exposição.

Pergunta: dos endereços dentro de cada mancha, quantos estão em setor com
cobertura móvel abaixo de 50%? E que fração da área de cada mancha está
nessa condição?

Entradas (nada é baixado):
  - cobertura: data/raw/cobertura-movel_anatel_2021-2026-06_setor-censitario.csv,
    trimestre mais recente, operadora "Todas", por setor do Censo 2022
    (ano_censo=2022). Métrica principal: cobertura_todas_tecnologias_pct
    (% da população do setor coberta por alguma tecnologia, segundo a
    ANATEL). Sensibilidade: cobertura_4g5g_pct;
  - manchas: data/raw/vetor/cotas-inundacao_sgb_atual_vetorial.gpkg, com
    buffer(0) e dissolvidas por cota, como em exposicao_inundacao_enderecos.py;
    definição CUMULATIVA (mancha da cota X = união das manchas ≤ X), a mesma
    da contagem de exposição;
  - endereços: data/processed/exposicao_inundacao/
    enderecos-exposicao-inundacao_sgb-ibge-cnefe_2022_pontos.gpkg (colunas
    exp_cum_{cota} e setor_2022, já calculadas; nenhum ponto é regravado);
  - setores 2022: data/processed/setores-censitarios_vulnerabilidade_unido.gpkg.
CRS: tudo em EPSG:31981 antes das operações espaciais.

Classes por setor: "abaixo de 50%", "50% ou mais", "sem dado" (setor sem
linha da ANATEL no trimestre). Área de mancha fora de qualquer setor 2022
(leito do rio, outro país) fica como "fora dos setores".

Saídas (só agregados; nenhum ponto e nenhuma figura):
  data/processed/alerta_cobertura-movel-x-inundacao_2026_municipal.csv (+ .json)
  data/processed/alerta_cobertura-movel-x-inundacao_2026_setor.csv (endereços por setor e cota)

Uso:
    python scripts/processamento/alerta_cobertura_movel_inundacao.py
"""

import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.append(str(RAIZ / "scripts" / "utils"))
from recorte_municipio import carregar_area_estudo  # noqa: E402

CRS = "EPSG:31981"
ANATEL = RAIZ / "data" / "raw" / "cobertura-movel_anatel_2021-2026-06_setor-censitario.csv"
COTAS = RAIZ / "data" / "raw" / "vetor" / "cotas-inundacao_sgb_atual_vetorial.gpkg"
PONTOS = RAIZ / "data" / "processed" / "exposicao_inundacao" / "enderecos-exposicao-inundacao_sgb-ibge-cnefe_2022_pontos.gpkg"
SETORES = RAIZ / "data" / "processed" / "setores-censitarios_vulnerabilidade_unido.gpkg"
SAIDA = RAIZ / "data" / "processed" / "alerta_cobertura-movel-x-inundacao_2026_municipal.csv"
LIMIAR = 50.0
METRICAS = {"todas_tecnologias": "cobertura_todas_tecnologias_pct", "4g5g": "cobertura_4g5g_pct"}

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("alerta_cobertura_movel_inundacao")


def classe(v) -> str:
    if pd.isna(v):
        return "sem dado"
    return "abaixo de 50%" if v < LIMIAR else "50% ou mais"


def main() -> None:
    a = pd.read_csv(ANATEL, dtype={"codigo_setor": str})
    a = a[(a["operadora"] == "Todas") & (a["ano_censo"] == 2022)]
    per = pd.to_datetime(a["periodo"], format="%m-%Y")
    trimestre = a.loc[per.idxmax(), "periodo"]
    a = a[a["periodo"] == trimestre].set_index("codigo_setor")

    setores = gpd.read_file(SETORES, columns=["CD_SETOR"]).to_crs(CRS)
    setores["CD_SETOR"] = setores["CD_SETOR"].astype(str)
    muni = carregar_area_estudo().to_crs(CRS).geometry.union_all()

    g = gpd.read_file(COTAS).to_crs(CRS)
    g["geometry"] = g.geometry.buffer(0)  # mesma correção da contagem de exposição
    d = g.dissolve(by="cota_cm").sort_index()
    cotas = list(d.index)
    cumul = {k: d.loc[[c for c in cotas if c <= k]].geometry.union_all() for k in cotas}

    pts = gpd.read_file(PONTOS, ignore_geometry=True,
                        columns=["setor_2022"] + [f"exp_cum_{k}" for k in cotas])
    pts["setor_2022"] = pts["setor_2022"].astype(str)

    linhas, por_setor = [], []
    for nome_m, col in METRICAS.items():
        cls_setor = setores["CD_SETOR"].map(a[col]).map(classe)
        setores[f"classe_{nome_m}"] = cls_setor
        pts_cls = pts["setor_2022"].map(dict(zip(setores["CD_SETOR"], cls_setor))).fillna("sem dado")
        for k in cotas:
            mancha = cumul[k].intersection(muni)
            area_total = mancha.area
            dentro = pts[f"exp_cum_{k}"].astype(bool)
            n_end = int(dentro.sum())
            lin = {"metrica": nome_m, "trimestre_anatel": trimestre, "cota_cm": int(k),
                   "tr_anos": float(d.loc[k, "tr_anos"]), "definicao_mancha": "cumulativa (união das cotas ≤ X)",
                   "enderecos_na_mancha": n_end, "area_mancha_km2": round(area_total / 1e6, 3)}
            for c in ("abaixo de 50%", "50% ou mais", "sem dado"):
                ne = int((dentro & (pts_cls == c)).sum())
                sel = setores[setores[f"classe_{nome_m}"] == c]
                ar = mancha.intersection(sel.geometry.union_all()).area if len(sel) else 0.0
                chave = {"abaixo de 50%": "abaixo50", "50% ou mais": "50mais", "sem dado": "semdado"}[c]
                lin[f"enderecos_{chave}"] = ne
                lin[f"enderecos_{chave}_pct"] = round(100 * ne / n_end, 1) if n_end else None
                lin[f"area_{chave}_km2"] = round(ar / 1e6, 3)
                lin[f"area_{chave}_pct"] = round(100 * ar / area_total, 1) if area_total else None
            fora = mancha.difference(setores.geometry.union_all()).area
            lin["area_fora_dos_setores_km2"] = round(fora / 1e6, 3)
            lin["area_fora_dos_setores_pct"] = round(100 * fora / area_total, 1) if area_total else None
            lin["setores_com_endereco_na_mancha"] = int(pts.loc[dentro, "setor_2022"].nunique())
            linhas.append(lin)
            if nome_m == "todas_tecnologias":
                ps = pts[dentro].groupby("setor_2022").size().rename("enderecos").reset_index()
                ps["cota_cm"] = int(k)
                ps["cobertura_pct"] = ps["setor_2022"].map(a[col])
                ps["classe"] = ps["cobertura_pct"].map(classe)
                por_setor.append(ps)
    tab = pd.DataFrame(linhas)
    tab.to_csv(SAIDA, index=False)
    arq_setor = SAIDA.with_name("alerta_cobertura-movel-x-inundacao_2026_setor.csv")
    pd.concat(por_setor).to_csv(arq_setor, index=False)

    n_setores = setores["classe_todas_tecnologias"].value_counts().to_dict()
    SAIDA.with_suffix(".json").write_text(json.dumps({
        "fontes": {"cobertura": f"ANATEL — cobertura móvel por setor censitário, trimestre {trimestre}, operadora 'Todas'",
                   "manchas": "SGB — manchas de inundação por cota (833, 952, 1205, 1252 cm)",
                   "enderecos": "IBGE — CNEFE 2022, domicílio particular (camada de exposição do projeto, fora do git)",
                   "setores": "IBGE — setores censitários 2022"},
        "data_processamento_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "crs": CRS, "limiar_pct": LIMIAR,
        "metricas": {"todas_tecnologias": "cobertura_todas_tecnologias_pct (principal)",
                     "4g5g": "cobertura_4g5g_pct (sensibilidade)"},
        "metodo": "classe do setor pela cobertura da ANATEL; endereço herda a classe do seu setor 2022; área da "
                  "mancha (cumulativa, recortada pelo município) intersectada com os setores de cada classe",
        "setores_por_classe_todas_tecnologias": n_setores,
        "ressalvas": [
            "a cobertura da ANATEL é % da população do setor coberta, não % da área; aplicá-la à área da mancha "
            "supõe cobertura homogênea no setor",
            "setores da beira do rio vão até o eixo do rio; parte da área da mancha cai em setor sem endereço",
            "contagem de endereços, não de pessoas",
        ],
        "por_setor": arq_setor.name,
        "script": "scripts/processamento/alerta_cobertura_movel_inundacao.py",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Gravado %s (trimestre %s)", SAIDA.relative_to(RAIZ), trimestre)
    print(n_setores)
    print(tab.drop(columns=["definicao_mancha"]).T.to_string())


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.error("%s: %s", type(erro).__name__, erro)
        sys.exit(1)
