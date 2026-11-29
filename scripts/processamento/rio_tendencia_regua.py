"""
Tendência das máximas, mínimas e dias acima de cotas de referência na régua
do rio (estação fluviométrica da ANA do município; 77150000 em Uruguaiana),
1940-2026.

Entradas (data/raw, geradas por scripts/download/nivel_rio_ana.py):
  - série histórica diária (HidroSerieHistorica) mais recente: leituras das
    7h e 17h (media_diaria=0, brutas) e média diária (media_diaria=1),
    bruta (nivel_consistencia=1) e consistida (=2);
  - telemetria de 15 min, para os dias depois do fim da série histórica.

Regras:
  - máxima anual: maior leitura das 7h ou 17h do ano; ano sem leitura = maior
    valor do dia (mesma regra de scripts/paineis/dados_rio.py);
  - valor do dia: média diária consistida; se não houver, a bruta. Em 2015
    vale a decisão do projeto (rodadas 41 e 49): usa-se só o dado BRUTO
    (leituras e média bruta), não o consistido;
  - depois do último dia da série histórica: média diária da telemetria, e a
    máxima do ano inclui a maior leitura de 15 min. Leitura que se afasta
    mais de 100 cm da mediana do dia é descartada (ex.: 89,3 cm em
    30/10/2026);
  - dias acima de 650, 750 e 850 cm: valor do dia > cota;
  - mínima anual: menor valor do dia;
  - cobertura = dias com valor / dias do ano. 2026 é ano parcial.
Tendência: Mann-Kendall + Sen (scripts/utils/tendencia.py). Lote 92 (decisão do
responsável): os TESTES rodam só sobre os anos completos (cobertura >= 80 % e
fora o ano em curso), no período longo (desde o primeiro ano completo, 1942) e
no recente (desde 1991), regra em scripts/utils/periodo_livro.py
(regua_janela). O ano em curso continua no produto anual, para desenho. O
cenário com as pontas (1940, 1949 e o ano em curso dentro) fica só como
sensibilidade, fora do livro.

Este produto fica em data/processed (fora do git e fora dos painéis).
Nenhum número da cheia em curso vai para produto publicado.

Uso:
    python scripts/processamento/rio_tendencia_regua.py [--estacao 77150000]
    python scripts/processamento/rio_tendencia_regua.py --so-tendencia   # só os testes, sobre o anual já gravado
"""

import argparse
import calendar
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.append(str(RAIZ / "scripts" / "utils"))
from tendencia import mann_kendall_sen  # noqa: E402
from periodo_livro import regua_janela  # noqa: E402

RAW = RAIZ / "data" / "raw"
PROC = RAIZ / "data" / "processed"
ANUAL = PROC / "rio_regua_1940-2026_anual.csv"  # dados de 1940 ao ano em curso (nome mantido: é o período do registro)
COTAS = (650, 750, 850)
ANO_BRUTO = 2015  # decisão do projeto: 2015 com leituras brutas
COBERTURA_MIN = 0.80
DESVIO_MAX_TELEMETRIA = 100.0

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("rio_tendencia_regua")


def serie_historica(estacao: str) -> tuple[pd.DataFrame, Path]:
    arqs = sorted(RAW.glob(f"nivel-rio_ana-serie-historica-{estacao}_1940-*_diario.csv"))
    if not arqs:
        raise FileNotFoundError("série histórica não encontrada em data/raw")
    acesso = {a: json.loads(a.with_suffix(".json").read_text(encoding="utf-8")).get("data_acesso", "") for a in arqs}
    arq = max(arqs, key=lambda a: acesso[a])
    h = pd.read_csv(arq, dtype={"codigo_estacao": str})
    return h[h["codigo_estacao"] == estacao].dropna(subset=["cota_cm"]), arq


def diario(h: pd.DataFrame) -> pd.DataFrame:
    """Valor do dia (média) e maior leitura do dia, com a regra de 2015."""
    h = h.copy()
    h["ano"] = h["data"].str[:4].astype(int)
    em_2015 = h["ano"] == ANO_BRUTO
    h = h[~em_2015 | (h["nivel_consistencia"] == 1)]  # 2015: só bruto
    med = h[h["media_diaria"] == 1].sort_values("nivel_consistencia").groupby("data").last()  # consistido vence
    leit = h[h["media_diaria"] == 0].groupby("data")["cota_cm"].max()
    d = pd.DataFrame({"valor_dia": med["cota_cm"], "consistencia": med["nivel_consistencia"], "maior_leitura": leit})
    d["origem"] = "serie_historica"
    return d


def telemetria(estacao: str, depois_de: str) -> pd.DataFrame:
    arqs = sorted(RAW.glob(f"nivel-rio_ana-telemetria-{estacao}_*_15min.csv"))
    t = pd.concat([pd.read_csv(a, dtype={"codigo_estacao": str}) for a in arqs]).drop_duplicates("data_hora")
    t = t[(t["codigo_estacao"] == estacao)].dropna(subset=["nivel_cm"])
    t["data"] = t["data_hora"].str[:10]
    t = t[t["data"] > depois_de]
    mediana = t.groupby("data")["nivel_cm"].transform("median")
    fora = (t["nivel_cm"] - mediana).abs() > DESVIO_MAX_TELEMETRIA
    if fora.any():
        logger.info("telemetria: %d leitura(s) descartada(s) por desvio > %g cm: %s", int(fora.sum()),
                    DESVIO_MAX_TELEMETRIA, t.loc[fora, ["data_hora", "nivel_cm"]].values.tolist())
    t = t[~fora]
    g = t.groupby("data")["nivel_cm"]
    d = pd.DataFrame({"valor_dia": g.mean(), "maior_leitura": g.max()})
    d["consistencia"], d["origem"] = 0, "telemetria"
    return d, int(fora.sum()), t["data_hora"].max()


def anual(d: pd.DataFrame) -> pd.DataFrame:
    d = d.copy()
    d["ano"] = d.index.str[:4].astype(int)
    linhas = []
    for a, g in d.groupby("ano"):
        leit = g["maior_leitura"].dropna()
        maxima, origem = (float(leit.max()), "leitura") if len(leit) else (float(g["valor_dia"].max()), "maior valor do dia")
        dia_max = (leit.idxmax() if len(leit) else g["valor_dia"].idxmax())
        n_dias = 366 if calendar.isleap(a) else 365
        v = g["valor_dia"].dropna()
        lin = {"ano": a, "maxima_cm": maxima, "maxima_data": dia_max, "maxima_origem": origem,
               "minima_cm": float(v.min()) if len(v) else None, "minima_data": v.idxmin() if len(v) else None,
               "dias_com_valor": int(len(v)), "cobertura_pct": round(100 * len(v) / n_dias, 1),
               "fonte_dias": "+".join(sorted(g["origem"].unique()))}
        for c in COTAS:
            lin[f"dias_acima_{c}"] = int((v > c).sum())
        linhas.append(lin)
    out = pd.DataFrame(linhas).set_index("ano")
    out["ano_parcial_ou_lacuna"] = out["cobertura_pct"] < 100 * COBERTURA_MIN
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--estacao", default="77150000")
    ap.add_argument("--so-tendencia", action="store_true", help="só os testes, sobre o anual já gravado (lote 92)")
    a = ap.parse_args()
    if a.so_tendencia:
        so_tendencia(a.estacao)
        return
    h, arq_serie = serie_historica(a.estacao)
    d = diario(h)
    fim_serie = d.index.max()
    tel, descartadas, ultima_tel = telemetria(a.estacao, fim_serie)
    d = pd.concat([d, tel]).sort_index()
    an = anual(d)
    ano_corrente = int(d.index.max()[:4])
    an.loc[ano_corrente, "ano_parcial_ou_lacuna"] = True

    an.to_csv(ANUAL)
    gravar_tendencias(an, {"fonte": f"ANA — estação {a.estacao}: série histórica diária (HidroSerieHistorica) e telemetria de 15 min",
                           "entrada_serie": str(arq_serie.relative_to(RAIZ)), "fim_serie_historica": fim_serie,
                           "telemetria_ate": ultima_tel, "telemetria_leituras_descartadas": descartadas,
                           "ultimo_dia_da_serie": d.index.max()})


def gravar_tendencias(an: pd.DataFrame, origem: dict) -> Path:
    """Testes da régua (lote 92): cenário principal só com os anos completos; o com pontas fica como sensibilidade."""
    jan = regua_janela(an)
    ini, fim = jan["janela_longa"]
    r0 = jan["janela_recente"][0]
    ano_corrente = jan["ano_em_curso"]
    saida = PROC / f"rio_tendencia-regua_{ini}-{fim}_anual.csv"
    variaveis = ["maxima_cm", "minima_cm"] + [f"dias_acima_{c}" for c in COTAS]
    completos = an.loc[jan["anos_completos"]]
    cenarios = {
        # principal (livro): só anos completos
        "anos_completos": {f"{ini}-{fim}": completos.loc[ini:fim], f"{r0}-{fim}": completos.loc[r0:fim]},
        # sensibilidade (fora do livro): todos os anos com valor, até o ano em curso (era o principal até o lote 91)
        "sensibilidade_com_pontas": {f"{int(an.index.min())}-{ano_corrente}": an,
                                     f"{r0}-{ano_corrente}": an.loc[r0:ano_corrente]},
    }
    linhas = []
    for cenario, pers in cenarios.items():
        for nome, s in pers.items():
            for v in variaveis:
                linhas.append({"periodo": nome, "cenario": cenario, "variavel": v, **mann_kendall_sen(s[v])})
    tab = pd.DataFrame(linhas)
    tab.to_csv(saida, index=False)
    saida.with_suffix(".json").write_text(json.dumps({
        **origem,
        "data_processamento_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "regras": {
            "maxima_anual": "maior leitura das 7h/17h (série) ou de 15 min (telemetria, só depois do fim da série); "
                            "ano sem leitura = maior valor do dia",
            "valor_do_dia": "média diária consistida; senão bruta; depois do fim da série, média da telemetria",
            "2015": "decisão do projeto: só dado bruto (leituras e média bruta); máxima 1.143 cm, e não 1.328 cm",
            "dias_acima": f"valor do dia > {COTAS} cm", "minima_anual": "menor valor do dia",
            "telemetria_filtro": f"descartada leitura a mais de {DESVIO_MAX_TELEMETRIA:g} cm da mediana do dia",
            "cenario_anos_completos": f"PRINCIPAL (lote 92): exclui anos com cobertura < {COBERTURA_MIN:.0%} e o ano em "
                                      f"curso ({ano_corrente}); {jan['n_anos_completos']} anos completos em {ini}-{fim}",
            "cenario_sensibilidade_com_pontas": "todos os anos com valor, até o ano em curso; só sensibilidade, fora do livro",
            "tendencia": "Mann-Kendall com correção de empates (sem correção de autocorrelação) e declividade "
                         "de Sen com IC 95%; unidades por 10 anos",
        },
        "anos_parcial_ou_lacuna": [int(x) for x in an.index[an["ano_parcial_ou_lacuna"]]],
        "janela_de_teste": {
            "regra": jan["regra"], "decisao": "responsável, lote 92",
            "periodo_longo": f"{ini}-{fim}", "periodo_recente": f"{r0}-{fim}",
            "n_anos_completos": jan["n_anos_completos"],
            "primeiro_ano_com_registro": jan["primeiro_ano_com_registro"],
            "fora_por_cobertura_pct": jan["fora_por_cobertura"], "sem_registro": jan["sem_registro"],
            "ano_em_curso": ano_corrente, "cobertura_ano_em_curso_pct": jan["cobertura_ano_em_curso_pct"],
            "ano_em_curso_no_desenho": f"{ano_corrente} aparece nas figuras (marcador ou barra vazada, com chamada) e fica fora do teste",
        },
        "substitui": "rio_tendencia-regua_1940-2026_anual (até o lote 91; principal era 'todos_os_anos', 1940-2026), "
                     "guardado em data/processed/_substituidos/",
        "anual": "rio_regua_1940-2026_anual.csv (máxima, mínima, dias acima, cobertura por ano)",
        "aviso": "produto de trabalho, não publicado; inclui o ano da cheia em curso (2026)",
        "script": "scripts/processamento/rio_tendencia_regua.py",
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    logger.info("Gravado %s", saida.relative_to(RAIZ))
    cols = ["periodo", "cenario", "variavel", "n_anos", "mk_z", "mk_p", "sen_por_10_anos",
            "sen_ic95_inf_por_10_anos", "sen_ic95_sup_por_10_anos"]
    print(tab[cols].to_string())
    return saida


def ultimo_dia_conferido(estacao: str) -> str:
    """Lote 93: último dia com valor na série diária (base do rótulo "até dd/mm/aaaa" das figuras). Lê data/raw sem
    gravar nada e aborta se o anual refeito não for idêntico ao gravado (aí é preciso rodar o script completo)."""
    import io
    h, _arq = serie_historica(estacao)
    d = diario(h)
    tel, _n, _u = telemetria(estacao, d.index.max())
    d = pd.concat([d, tel]).sort_index()
    an = anual(d)
    an.loc[int(d.index.max()[:4]), "ano_parcial_ou_lacuna"] = True
    buf = io.StringIO()
    an.to_csv(buf)
    if buf.getvalue() != ANUAL.read_text(encoding="utf-8"):
        raise RuntimeError("o anual refeito dos brutos difere do gravado: rodar sem --so-tendencia")
    return d.index.max()


def so_tendencia(estacao: str = "77150000") -> Path:
    """Lote 92: refaz só os testes sobre o anual já gravado (o anual não muda). Lote 93: grava também o último dia
    da série, conferido contra os brutos."""
    an = pd.read_csv(ANUAL).set_index("ano")
    an["ano_parcial_ou_lacuna"] = an["ano_parcial_ou_lacuna"].astype(str).str.lower() == "true"
    antigo = sorted(PROC.glob("rio_tendencia-regua_*_anual.json"))
    origem = {}
    if antigo:
        m = json.loads(antigo[-1].read_text(encoding="utf-8"))
        origem = {k: m[k] for k in ("fonte", "entrada_serie", "fim_serie_historica", "telemetria_ate",
                                    "telemetria_leituras_descartadas") if k in m}
    origem["anual_lido_de"] = str(ANUAL.relative_to(RAIZ))
    origem["anual_nao_refeito"] = "--so-tendencia: o anual não foi recalculado; os testes usam o anual já gravado"
    origem["ultimo_dia_da_serie"] = ultimo_dia_conferido(estacao)
    return gravar_tendencias(an, origem)


if __name__ == "__main__":
    try:
        main()
    except Exception as erro:
        logger.error("%s: %s", type(erro).__name__, erro)
        sys.exit(1)
