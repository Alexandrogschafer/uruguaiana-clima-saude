"""Perfil diário de cheias selecionadas na régua do rio (estação da ANA do
município; 77150000 em Uruguaiana) — rodada A43.

Para cada cheia (mês aproximado do pico) calcula: data e valor do pico, início
e término, e dias acima de 650, 750 e 850 cm (cotas de atenção, alerta e
inundação do SGB).

Valor do dia: o mesmo de scripts/processamento/rio_tendencia_regua.py (média
diária consistida; sem ela, a bruta; 2015 só bruto). A maior leitura do dia
(7h ou 17h) vai ao lado, porque o pico instantâneo pode passar da média.

Definição do episódio (duas leituras, ambas no produto):
  - "contínuo": dias seguidos com valor do dia acima de 650 cm que contêm o
    pico; início = primeiro dia acima, término = último dia acima;
  - "com recuos": junta ao contínuo os pulsos vizinhos acima de 650 cm
    separados por até RECUO_MAX_DIAS dias abaixo de 650 cm (cheias de vários
    pulsos, como a de 1983).
Dias sem valor dentro do episódio são contados à parte (não interrompem nem
somam).

Gera (data/processed, fora do git):
    rio_perfil-cheias_ana-{estacao}_{anos}_evento.csv  (+ .json)
    rio_perfil-cheias_ana-{estacao}_{anos}_diario.csv  (dias de cada episódio)

Uso:
    python scripts/processamento/rio_perfil_cheias.py --estacao 77150000 \
        --cheias 1983-05 1983-07 2014-07 2017-06 2024-05
"""

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "processamento"))
sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
import rio_tendencia_regua as regua  # noqa: E402  (mesma regra do valor do dia)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("rio_perfil_cheias")

COTAS = (650, 750, 850)
JANELA_PICO_DIAS = 45   # o pico é procurado a ±45 dias do dia 15 do mês dado
RECUO_MAX_DIAS = 5
PROC = RAIZ / "data" / "processed"
# lote 109: regra única de pico do livro = maior leitura das 7h/17h; o valor do dia (média) fica ao lado, é o do SGB
PICO_REFERENCIA_LIVRO = {
    "coluna": "pico_maior_leitura_cm",
    "regra": "maior leitura das 7h/17h da série histórica (telemetria de 15 min só depois do fim da série) — a mesma de rio_tendencia-regua_1942-2025_anual.json, regras.maxima_anual",
    "decisao": "responsável, lote 109 (2026-11-28): regra única de pico do livro, inclusive 1983 (1.358 cm)",
    "pico_valor_dia_cm": "mantido: média diária do dia do pico, o valor que o SGB e os estudos hidráulicos usam (ex.: 1.356 cm em 1983); o livro o cita como tal",
    "data_e_episodio": "a data do pico e os episódios continuam definidos pelo maior valor do dia; nas cinco cheias deste produto a maior leitura da janela de ±45 dias cai no mesmo dia (conferido no lote 109), então pico_maior_leitura_cm é a máxima da janela pela regra do livro"
}


def episodio(v: pd.Series, pico: pd.Timestamp, recuo: int) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Início e término do trecho acima de 650 cm que contém o pico. recuo=0 é
    o contínuo; recuo>0 atravessa trechos abaixo de 650 cm de até `recuo` dias."""
    acima = v > COTAS[0]
    dias = v.index

    def anda(passo: int) -> pd.Timestamp:
        i = dias.get_loc(pico)
        ultimo = i
        abaixo = 0
        while 0 <= i + passo < len(dias):
            i += passo
            if pd.isna(v.iloc[i]):
                continue
            if acima.iloc[i]:
                ultimo, abaixo = i, 0
            else:
                abaixo += 1
                if abaixo > recuo:
                    break
        return dias[ultimo]

    return anda(-1), anda(+1)


def perfil(d: pd.DataFrame, rotulo: str) -> tuple[dict, pd.DataFrame]:
    ref = pd.Timestamp(f"{rotulo}-15")
    jan = d.loc[ref - pd.Timedelta(days=JANELA_PICO_DIAS): ref + pd.Timedelta(days=JANELA_PICO_DIAS)]
    pico = jan["valor_dia"].idxmax()
    # índice diário completo, para contar dias sem valor
    v = d["valor_dia"].reindex(pd.date_range(d.index.min(), d.index.max(), freq="D"))
    out = {"cheia": rotulo, "data_pico": pico.date(), "pico_valor_dia_cm": int(d.at[pico, "valor_dia"]),
           "pico_maior_leitura_cm": None if pd.isna(d.at[pico, "maior_leitura"]) else int(d.at[pico, "maior_leitura"]),
           "maior_leitura_no_episodio_cm": None}
    dias_ep = []
    for nome, rec in (("continuo", 0), ("com_recuos", RECUO_MAX_DIAS)):
        ini, fim = episodio(v, pico, rec)
        trecho = v.loc[ini:fim]
        out[f"{nome}_inicio"] = ini.date()
        out[f"{nome}_termino"] = fim.date()
        out[f"{nome}_duracao_dias"] = (fim - ini).days + 1
        out[f"{nome}_dias_sem_valor"] = int(trecho.isna().sum())
        for c in COTAS:
            out[f"{nome}_dias_acima_{c}"] = int((trecho > c).sum())
        if nome == "com_recuos":
            dd = d.loc[ini:fim, ["valor_dia", "maior_leitura", "consistencia"]].copy()
            dd.insert(0, "cheia", rotulo)
            dias_ep.append(dd)
            out["maior_leitura_no_episodio_cm"] = int(dd["maior_leitura"].max())
    # dias com valor acima de 850 cm logo antes do pico (subida) e depois (descida)
    return out, pd.concat(dias_ep)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--estacao", default="77150000")
    ap.add_argument("--cheias", nargs="+", default=["1983-05", "1983-07", "2014-07", "2017-06", "2024-05"],
                    help="mês aproximado do pico (AAAA-MM)")
    a = ap.parse_args()

    h, arq = regua.serie_historica(a.estacao)
    d = regua.diario(h)
    d.index = pd.to_datetime(d.index.astype(str))  # o índice vem como texto AAAA-MM-DD
    d = d.sort_index()
    linhas, diarios = [], []
    for c in a.cheias:
        o, dd = perfil(d, c)
        linhas.append(o)
        diarios.append(dd)
        log.info("%s: pico %s %d cm; contínuo %s a %s (%d dias)", c, o["data_pico"], o["pico_valor_dia_cm"],
                 o["continuo_inicio"], o["continuo_termino"], o["continuo_duracao_dias"])
    anos = f"{a.cheias[0][:4]}-{a.cheias[-1][:4]}"
    saida = PROC / f"rio_perfil-cheias_ana-{a.estacao}_{anos}_evento.csv"
    pd.DataFrame(linhas).to_csv(saida, index=False, encoding="utf-8")
    saida_d = PROC / f"rio_perfil-cheias_ana-{a.estacao}_{anos}_diario.csv"
    pd.concat(diarios).reset_index(names="data").to_csv(saida_d, index=False, encoding="utf-8")
    meta = {
        "fonte": "ANA — série histórica da estação (HidroSerieHistorica)", "origem": str(arq.relative_to(RAIZ)),
        "estacao": a.estacao, "cheias": a.cheias,
        "valor_do_dia": "média diária consistida; senão bruta (regra de rio_tendencia_regua.py)",
        "episodio": f"contínuo = dias seguidos acima de 650 cm com o pico; com recuos = atravessa até {RECUO_MAX_DIAS} dias abaixo de 650 cm",
        "cotas_cm": {"atencao": 650, "alerta": 750, "inundacao": 850},
        "pico": f"maior valor do dia a ±{JANELA_PICO_DIAS} dias do dia 15 do mês dado",
        "pico_referencia_livro": PICO_REFERENCIA_LIVRO,
        "arquivo_diario": saida_d.name,
        "data_processamento": datetime.now(timezone.utc).isoformat(), "rodada": "A43",
        "script": "scripts/processamento/rio_perfil_cheias.py",
    }
    for p in (saida, saida_d):
        p.with_suffix(".json").write_text(json.dumps(meta, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    log.info("%s e %s", saida.name, saida_d.name)


if __name__ == "__main__":
    main()
