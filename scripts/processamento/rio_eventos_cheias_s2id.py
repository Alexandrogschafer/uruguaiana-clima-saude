"""
Tabela de eventos de cheia do livro: registro federal de desastre (S2ID) × pico do rio (lote 109).

Até o lote 109 a tabela de eventos do capítulo 9 não existia como arquivo: o número de desabrigados vinha do S2ID e a
cota vinha da régua, casados à mão. Este roteiro grava o casamento como produto.

Regras (decisão do responsável, lote 109):
  - PICO: maior leitura das 7h/17h da série histórica da ANA; telemetria de 15 min só depois do fim da série. É a regra
    de rio_tendencia_regua.py (regras.maxima_anual), lida pelas mesmas funções (serie_historica, diario, telemetria):
    valor do dia, regra de 2015 (só dado bruto) e filtro da telemetria vêm de lá, sem cópia.
  - JANELA: o pico é procurado a ±45 dias do dia 15 do mês do evento (a mesma de rio_perfil_cheias.py).
  - DATAÇÃO: o evento é datado pelo rio (data e mês do pico); a data do evento e a data de registro no S2ID ficam em
    colunas próprias.
  - CASAMENTO com o S2ID: registro de COBRADE hidrológico (1.2.x: inundação, enxurrada, alagamento) com data do evento
    dentro da janela; havendo mais de um, o mais próximo da data do pico. Os registros hidrológicos que não casam com
    nenhum evento ficam listados no .json.
  - média diária do dia do pico vai ao lado só como referência (é o valor que o SGB usa); não é a cota do livro.

Parametrizado por código IBGE e estação; os eventos (mês e se estão na tabela do capítulo 9) entram por argumento.

Uso:
    python scripts/processamento/rio_eventos_cheias_s2id.py --codigo-ibge 4322400 --estacao 77150000
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "processamento"))
sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
import conferencia  # noqa: E402
import rio_tendencia_regua as regua  # noqa: E402  (mesma regra do pico e do valor do dia)
from rio_perfil_cheias import JANELA_PICO_DIAS  # noqa: E402  (mesma janela)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("rio_eventos_cheias_s2id")

PROC = RAIZ / "data" / "processed"
SCRIPT = "scripts/processamento/rio_eventos_cheias_s2id.py"
ARQ_S2ID = PROC / "desastres-danos_s2id_1977-2026_municipal.csv"
COBRADE_HIDRO = "1.2."
# eventos do capítulo 9: mês (AAAA-MM) e se estão na tabela de eventos (False = citados só no texto)
EVENTOS_PADRAO = ["2009-11:t", "2014-07:t", "2014-10:t", "2015-01:t", "2015-10:t", "2015-12:t", "2017-06:t", "2024-05:t",
                  "2025-06:x", "2026-10:x"]
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"]


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def serie_do_rio(estacao: str) -> tuple[pd.DataFrame, Path, dict]:
    h, arq = regua.serie_historica(estacao)
    d = regua.diario(h)
    d.index = pd.to_datetime(d.index)
    fim = d.index.max()
    t, descartadas, ultima = regua.telemetria(estacao, fim.strftime("%Y-%m-%d"))
    t.index = pd.to_datetime(t.index)
    info = {"fim_serie_historica": fim.date().isoformat(), "telemetria_depois_do_fim": [t.index.min().date().isoformat(), str(ultima)],
            "telemetria_leituras_descartadas": descartadas}
    return pd.concat([d, t]).sort_index(), arq, info


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--codigo-ibge", default="4322400")
    ap.add_argument("--estacao", default="77150000")
    ap.add_argument("--eventos", nargs="+", default=EVENTOS_PADRAO, help="AAAA-MM:t (na tabela) ou AAAA-MM:x (só no texto)")
    a = ap.parse_args()

    D, arq_serie, info = serie_do_rio(a.estacao)
    s2 = pd.read_csv(ARQ_S2ID, dtype=str)
    s2 = s2[s2["protocolo"].str.contains(f"-{a.codigo_ibge}-", na=False) & s2["cobrade"].str.startswith(COBRADE_HIDRO, na=False)].copy()
    s2["data_evento_dt"] = pd.to_datetime(s2["data_evento"])

    linhas, usados = [], set()
    for ev in a.eventos:
        mes, marca = ev.split(":")
        ref = pd.Timestamp(f"{mes}-15")
        ini, fim = ref - pd.Timedelta(days=JANELA_PICO_DIAS), ref + pd.Timedelta(days=JANELA_PICO_DIAS)
        j = D.loc[ini:fim]
        if not j["maior_leitura"].notna().any():
            raise ValueError(f"{mes}: nenhuma leitura na janela {ini.date()}–{fim.date()}")
        dia = j["maior_leitura"].idxmax()
        cand = s2[(s2["data_evento_dt"] >= ini) & (s2["data_evento_dt"] <= fim)].copy()
        if cand.empty:
            raise ValueError(f"{mes}: nenhum registro hidrológico do S2ID na janela")
        cand["dist"] = (cand["data_evento_dt"] - dia).abs()
        r = cand.sort_values("dist").iloc[0]
        usados.add(r["protocolo"])
        mes_rio = f"{MESES[dia.month - 1]} de {dia.year}"
        mes_s2 = pd.Timestamp(r["data_evento"])
        linhas.append({
            "evento": mes, "na_tabela_do_capitulo_9": marca == "t",
            "protocolo_s2id": r["protocolo"], "cobrade": r["cobrade"], "tipologia_s2id": r["tipologia"], "status_s2id": r["status_s2id"],
            "data_evento_s2id": r["data_evento"], "data_registro_s2id": pd.to_datetime(r["data_registro"], dayfirst=True).date().isoformat(),
            "data_pico_rio": dia.date().isoformat(), "mes_pico_rio": mes_rio,
            "meses_diferentes": (dia.year, dia.month) != (mes_s2.year, mes_s2.month),
            "cota_pico_cm": int(round(j.at[dia, "maior_leitura"])), "origem_do_pico": j.at[dia, "origem"],
            "media_diaria_no_dia_do_pico_cm": round(float(j.at[dia, "valor_dia"]), 1),
            "dh_desabrigados": int(r["dh_desabrigados"]), "dh_desalojados": int(r["dh_desalojados"]),
            "dh_desabrigados_desalojados": int(r["dh_desabrigados_desalojados"]),
            "janela_inicio": ini.date().isoformat(), "janela_fim": fim.date().isoformat(),
        })
        log.info("%s: pico %s %d cm (%s) × %s %s", mes, dia.date(), linhas[-1]["cota_pico_cm"], linhas[-1]["origem_do_pico"],
                 r["protocolo"], r["data_evento"])
    df = pd.DataFrame(linhas)
    if (df["dh_desabrigados"] + df["dh_desalojados"] != df["dh_desabrigados_desalojados"]).any():
        raise ValueError("soma de desabrigados e desalojados não fecha com a coluna do S2ID")
    sobra = s2[~s2["protocolo"].isin(usados)][["protocolo", "data_evento", "tipologia", "status_s2id", "dh_desabrigados_desalojados"]]

    anos = f"{df['evento'].min()[:4]}-{df['evento'].max()[:4]}"
    saida = PROC / f"rio_eventos-cheias-s2id_ana-{a.estacao}-s2id_{anos}_evento.csv"
    r = conferencia.gravar_produto(saida, lambda p: df.to_csv(p, index=False, encoding="utf-8"), {
        "codigo_ibge": a.codigo_ibge, "estacao": a.estacao, "script": SCRIPT, "status": conferencia.STATUS_PENDENTE, "ligado_ao_portal": False,
        "descricao": "eventos de cheia do capítulo 9: registro federal de desastre (S2ID) casado com o pico do rio Uruguai na régua",
        "fontes": {
            "rio": {"descricao": "ANA, estação 77150000, série histórica (HidroSerieHistorica) e telemetria de 15 min",
                    "arquivo": str(arq_serie.relative_to(RAIZ)), "sha256": sha256(arq_serie), **info},
            "desastres": {"descricao": "S2ID — Relatório Gerencial, danos informados (desabrigados, desalojados)",
                          "arquivo": str(ARQ_S2ID.relative_to(RAIZ)), "sha256": sha256(ARQ_S2ID)}},
        "regra_de_pico": regua_texto(),
        "janela": f"±{JANELA_PICO_DIAS} dias do dia 15 do mês do evento (a de rio_perfil_cheias.py)",
        "regra_de_datacao": ("evento datado pelo rio: data_pico_rio e mes_pico_rio; a data do evento e a de registro no S2ID ficam em "
                             "data_evento_s2id e data_registro_s2id; meses_diferentes = mês do pico ≠ mês do evento no S2ID"),
        "regra_de_casamento": (f"registro do S2ID de COBRADE {COBRADE_HIDRO}x com data do evento na janela; havendo mais de um, o mais próximo "
                               "do pico do rio"),
        "media_diaria_no_dia_do_pico_cm": "referência: valor do dia (média diária consistida, senão bruta) no dia do pico; é o que o SGB usa; não é a cota do livro",
        "cobertura": {"eventos": list(df["evento"]), "na_tabela_do_capitulo_9": list(df.loc[df["na_tabela_do_capitulo_9"], "evento"]),
                      "so_no_texto": list(df.loc[~df["na_tabela_do_capitulo_9"], "evento"])},
        "registros_hidrologicos_sem_evento": sobra.to_dict("records"),
        "dados_pessoais": "nenhum: contagens agregadas por evento, como publicadas no S2ID",
        "lote": "109"})
    log.info("%s (%s)", saida.name, r)


def regua_texto() -> str:
    return ("maior leitura das 7h/17h da série histórica; telemetria de 15 min só depois do fim da série (decisão do responsável, "
            "lote 109; a mesma de rio_tendencia-regua_1942-2025_anual.json, regras.maxima_anual); 2015 com dado bruto, pela regra "
            "do projeto")


if __name__ == "__main__":
    main()
