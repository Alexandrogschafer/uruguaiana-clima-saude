"""Tendência monotônica de séries anuais: Mann-Kendall (com correção de empates) e declividade de Sen.

Sem correção de autocorrelação (pré-branqueamento): o teste supõe anos independentes.
"""

import numpy as np
import pandas as pd
from scipy import stats


def mann_kendall_sen(y: pd.Series, por: int = 10) -> dict:
    """y indexado por ano; NaN fica fora. Declividades em unidades de y por `por` anos (padrão: década)."""
    y = y.dropna()
    x = y.index.to_numpy(dtype=float)
    v = y.to_numpy(dtype=float)
    n = len(v)
    if n < 10:
        return {"n_anos": n, "aviso": "menos de 10 anos"}
    s = sum(np.sign(v[j] - v[i]) for i in range(n - 1) for j in range(i + 1, n))
    _, cont = np.unique(v, return_counts=True)
    var_s = (n * (n - 1) * (2 * n + 5) - sum(t * (t - 1) * (2 * t + 5) for t in cont)) / 18
    z = (s - np.sign(s)) / np.sqrt(var_s) if s != 0 and var_s > 0 else 0.0
    p = 2 * (1 - stats.norm.cdf(abs(z)))
    sen = stats.theilslopes(v, x)  # IC 95% (alpha padrão 0,95)
    tau = stats.kendalltau(x, v)
    return {"n_anos": n, "ano_inicio": int(x.min()), "ano_fim": int(x.max()),
            "mk_S": int(s), "mk_z": round(float(z), 3), "mk_p": round(float(p), 4),
            "kendall_tau": round(float(tau.statistic), 3),
            f"sen_por_{por}_anos": round(float(sen.slope) * por, 3) + 0.0,
            f"sen_ic95_inf_por_{por}_anos": round(float(sen.low_slope) * por, 3) + 0.0,
            f"sen_ic95_sup_por_{por}_anos": round(float(sen.high_slope) * por, 3) + 0.0}
