"""
Índice de precipitação padronizada (SPI, McKee et al., 1993) do município,
nas escalas de 3, 6 e 12 meses, com duas fontes de chuva mensal média
municipal já no acervo:
  - BR-DWGD v3.2.4, 1961-2025 (data/processed/clima_br-dwgd_1961-2025_mensal.csv,
    coluna pr_media_municipal), calibração 1991-2020 (normal OMM);
  - MERGE/CPTEC, 2010-2026 (data/raw/precipitacao_merge-inpe_2010-2026_mensal.csv),
    calibração em todos os anos completos disponíveis — série curta (< 30
    anos): o ajuste da gama é instável e o SPI do MERGE é só indicativo.

Método: soma móvel de k meses; para cada mês do calendário, ajuste de uma
distribuição gama (scipy, loc = 0) aos totais positivos do período de
calibração, probabilidade mista com a fração de zeros q
(H = q + (1 - q)·G), e transformação para a normal padrão.

Classes de seca (McKee): -1,00 a -1,49 moderada; -1,50 a -1,99 severa;
≤ -2,00 extrema. Período de seca = meses consecutivos com SPI ≤ -1.

Cruzamento com o S2ID: para cada reconhecimento federal de ESTIAGEM no
município (data/raw/desastres_s2id_2013-2026_estadual.csv), o índice
"reproduz" o evento se houver SPI ≤ -1 em alguma escala no mês do decreto
ou nos 3 meses anteriores.

Saídas:
    data/processed/spi_br-dwgd-merge_1961-2026_mensal.csv          (+ .json)
    data/processed/spi_br-dwgd-merge_periodos-seca.csv            (+ .json)
    data/processed/spi_br-dwgd-merge_cruzamento-s2id-estiagem.csv (+ .json)

Uso:
    python scripts/processamento/spi_precipitacao.py --codigo-ibge 4322400
"""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

RAIZ = Path(__file__).resolve().parents[2]
DIR_PROC = RAIZ / "data" / "processed"
BR_DWGD = DIR_PROC / "clima_br-dwgd_1961-2025_mensal.csv"
MERGE = RAIZ / "data" / "raw" / "precipitacao_merge-inpe_2010-2026_mensal.csv"
S2ID = RAIZ / "data" / "raw" / "desastres_s2id_2013-2026_estadual.csv"
ESCALAS = [3, 6, 12]
JANELA_MESES = 3


def spi(chuva: pd.Series, k: int, cal: tuple[int, int]) -> pd.Series:
    """SPI de escala k; chuva mensal indexada por mês (Timestamp no 1º dia)."""
    acum = chuva.rolling(k, min_periods=k).sum()
    saida = pd.Series(np.nan, index=acum.index)
    for mes in range(1, 13):
        sel = acum[acum.index.month == mes]
        base = sel[(sel.index.year >= cal[0]) & (sel.index.year <= cal[1])].dropna()
        if len(base) < 10:
            continue
        q = (base <= 0).mean()
        pos = base[base > 0]
        a, _, escala = stats.gamma.fit(pos, floc=0)
        h = q + (1 - q) * stats.gamma.cdf(sel.clip(lower=0), a, loc=0, scale=escala)
        h = np.clip(h, 1e-6, 1 - 1e-6)  # evita ±infinito nos extremos
        saida.loc[sel.index] = stats.norm.ppf(h)
    return saida


def classe(v: float) -> str | None:
    if pd.isna(v) or v > -1:
        return None
    return "extrema" if v <= -2 else "severa" if v <= -1.5 else "moderada"


def periodos(serie: pd.Series) -> list[dict]:
    seco = serie <= -1
    grupo = (seco != seco.shift()).cumsum()
    out = []
    for _, g in serie[seco].groupby(grupo[seco]):
        out.append({"inicio": g.index.min().strftime("%Y-%m"), "fim": g.index.max().strftime("%Y-%m"),
                    "meses": len(g), "spi_minimo": round(float(g.min()), 2),
                    "mes_minimo": g.idxmin().strftime("%Y-%m"), "classe_pior": classe(g.min())})
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo-ibge", default="4322400")
    a = ap.parse_args()

    br = pd.read_csv(BR_DWGD, parse_dates=["mes"]).set_index("mes")["pr_media_municipal"]
    mg = pd.read_csv(MERGE)
    mg = mg[mg["codigo_ibge"].astype(str) == a.codigo_ibge]
    mg.index = pd.to_datetime(dict(year=mg["ano"], month=mg["mes"], day=1))
    mg = mg["precipitacao_media_mm"].sort_index()
    anos_completos_mg = mg.groupby(mg.index.year).count()
    cal_mg = (int(mg.index.year.min()), int(anos_completos_mg[anos_completos_mg == 12].index.max()))
    fontes = {"br-dwgd": (br, (1991, 2020)), "merge": (mg, cal_mg)}

    tab = []
    for fonte, (serie, cal) in fontes.items():
        for k in ESCALAS:
            s = spi(serie, k, cal)
            tab.append(pd.DataFrame({"mes": s.index, "fonte": fonte, "escala_meses": k,
                                     "spi": s.round(3).values, "classe_seca": [classe(v) for v in s.values]}))
    tab = pd.concat(tab, ignore_index=True)
    p1 = DIR_PROC / "spi_br-dwgd-merge_1961-2026_mensal.csv"
    tab.to_csv(p1, index=False)

    per = []
    for (fonte, k), g in tab.groupby(["fonte", "escala_meses"]):
        for p in periodos(g.set_index("mes")["spi"].dropna()):
            per.append({"fonte": fonte, "escala_meses": k, **p})
    per = pd.DataFrame(per)
    p2 = DIR_PROC / "spi_br-dwgd-merge_periodos-seca.csv"
    per.to_csv(p2, index=False)

    s2 = pd.read_csv(S2ID, dtype=str)
    est = s2[s2["Código IBGE"].str[:6] == a.codigo_ibge[:6]]
    est = est[est["Desastre"].str.contains("ESTIAGEM", na=False)]
    cruz = []
    for _, e in est.iterrows():
        dec = pd.Timestamp(e["Data do Decreto"]).to_period("M").to_timestamp()
        jan = pd.date_range(dec - pd.DateOffset(months=JANELA_MESES), dec, freq="MS")
        for fonte in fontes:
            g = tab[(tab.fonte == fonte) & tab.mes.isin(jan)]
            if g["spi"].notna().sum() == 0:
                cruz.append({"decreto": e["Data do Decreto"], "fonte": fonte, "reproduz": None,
                             "observacao": "sem SPI na janela (fora do período da fonte)"})
                continue
            pior = g.loc[g["spi"].idxmin()]
            linha = {"decreto": e["Data do Decreto"], "se_ecp": e["SE/ECP"], "fonte": fonte,
                     "janela": f"{jan[0]:%Y-%m} a {jan[-1]:%Y-%m}",
                     "spi_minimo": pior["spi"], "escala_do_minimo": int(pior["escala_meses"]),
                     "mes_do_minimo": f"{pior['mes']:%Y-%m}", "classe": classe(pior["spi"]),
                     "reproduz": bool(pior["spi"] <= -1)}
            for k in ESCALAS:
                v = g[g.escala_meses == k]["spi"].min()
                linha[f"spi{k}_minimo_janela"] = None if pd.isna(v) else round(float(v), 2)
            cruz.append(linha)
    cruz = pd.DataFrame(cruz)
    p3 = DIR_PROC / "spi_br-dwgd-merge_cruzamento-s2id-estiagem.csv"
    cruz.to_csv(p3, index=False)

    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    comum = {"fontes": {"br-dwgd": {"arquivo": str(BR_DWGD.relative_to(RAIZ)), "calibracao": [1991, 2020]},
                        "merge": {"arquivo": str(MERGE.relative_to(RAIZ)), "calibracao": list(cal_mg),
                                  "aviso": "calibração com menos de 30 anos: SPI indicativo"}},
             "metodo": "SPI (McKee et al., 1993), gama com loc=0 por mês do calendário, probabilidade mista "
                       "com zeros", "escalas_meses": ESCALAS, "codigo_ibge": a.codigo_ibge,
             "data_processamento_utc": agora, "script": "scripts/processamento/spi_precipitacao.py"}
    p1.with_suffix(".json").write_text(json.dumps({**comum, "transformacao": "SPI mensal por fonte e escala"},
                                                  ensure_ascii=False, indent=2), encoding="utf-8")
    p2.with_suffix(".json").write_text(json.dumps({**comum, "transformacao": "meses consecutivos com SPI ≤ -1"},
                                                  ensure_ascii=False, indent=2), encoding="utf-8")
    p3.with_suffix(".json").write_text(json.dumps({**comum, "fonte_eventos": str(S2ID.relative_to(RAIZ)),
        "transformacao": f"reproduz = SPI ≤ -1 em alguma escala do mês do decreto até {JANELA_MESES} meses antes"},
        ensure_ascii=False, indent=2), encoding="utf-8")
    print(cruz.to_string(index=False))


if __name__ == "__main__":
    main()
