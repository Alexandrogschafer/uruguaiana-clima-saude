"""Temperatura máxima do ar nas datas das cenas de LST sem dado local, pelas estações INMET vizinhas (rodada A31).

A BR-DWGD termina em 2025 e a A809 não tem temperatura de 2025-08-18 a 2026-04-22. Para as cenas de 2026, lê as estações
vizinhas baixadas na rodada A11 (A831 Quaraí, A830 São Borja, A826 Alegrete): Tmax diária no dia civil local, com
>= 20 horas válidas (regras da A11). Se as três tiverem dia válido e a amplitude entre elas for <= 2 °C, a mediana vira a
"referência regional" (nunca temperatura local medida); senão, fica vazia.
Validação do método em 2024–2025 (dias com as três estações): mediana das três × BR-DWGD (pixel urbano) e × A809.
Saída: data/processed/lst/tmax-ar-estacoes-vizinhas_inmet_2026_cena.csv (+ .json).
Uso: .venv/bin/python scripts/processamento/tmax_ar_cenas_estacoes_vizinhas.py
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ / "scripts" / "download"), str(RAIZ / "scripts" / "utils")]
import baixar_estacoes_inmet as a11  # noqa: E402  (leitor e regras da rodada A11)

VIZINHAS = ("A831", "A830", "A826")  # Quaraí, São Borja, Alegrete
CONCORDANCIA_C = 2.0
ARQ_CENAS = RAIZ / "data" / "processed" / "lst" / "conferencia-lst-x-ar_landsat-brdwgd-a809_verao-2013-2026_cena.csv"
ARQ_BRDWGD = RAIZ / "data" / "processed" / "clima_br-dwgd_1961-2025_diario.csv"
SAIDA = RAIZ / "data" / "processed" / "lst" / "tmax-ar-estacoes-vizinhas_inmet_2026_cena.csv"


def tmax_diaria(cod: str) -> pd.Series:
    partes = [a11.ler_horario(a11.DIR_HORARIO / f"{cod}_{ano}.csv") for ano in (2024, 2025, 2026)
              if (a11.DIR_HORARIO / f"{cod}_{ano}.csv").exists()]
    h = pd.concat(partes).dropna(subset=["datetime_utc"])
    h.loc[~h.temp_max_c.between(*a11.LIMITES["temp_max_c"]), "temp_max_c"] = np.nan
    dia = (pd.to_datetime(h.datetime_utc, utc=True) + pd.Timedelta(hours=a11.FUSO_LOCAL_H)).dt.tz_localize(None).dt.normalize()
    g = h.groupby(dia).agg(tmax=("temp_max_c", "max"), n=("temp_max_c", "count"))
    return g.tmax.where(g.n >= a11.MIN_HORAS_DEFAULT)


def main() -> None:
    est = pd.DataFrame({c: tmax_diaria(c) for c in (*VIZINHAS, "A809")})
    cen = pd.read_csv(ARQ_CENAS)
    alvo = pd.to_datetime(cen.loc[cen.tmax_ar_c.isna(), "data"])
    t = est.reindex(alvo)
    t.index.name = "data"
    v = t[list(VIZINHAS)]
    t["estacoes_validas"] = v.notna().sum(axis=1)
    t["amplitude_c"] = v.max(axis=1) - v.min(axis=1)
    ok = (t.estacoes_validas == len(VIZINHAS)) & (t.amplitude_c <= CONCORDANCIA_C)
    t["tmax_referencia_regional_c"] = v.median(axis=1).where(ok)
    t["situacao"] = np.where(ok, "referência regional (mediana de três estações vizinhas; não é medida local)",
                             np.where(t.estacoes_validas == 0, "sem dado nas três estações",
                                      np.where(t.estacoes_validas < len(VIZINHAS), "só parte das estações com dia válido", "estações discordam (> 2 °C)")))
    t = t.reset_index().assign(data=lambda x: x.data.dt.strftime("%Y-%m-%d"))
    t.to_csv(SAIDA, index=False)
    # validação em 2024–2025
    b = pd.read_csv(ARQ_BRDWGD, parse_dates=["data"]).set_index("data").Tmax_pixel_urbano
    val = est.loc["2024-01-01":"2025-12-31"].copy()
    val["mediana"] = val[list(VIZINHAS)].median(axis=1).where(val[list(VIZINHAS)].notna().all(axis=1))
    val["amp"] = val[list(VIZINHAS)].max(axis=1) - val[list(VIZINHAS)].min(axis=1)
    val["brdwgd"] = b.reindex(val.index)
    res = {}
    for ref in ("brdwgd", "A809"):
        for nome, df in (("ano", val), ("verao_dez_mar", val[val.index.month.isin([12, 1, 2, 3])])):
            k = df[[ref, "mediana"]].dropna()
            d = k.mediana - k[ref]
            res[f"{ref}_{nome}"] = {"n": int(len(k)), "vies_c": float(d.mean()), "erro_absoluto_medio_c": float(d.abs().mean()),
                                    "p90_erro_absoluto_c": float(d.abs().quantile(0.9))}
    ver = val[val.index.month.isin([12, 1, 2, 3])].dropna(subset=list(VIZINHAS))
    res["verao_amplitude_entre_as_tres"] = {"mediana_c": float(ver.amp.median()), "p90_c": float(ver.amp.quantile(0.9)),
                                            "pct_dias_ate_2c": float(100 * (ver.amp <= CONCORDANCIA_C).mean())}
    cob = {c: {m: int(est.loc[f"2026-{m:02d}", c].notna().sum()) for m in (1, 2, 3)} for c in (*VIZINHAS, "A809")}
    SAIDA.with_suffix(".json").write_text(json.dumps({
        "produto": SAIDA.name, "data_processamento": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "script": "scripts/processamento/tmax_ar_cenas_estacoes_vizinhas.py",
        "fonte": "INMET, estações automáticas A831 (Quaraí), A830 (São Borja), A826 (Alegrete) e A809 (Uruguaiana), arquivos horários do portal (rodada A11)",
        "regras": {"dia": "dia civil local (UTC−3), >= 20 horas válidas; Tmax = máximo das máximas horárias",
                   "referencia_regional": f"mediana das três quando as três têm dia válido e a amplitude é <= {CONCORDANCIA_C:g} °C; rotulada como regional, nunca como local"},
        "dias_validos_por_mes_2026": cob, "validacao_2024_2025": res}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(t.round(1).to_string(index=False))
    print(json.dumps({"cobertura_2026": cob, "validacao": res}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
