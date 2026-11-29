"""
Série anual por classe, tendência e matrizes de transição do MapBiomas
(Coleção 10 v2 e Coleção 11 v3), a partir dos rasters municipais de
scripts/download/uso-solo_mapbiomas_ee_anual.py (rodada A79).

Saídas em data/processed/ (cada uma com .json irmão):
    uso-solo_mapbiomas-c10-v2_1985-2024_area-por-classe_anual.csv
    uso-solo_mapbiomas-c11-v3_1985-2025_area-por-classe_anual.csv
    uso-solo_mapbiomas-c10-v2-c11-v3_tendencia-por-classe.csv
    uso-solo_mapbiomas-c10-v2-c11-v3_2020-2024_matriz-transicao.csv

Decisões
- Área: contagem de pixels × 0,0009 km² (30 m × 30 m na grade EPSG:31981).
  Percentual sobre a área do município na mesma grade (pixels com centro no
  polígono do Censo 2022). Pixels sem classe dentro do município (valor 0)
  ficam fora das classes e são registrados no .json; por isso as classes
  somam um pouco menos de 100 %.
- Nomes: lidos da legenda oficial de cada coleção, baixada pelo script de
  download. Código fora da legenda interrompe o processamento. Erros de
  grafia da legenda publicada da C11 são corrigidos na leitura
  (scripts/utils/nomes_mapbiomas.py, lote 87).

Só nomes (sem recalcular nada):
    python scripts/processamento/uso-solo_mapbiomas_serie_anual.py --so-nomes
  aplica a mesma normalização às colunas de nome das saídas já gravadas e
  confere que nenhuma coluna numérica mudou.
- Tendência: scripts/utils/tendencia.py (Mann-Kendall com correção de
  empates, declividade de Sen com IC 95 %), em km²/ano. Sem correção de
  autocorrelação. Só classes presentes em todos os anos da coleção.
- Matrizes: pixel a pixel, mesma grade nas duas coleções (sem reamostragem).

Uso:
    python scripts/processamento/uso-solo_mapbiomas_serie_anual.py --codigo-ibge 4322400
"""

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from rasterio.features import geometry_mask

RAIZ = Path(__file__).resolve().parents[2]
sys.path.append(str(RAIZ / "scripts" / "utils"))
sys.path.append(str(RAIZ / "scripts" / "download"))
from recorte_municipio import carregar_municipio_censo2022  # noqa: E402
from tendencia import mann_kendall_sen  # noqa: E402
from nomes_mapbiomas import normalizar  # noqa: E402

import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location("dl", RAIZ / "scripts" / "download" / "uso-solo_mapbiomas_ee_anual.py")
dl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dl)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

DIR_SAIDA = RAIZ / "data" / "processed"
KM2_PX = dl.RESOLUCAO_M ** 2 / 1e6
ANOS_MATRIZ = (2020, 2024)
NOME_CAMPESTRE, NOME_MOSAICO = "formação campestre", "mosaico de usos"


class CodigoForaDaLegenda(RuntimeError):
    pass


def legenda(chave: str) -> dict[int, str]:
    df = pd.read_csv(dl.DIR_LEGENDA / dl.COLECOES[chave]["legenda_arquivo"])
    return {int(c): normalizar(c, n) for c, n in zip(df["class_id"], df["class_name_pt_br"])}


# Saídas com coluna de nome de classe, e o par (código, nome) de cada uma
COLUNAS_NOME = {
    "uso-solo_mapbiomas-c10-v2_1985-2024_area-por-classe_anual.csv": [("codigo_classe", "nome_classe")],
    "uso-solo_mapbiomas-c11-v3_1985-2025_area-por-classe_anual.csv": [("codigo_classe", "nome_classe")],
    "uso-solo_mapbiomas-c10-v2-c11-v3_tendencia-por-classe.csv": [("codigo_classe", "nome_classe")],
    "uso-solo_mapbiomas-c10-v2-c11-v3_2020-2024_matriz-transicao.csv": [("codigo_origem", "nome_origem"),
                                                                        ("codigo_destino", "nome_destino")],
}


def so_nomes() -> dict:
    """Reescreve só as colunas de nome das saídas existentes; aborta se qualquer outra coluna mudaria."""
    feito = {}
    for nome, pares in COLUNAS_NOME.items():
        caminho = DIR_SAIDA / nome
        bruto = caminho.read_text(encoding="utf-8")
        df = pd.read_csv(caminho, dtype=str, keep_default_na=False)
        novo = df.copy()
        trocas = {}
        for cc, cn in pares:
            novo[cn] = [normalizar(c, n) if c.lstrip("-").isdigit() else n for c, n in zip(df[cc], df[cn])]
            for a, b in zip(df[cn], novo[cn]):
                if a != b:
                    trocas[f"{a} -> {b}"] = trocas.get(f"{a} -> {b}", 0) + 1
        outras = [c for c in df.columns if c not in {cn for _, cn in pares}]
        if not novo[outras].equals(df[outras]):
            raise RuntimeError(f"{nome}: coluna fora das de nome mudaria; nada gravado")
        if trocas:
            novo.to_csv(caminho, index=False, lineterminator="\r\n" if "\r\n" in bruto else "\n")
            j = caminho.with_suffix(".json")
            meta = json.loads(j.read_text(encoding="utf-8"))
            meta["nomes_normalizados"] = {
                "rodada": "lote 87", "data": datetime.now(timezone.utc).isoformat(),
                "regra": "scripts/utils/nomes_mapbiomas.py: grafia da legenda publicada da C11 corrigida; "
                         "valores numéricos não recalculados (só as colunas de nome foram reescritas)",
                "trocas_linhas": trocas}
            j.write_text(json.dumps(meta, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        feito[nome] = trocas
        logger.info("%s: %s", nome, trocas or "sem troca")
    return feito


def codigo_por_nome(leg: dict[int, str], nome: str) -> int:
    achados = [c for c, n in leg.items() if n.lower() == nome]
    if len(achados) != 1:
        raise CodigoForaDaLegenda(f"'{nome}' não encontrado (ou ambíguo) na legenda: {achados}")
    return achados[0]


def ler(chave: str, ano: int) -> np.ndarray:
    tif = dl.DIR_RASTER / f"uso-solo_mapbiomas-{chave}_{ano}_30m.tif"
    with rasterio.open(tif) as src:
        return src.read(1)


def gravar(df: pd.DataFrame, nome: str, meta: dict) -> Path:
    caminho = DIR_SAIDA / nome
    df.to_csv(caminho, index=False)
    meta = {**meta, "arquivo": nome, "linhas": int(len(df)),
            "data_processamento": datetime.now(timezone.utc).isoformat(),
            "script": "scripts/processamento/uso-solo_mapbiomas_serie_anual.py"}
    caminho.with_suffix(".json").write_text(json.dumps(meta, indent=2, ensure_ascii=False, default=str),
                                            encoding="utf-8")
    logger.info("%s: %d linhas", nome, len(df))
    return caminho


def serie_por_classe(chave: str, dentro: np.ndarray, area_mun: float) -> tuple[pd.DataFrame, dict]:
    leg = legenda(chave)
    a0, a1 = dl.COLECOES[chave]["anos"]
    linhas, sem_classe = [], {}
    for ano in range(a0, a1 + 1):
        dados = ler(chave, ano)[dentro]
        cod, n = np.unique(dados, return_counts=True)
        fora = sorted(set(cod.tolist()) - set(leg) - {0})
        if fora:
            raise CodigoForaDaLegenda(f"{chave} {ano}: códigos fora da legenda oficial: {fora}")
        for c, k in zip(cod.tolist(), n.tolist()):
            if c == 0:
                sem_classe[ano] = round(k * KM2_PX, 4)
                continue
            area = k * KM2_PX
            linhas.append({"ano": ano, "codigo_classe": c, "nome_classe": leg[c],
                           "area_km2": round(area, 4), "pct_municipio": round(100 * area / area_mun, 4)})
    df = pd.DataFrame(linhas).sort_values(["ano", "codigo_classe"]).reset_index(drop=True)
    return df, sem_classe


def tendencias(series: dict[str, pd.DataFrame]) -> pd.DataFrame:
    linhas = []
    for chave, df in series.items():
        a0, a1 = dl.COLECOES[chave]["anos"]
        n_anos = a1 - a0 + 1
        for (cod, nome), g in df.groupby(["codigo_classe", "nome_classe"]):
            base = {"colecao": chave, "codigo_classe": cod, "nome_classe": nome,
                    "area_km2_inicio": None, "area_km2_fim": None}
            if g["ano"].nunique() < n_anos:
                linhas.append({**base, "n_anos": int(g["ano"].nunique()),
                               "situacao": "série incompleta (classe ausente em algum ano): sem teste"})
                continue
            y = g.set_index("ano")["area_km2"].sort_index()
            r = mann_kendall_sen(y, por=1)
            sentido = ("sem tendência detectável" if r["mk_p"] >= 0.05
                       else ("aumento" if r["mk_S"] > 0 else "redução"))
            linhas.append({**base, "area_km2_inicio": y.iloc[0], "area_km2_fim": y.iloc[-1],
                           "n_anos": r["n_anos"], "situacao": "testada",
                           "mk_S": r["mk_S"], "mk_z": r["mk_z"], "mk_p": r["mk_p"],
                           "kendall_tau": r["kendall_tau"],
                           "sen_km2_por_ano": r["sen_por_1_anos"],
                           "sen_ic95_inf_km2_por_ano": r["sen_ic95_inf_por_1_anos"],
                           "sen_ic95_sup_km2_por_ano": r["sen_ic95_sup_por_1_anos"],
                           "sentido_p005": sentido})
    return pd.DataFrame(linhas)


def matriz(a: np.ndarray, b: np.ndarray, leg_a, leg_b, area_mun, rotulo: dict) -> list[dict]:
    par = a.astype(np.int32) * 256 + b.astype(np.int32)
    cod, n = np.unique(par, return_counts=True)
    linhas = []
    for c, k in zip(cod.tolist(), n.tolist()):
        ca, cb = divmod(c, 256)
        area = k * KM2_PX
        linhas.append({**rotulo, "codigo_origem": ca, "nome_origem": leg_a.get(ca, "sem classe"),
                       "codigo_destino": cb, "nome_destino": leg_b.get(cb, "sem classe"),
                       "area_km2": round(area, 4), "pct_municipio": round(100 * area / area_mun, 4)})
    return linhas


def main():
    ap = argparse.ArgumentParser(description="série anual, tendência e transições do MapBiomas (A79)")
    ap.add_argument("--codigo-ibge")
    ap.add_argument("--so-nomes", action="store_true",
                    help="só normaliza a grafia dos nomes nas saídas existentes, sem recalcular (lote 87)")
    args = ap.parse_args()
    if args.so_nomes:
        print(json.dumps(so_nomes(), indent=2, ensure_ascii=False))
        return
    if not args.codigo_ibge:
        ap.error("--codigo-ibge é obrigatório (exceto com --so-nomes)")

    municipio = carregar_municipio_censo2022(args.codigo_ibge)
    transform, largura, altura = dl.grade_municipio(municipio)
    dentro = geometry_mask(municipio.geometry, out_shape=(altura, largura), transform=transform, invert=True)
    area_mun = int(dentro.sum()) * KM2_PX
    logger.info("Município na grade: %.2f km²", area_mun)

    meta_base = {"codigo_ibge": args.codigo_ibge, "crs": dl.CRS_PADRAO, "resolucao_m": dl.RESOLUCAO_M,
                 "recorte": "malha de setores do IBGE, Censo 2022, dissolvida por CD_MUN",
                 "area_municipio_km2_grade": round(area_mun, 4),
                 "area_municipio_km2_poligono": round(float(municipio.area.sum()) / 1e6, 4),
                 "licenca": dl.LICENCA,
                 "procedencia_projeto_ee": dl.PROCEDENCIA_PROJETO_EE}

    series, chaves = {}, list(dl.COLECOES)
    for chave in chaves:
        df, sem_classe = serie_por_classe(chave, dentro, area_mun)
        a0, a1 = dl.COLECOES[chave]["anos"]
        series[chave] = df
        gravar(df, f"uso-solo_mapbiomas-{chave}_{a0}-{a1}_area-por-classe_anual.csv", {
            **meta_base, "fonte": dl.COLECOES[chave]["nome"], "asset_earth_engine": dl.COLECOES[chave]["asset"],
            "legenda": dl.COLECOES[chave]["legenda_url"],
            "transformacao_aplicada": "contagem de pixels por classe dentro do município, × 0,0009 km²; "
                                      "pct_municipio sobre a área do município na grade",
            "sem_classe_dentro_municipio_km2_por_ano": sem_classe})

    tend = tendencias(series)
    gravar(tend, "uso-solo_mapbiomas-c10-v2-c11-v3_tendencia-por-classe.csv", {
        **meta_base, "fonte": "derivado das séries anuais por classe das duas coleções",
        "metodo": "Mann-Kendall com correção de empates; declividade de Sen com IC 95 % (scipy.stats.theilslopes); "
                  "scripts/utils/tendencia.py; alfa = 0,05",
        "autocorrelacao": "NÃO corrigida (sem pré-branqueamento): o teste supõe anos independentes; séries de "
                          "uso do solo são autocorrelacionadas e os p tendem a ser otimistas",
        "transformacao_aplicada": "um teste por classe e coleção, só para classes presentes em todos os anos"})

    leg = {c: legenda(c) for c in chaves}
    linhas = []
    for ano in ANOS_MATRIZ:
        linhas += matriz(ler("c10-v2", ano)[dentro], ler("c11-v3", ano)[dentro], leg["c10-v2"], leg["c11-v3"],
                         area_mun, {"comparacao": "entre coleções, mesmo ano", "ano_origem": ano, "ano_destino": ano,
                                    "colecao_origem": "c10-v2", "colecao_destino": "c11-v3"})
    for chave in chaves:
        linhas += matriz(ler(chave, ANOS_MATRIZ[0])[dentro], ler(chave, ANOS_MATRIZ[1])[dentro], leg[chave],
                         leg[chave], area_mun, {"comparacao": "dentro da coleção, entre anos",
                                                "ano_origem": ANOS_MATRIZ[0], "ano_destino": ANOS_MATRIZ[1],
                                                "colecao_origem": chave, "colecao_destino": chave})
    mt = pd.DataFrame(linhas)
    gravar(mt, "uso-solo_mapbiomas-c10-v2-c11-v3_2020-2024_matriz-transicao.csv", {
        **meta_base, "fonte": "derivado dos rasters anuais das duas coleções, mesma grade",
        "transformacao_aplicada": "tabulação cruzada pixel a pixel dentro do município; 'sem classe' = valor 0 "
                                  "dentro do município"})

    # Resumo Campestre -> Mosaico (para o relatório)
    res = {}
    for chave in chaves:
        res[chave] = {"campestre": codigo_por_nome(leg[chave], NOME_CAMPESTRE),
                      "mosaico": codigo_por_nome(leg[chave], NOME_MOSAICO)}
    saida = {}
    for ano in ANOS_MATRIZ:
        m = mt[(mt.comparacao == "entre coleções, mesmo ano") & (mt.ano_origem == ano)]
        camp10 = float(m[m.codigo_origem == res["c10-v2"]["campestre"]]["area_km2"].sum())
        cm = float(m[(m.codigo_origem == res["c10-v2"]["campestre"]) &
                     (m.codigo_destino == res["c11-v3"]["mosaico"])]["area_km2"].sum())
        mc = float(m[(m.codigo_origem == res["c10-v2"]["mosaico"]) &
                     (m.codigo_destino == res["c11-v3"]["campestre"])]["area_km2"].sum())
        disc = float(m[m.codigo_origem != m.codigo_destino]["area_km2"].sum())
        saida[f"entre_colecoes_{ano}"] = {"campestre_c10_para_mosaico_c11_km2": round(cm, 3),
                                          "pct_municipio": round(100 * cm / area_mun, 3),
                                          "pct_da_campestre_c10": round(100 * cm / camp10, 3),
                                          "mosaico_c10_para_campestre_c11_km2": round(mc, 3),
                                          "discordancia_total_km2": round(disc, 3),
                                          "discordancia_total_pct": round(100 * disc / area_mun, 3)}
    for chave in chaves:
        m = mt[(mt.comparacao == "dentro da coleção, entre anos") & (mt.colecao_origem == chave)]
        cm = float(m[(m.codigo_origem == res[chave]["campestre"]) &
                     (m.codigo_destino == res[chave]["mosaico"])]["area_km2"].sum())
        s = series[chave]
        def area(ano, cod):
            return float(s[(s.ano == ano) & (s.codigo_classe == cod)]["area_km2"].sum())
        saida[f"dentro_{chave}_2020_2024"] = {
            "campestre_2020_para_mosaico_2024_km2": round(cm, 3), "pct_municipio": round(100 * cm / area_mun, 3),
            "perda_liquida_campestre_km2": round(area(2024, res[chave]["campestre"]) - area(2020, res[chave]["campestre"]), 3),
            "ganho_liquido_mosaico_km2": round(area(2024, res[chave]["mosaico"]) - area(2020, res[chave]["mosaico"]), 3)}
    a, b = saida["dentro_c10-v2_2020_2024"], saida["dentro_c11-v3_2020_2024"]
    saida["fracao_sensivel_a_colecao"] = {
        "pixel_a_pixel_pct": round(100 * (1 - b["campestre_2020_para_mosaico_2024_km2"] /
                                          a["campestre_2020_para_mosaico_2024_km2"]), 1),
        "perda_liquida_campestre_pct": round(100 * (1 - b["perda_liquida_campestre_km2"] /
                                                    a["perda_liquida_campestre_km2"]), 1)}
    (DIR_SAIDA / "uso-solo_mapbiomas-c10-v2-c11-v3_2020-2024_campestre-mosaico_resumo.json").write_text(
        json.dumps({**meta_base, "codigos": res, "resumo": saida,
                    "data_processamento": datetime.now(timezone.utc).isoformat()},
                   indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(saida, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
