"""
Tabela única das tendências do livro (lote 83): uma linha por série × recorte × período.

Todas pelo mesmo método: Mann-Kendall com correção de empates e declividade de Sen com IC 95 %
(scripts/utils/tendencia.py). SEM correção de autocorrelação: o teste supõe anos independentes.
Veredito: "detectável" se p < 0,05; "detectável, fraca" se p < 0,05 e o limite do IC encosta em 0.

Pontas descartadas:
  - BR-DWGD: 2025 (a célula urbana fica sem estação de entrada depois de 17/08/2025; extrato 81);
  - régua: anos com cobertura < 80 % (1940, 1949) e o ano em curso (2026); 1941 não tem registro. Lote 92: regra em
    scripts/utils/periodo_livro.py (regua_janela), a mesma do produto da régua; testes só sobre os 83 anos completos;
  - SPI: 1961, ano em que as janelas de 3, 6 e 12 meses não se completam, e 2025 (mesma célula do BR-DWGD; lote 91);
  - MapBiomas: nenhuma (resultado da A79, lido do produto);
  - focos de queimada: nenhuma (2010-2025 completos; 2026 não publicado).

Saídas (data/processed/, cada uma com .json):
  - tendencias-livro_consolidado_1942-2025.csv      todas as séries
  - clima_br-dwgd-tendencia-chuva-extrema_1961-2024_anual.csv   recorte da chuva extrema (Parte 2 do lote 83)

Uso:
    python scripts/processamento/tendencias_livro_consolidado.py --codigo-ibge 4322400
    python scripts/processamento/tendencias_livro_consolidado.py --so-nomes   # só a grafia das classes (lote 87)
    python scripts/processamento/tendencias_livro_consolidado.py --so-regua   # só as linhas da régua (lote 92)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
from tendencia import mann_kendall_sen  # noqa: E402
from nomes_mapbiomas import normalizar  # noqa: E402
from periodo_livro import FIM_TESTE, REGRA, regua_janela  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("tendencias_livro")

P, R = RAIZ / "data" / "processed", RAIZ / "data" / "raw"
ARQ = {
    "anual": P / "clima_br-dwgd_1961-2025_anual.csv",
    "extremos": P / "clima_br-dwgd-extremos_1961-2025_anual.csv",
    "regua": P / "rio_regua_1940-2026_anual.csv",
    "mapbiomas": P / "uso-solo_mapbiomas-c10-v2-c11-v3_tendencia-por-classe.csv",
    "focos": R / "focos-queimada_inpe_2010-2025_pontual.csv",
    "spi": P / "spi_br-dwgd-merge_1961-2026_mensal.csv",
}
SAIDA = P / "tendencias-livro_consolidado_1942-2025.csv"
SAIDA_CHUVA = P / "clima_br-dwgd-tendencia-chuva-extrema_1961-2024_anual.csv"

RECORTES = {"pixel_urbano": "unidade", "media_municipal": "agregado"}
# (coluna base, nome, unidade da declividade, capítulo)
CLIMA = [
    ("tmax_media", "Tmax média anual", "°C/década", "2"),
    ("tmin_media", "Tmin média anual", "°C/década", "2"),
    ("tmed_simples", "média simples (Tmax+Tmin)/2", "°C/década", "2"),
    ("pr_total_mm", "chuva anual", "mm/década", "2"),
]
EXTREMOS = [
    ("dias_tmax_ge35", "dias com Tmax ≥ 35 °C", "dias/década", "11"),
    ("dias_tmax_ge32", "dias com Tmax ≥ 32 °C", "dias/década", "11"),
    ("noites_tmin_ge20", "noites com Tmin ≥ 20 °C", "dias/década", "11"),
    ("ondas_calor_dias", "dias em onda de calor (P90)", "dias/década", "11"),
    ("ondas_calor_n", "número de ondas de calor (P90)", "ondas/década", "11"),
    ("rx1day", "maior chuva em um dia (Rx1day)", "mm/década", "12"),
    ("dias_pr_ge30", "dias com chuva ≥ 30 mm", "dias/década", "12"),
    ("dias_pr_ge50", "dias com chuva ≥ 50 mm", "dias/década", "12"),
    ("cdd", "maior sequência seca (chuva < 1 mm)", "dias/década", "10"),
]
CHUVA_EXTREMA = {"rx1day", "dias_pr_ge30", "dias_pr_ge50", "cdd"}


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def veredito(p: float | None, lo: float | None, hi: float | None) -> str:
    if p is None or pd.isna(p):
        return "não testada"
    if p >= 0.05:
        return "não detectável"
    fraca = (lo is not None and abs(lo) < 1e-12) or (hi is not None and abs(hi) < 1e-12)
    return "detectável, fraca" if fraca else "detectável"


def linha(grupo, serie, fonte, nivel, recorte, unidade, cap, y: pd.Series, por: int = 10) -> dict:
    r = mann_kendall_sen(y, por=por)
    k = f"_por_{por}_anos"
    sen, lo, hi = r.get(f"sen{k}"), r.get(f"sen_ic95_inf{k}"), r.get(f"sen_ic95_sup{k}")
    return {"grupo": grupo, "serie": serie, "fonte": fonte, "nivel": nivel, "recorte": recorte,
            "periodo": f"{r.get('ano_inicio')}-{r.get('ano_fim')}", "n_anos": r["n_anos"], "unidade_declividade": unidade,
            "sen": sen, "ic95_inf": lo, "ic95_sup": hi, "mk_S": r.get("mk_S"), "mk_p": r.get("mk_p"),
            "veredito": veredito(r.get("mk_p"), lo, hi), "capitulo": cap}


def clima() -> list[dict]:
    a = pd.read_csv(ARQ["anual"]).set_index("ano")
    e = pd.read_csv(ARQ["extremos"]).set_index("ano")
    out = []
    for rec, niv in RECORTES.items():
        for base, nome, un, cap in CLIMA:
            for ini in (1961, 1991):
                out.append(linha("clima", nome, "BR-DWGD v3.2.4", niv, rec, un, cap, a.loc[ini:FIM_TESTE, f"{base}_{rec}"]))
        for base, nome, un, cap in EXTREMOS:
            for ini in (1961, 1991):
                out.append(linha("chuva extrema" if base in CHUVA_EXTREMA else "calor", nome, "BR-DWGD v3.2.4", niv, rec, un,
                                 cap, e.loc[ini:FIM_TESTE, f"{base}_{rec}"]))
    return out


def regua() -> list[dict]:
    r = pd.read_csv(ARQ["regua"]).set_index("ano")
    jan = regua_janela(r)  # lote 92: só anos completos (sem 1940, 1949 e o ano em curso, 2026)
    r = r.loc[jan["anos_completos"]]
    ini, fim = jan["janela_longa"]
    out = []
    for col, nome, un in [("maxima_cm", "máxima anual da régua", "cm/década"), ("minima_cm", "mínima anual da régua", "cm/década"),
                          ("dias_acima_650", "dias acima de 650 cm", "dias/década"),
                          ("dias_acima_750", "dias acima de 750 cm", "dias/década"),
                          ("dias_acima_850", "dias acima de 850 cm", "dias/década")]:
        for i0 in (ini, jan["janela_recente"][0]):
            out.append(linha("rio", nome, "ANA 77150000", "unidade", "estação", un, "3", r.loc[i0:fim, col]))
    return out


def regra_regua() -> dict:
    """Registro explícito da janela da régua (lote 92) para o .json do consolidado."""
    jan = regua_janela(pd.read_csv(ARQ["regua"]))
    ini, fim = jan["janela_longa"]
    return {"decisao": "responsável, lote 92", "regra": jan["regra"],
            "periodo_longo": f"{ini}-{fim}", "periodo_recente": f"{jan['janela_recente'][0]}-{fim}",
            "n_anos_completos": jan["n_anos_completos"], "primeiro_ano_com_registro": jan["primeiro_ano_com_registro"],
            "fora_por_cobertura_pct": jan["fora_por_cobertura"], "sem_registro": jan["sem_registro"],
            "ano_em_curso": jan["ano_em_curso"], "cobertura_ano_em_curso_pct": jan["cobertura_ano_em_curso_pct"],
            "ano_em_curso_no_desenho": f"{jan['ano_em_curso']} aparece nas figuras (marcador ou barra vazada, com chamada) "
                                       "e fica fora do teste",
            "por_que_1942": (f"o registro começa em {jan['primeiro_ano_com_registro']}, mas esse ano tem "
                             f"{jan['fora_por_cobertura'].get(jan['primeiro_ano_com_registro'], 0):g}".replace(".", ",") + " % dos dias; "
                             f"{', '.join(map(str, jan['sem_registro'])) or 'nenhum ano'} sem nenhum registro; "
                             f"{ini} é o primeiro ano completo")}


def so_regua() -> dict:
    """Lote 92: refaz só as linhas da régua na tabela gravada e grava a regra no .json; aborta se qualquer linha de
    outro grupo mudaria (as demais não são recalculadas). Devolve as diferenças célula a célula das linhas da régua."""
    bruto = SAIDA.read_text(encoding="utf-8")
    df = pd.read_csv(SAIDA)
    novo_r = pd.DataFrame(regua())
    velho_r = df[df["grupo"] == "rio"].reset_index(drop=True)
    if len(novo_r) != len(velho_r) or list(novo_r.columns) != list(df.columns):
        raise RuntimeError("a régua mudou de forma (linhas ou colunas); nada gravado")
    novo_r = novo_r.astype(df.dtypes.to_dict())  # mesmo tipo de coluna do arquivo gravado (ex.: capitulo int)
    dif = {}
    for i in range(len(novo_r)):
        for c in df.columns:
            a_, b_ = velho_r.loc[i, c], novo_r.loc[i, c]
            if not (a_ == b_ or (pd.isna(a_) and pd.isna(b_))):
                dif.setdefault(f"{velho_r.loc[i, 'serie']} | {velho_r.loc[i, 'periodo']}", {})[c] = [a_, b_]
    eh_rio = (df["grupo"] == "rio").to_numpy()
    out = pd.concat([df[~eh_rio & (df.index < df.index[eh_rio][0])], novo_r,
                     df[~eh_rio & (df.index > df.index[eh_rio][-1])]], ignore_index=True)
    if not (out["grupo"] == df["grupo"]).all():
        raise RuntimeError("as linhas da régua não são contíguas; nada gravado")
    # conferência no texto: toda linha fora da régua tem de sair idêntica
    eol = "\r\n" if "\r\n" in bruto else "\n"
    texto = out.to_csv(index=False, lineterminator=eol)
    lv, ln = bruto.split(eol), texto.split(eol)  # [cabeçalho, linhas..., ""]
    if len(lv) != len(ln) or lv[0] != ln[0] or lv[-1] != ln[-1] or \
            any(lv[i + 1] != ln[i + 1] for i in range(len(df)) if not eh_rio[i]):
        raise RuntimeError("só as linhas da régua podem mudar; nada gravado")
    if texto != bruto:
        SAIDA.write_text(texto, encoding="utf-8", newline="")
    j = SAIDA.with_suffix(".json")
    meta = json.loads(j.read_text(encoding="utf-8"))
    meta["pontas_descartadas"]["régua"] = "1940, 1949 (cobertura < 80 %) e 2026 (em curso; desenhado, fora do teste); 1941 sem registro"
    meta["regra_regua"] = regra_regua()
    meta["entradas"] = [{"arquivo": str(p.relative_to(RAIZ)), "sha256": sha256(p)} for p in ARQ.values()]
    meta["sha256"] = sha256(SAIDA)
    meta["regua_refeita"] = {"rodada": "lote 92", "data_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "o_que": "só as linhas do grupo 'rio' recalculadas; demais grupos conferidos idênticos",
                             "celulas_alteradas": {k: {c: [str(x) for x in v] for c, v in d.items()} for k, d in dif.items()}}
    j.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("régua: %d linha(s) com diferença", len(dif))
    return dif


def mapbiomas() -> list[dict]:
    m = pd.read_csv(ARQ["mapbiomas"])
    out = []
    for _, x in m.iterrows():
        anos = "1985-2024" if x["colecao"] == "c10-v2" else "1985-2025"
        out.append({"grupo": "uso do solo", "serie": f"{normalizar(x['codigo_classe'], x['nome_classe'])} ({int(x['codigo_classe'])})",
                    "fonte": "MapBiomas " + ("Coleção 10, coverage_v2" if x["colecao"] == "c10-v2" else "Coleção 11, coverage_v3"),
                    "nivel": "agregado", "recorte": "município", "periodo": anos, "n_anos": int(x["n_anos"]),
                    "unidade_declividade": "km²/ano", "sen": x["sen_km2_por_ano"], "ic95_inf": x["sen_ic95_inf_km2_por_ano"],
                    "ic95_sup": x["sen_ic95_sup_km2_por_ano"], "mk_S": x["mk_S"], "mk_p": x["mk_p"],
                    "veredito": veredito(x["mk_p"], x["sen_ic95_inf_km2_por_ano"], x["sen_ic95_sup_km2_por_ano"])
                    if x["situacao"] == "testada" else "não testada (série incompleta)", "capitulo": "4"})
    return out


def focos(codigo_ibge: str) -> list[dict]:
    f = pd.read_csv(ARQ["focos"])
    f = f[f["codigo_ibge"].astype(str).str[:7] == codigo_ibge] if "codigo_ibge" in f else f
    anos = range(2010, 2026)
    tot = f.groupby("ano").size().reindex(anos, fill_value=0)
    ref = f[f["satelite"] == "AQUA_M-T"].groupby("ano").size().reindex(anos, fill_value=0)
    return [linha("queimadas", "focos, todos os satélites (série heterogênea)", "INPE BDQueimadas", "agregado", "município",
                  "focos/década", "11", tot),
            linha("queimadas", "focos, satélite de referência (AQUA_M-T)", "INPE BDQueimadas", "agregado", "município",
                  "focos/década", "11", ref)]


def spi() -> list[dict]:
    s = pd.read_csv(ARQ["spi"], parse_dates=["mes"])
    s = s[s["fonte"] == "br-dwgd"]
    out = []
    for esc in (3, 6, 12):
        x = s[s["escala_meses"] == esc].set_index("mes")["spi"]
        ano = x.index.year
        ok = x.notna().groupby(ano).sum()
        ok = ok[(ok == 12) & (ok.index <= FIM_TESTE)].index  # descarta 1961 (janela incompleta) e 2025 (regra do lote 91)
        g = pd.DataFrame({"le1": (x <= -1).groupby(ano).sum(), "le15": (x <= -1.5).groupby(ano).sum(),
                          "le2": (x <= -2).groupby(ano).sum(), "min": x.groupby(ano).min()}).loc[ok]
        for col, nome, un in [("le1", "meses em seca moderada ou pior", "meses/década"),
                              ("le15", "meses em seca severa ou pior", "meses/década"),
                              ("le2", "meses em seca extrema", "meses/década"),
                              ("min", "mínimo anual do SPI", "SPI/década")]:
            out.append(linha("seca", f"SPI-{esc}: {nome}", "BR-DWGD v3.2.4 (SPI do projeto)", "agregado", "media_municipal",
                             un, "10", g[col]))
    return out


def so_nomes() -> dict:
    """Lote 87: corrige só a grafia dos nomes de classe do MapBiomas na coluna 'serie' da tabela já gravada,
    sem recalcular tendência; aborta se qualquer outra célula mudaria."""
    bruto = SAIDA.read_text(encoding="utf-8")
    df = pd.read_csv(SAIDA, dtype=str, keep_default_na=False)
    novo = df.copy()
    rx = df["serie"].str.extract(r"^(?P<nome>.*) \((?P<cod>\d+)\)$")
    uso = (df["grupo"] == "uso do solo") & rx["cod"].notna()
    novo.loc[uso, "serie"] = [f"{normalizar(int(c), n)} ({c})" for n, c in zip(rx.loc[uso, "nome"], rx.loc[uso, "cod"])]
    outras = [c for c in df.columns if c != "serie"]
    if not novo[outras].equals(df[outras]) or not novo.loc[~uso, "serie"].equals(df.loc[~uso, "serie"]):
        raise RuntimeError("só a coluna 'serie' das linhas de uso do solo pode mudar; nada gravado")
    trocas = {}
    for a_, b_ in zip(df["serie"], novo["serie"]):
        if a_ != b_:
            trocas[f"{a_} -> {b_}"] = trocas.get(f"{a_} -> {b_}", 0) + 1
    if trocas:
        novo.to_csv(SAIDA, index=False, encoding="utf-8", lineterminator="\r\n" if "\r\n" in bruto else "\n")
        j = SAIDA.with_suffix(".json")
        meta = json.loads(j.read_text(encoding="utf-8"))
        meta["entradas"] = [{"arquivo": str(p.relative_to(RAIZ)), "sha256": sha256(p)} for p in ARQ.values()]
        meta["sha256"] = sha256(SAIDA)
        meta["nomes_normalizados"] = {"rodada": "lote 87", "data_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                      "regra": "scripts/utils/nomes_mapbiomas.py; nenhuma tendência recalculada (só a coluna 'serie')",
                                      "trocas_linhas": trocas}
        j.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("nomes: %s", trocas or "sem troca")
    return trocas


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo-ibge")
    ap.add_argument("--so-nomes", action="store_true", help="só corrige a grafia das classes do MapBiomas, sem recalcular")
    ap.add_argument("--so-regua", action="store_true", help="só refaz as linhas da régua e grava a regra (lote 92)")
    a = ap.parse_args()
    if a.so_regua:
        print(json.dumps(so_regua(), ensure_ascii=False, indent=2, default=str))
        return
    if a.so_nomes:
        print(json.dumps(so_nomes(), ensure_ascii=False, indent=2))
        return
    if not a.codigo_ibge:
        ap.error("--codigo-ibge é obrigatório (exceto com --so-nomes)")
    df = pd.DataFrame(clima() + regua() + mapbiomas() + focos(a.codigo_ibge) + spi())
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    base = {"metodo": "Mann-Kendall com correção de empates e declividade de Sen com IC 95 % (scripts/utils/tendencia.py)",
            "autocorrelacao": "não corrigida (sem pré-branqueamento): o teste supõe anos independentes",
            "veredito": "detectável se p < 0,05; 'detectável, fraca' se p < 0,05 com limite do IC em 0; senão 'não detectável'",
            "codigo_ibge": a.codigo_ibge, "script": "scripts/processamento/tendencias_livro_consolidado.py",
            "data_processamento_utc": agora}
    df.to_csv(SAIDA, index=False, encoding="utf-8")
    SAIDA.with_suffix(".json").write_text(json.dumps({
        **base, "fonte": "derivado de produtos do projeto (BR-DWGD, régua ANA 77150000, MapBiomas C10 v2 e C11 v3, INPE BDQueimadas, SPI)",
        "pontas_descartadas": {"BR-DWGD": "2025", "régua": "1940, 1949 (cobertura < 80 %) e 2026 (em curso; desenhado, fora do teste); 1941 sem registro",
                               "SPI": "1961 (janelas incompletas) e 2025 (lote 91)", "MapBiomas": "nenhuma", "focos": "nenhuma"},
        "regra_periodo": REGRA, "regra_regua": regra_regua(),
        "entradas": [{"arquivo": str(p.relative_to(RAIZ)), "sha256": sha256(p)} for p in ARQ.values()],
        "linhas": len(df), "sha256": sha256(SAIDA)}, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("gravado %s (%d linhas)", SAIDA.relative_to(RAIZ), len(df))

    ch = df[df["grupo"] == "chuva extrema"]
    ch.to_csv(SAIDA_CHUVA, index=False, encoding="utf-8")
    SAIDA_CHUVA.with_suffix(".json").write_text(json.dumps({
        **base, "fonte": "derivado de data/processed/clima_br-dwgd-extremos_1961-2025_anual.csv (BR-DWGD v3.2.4, Xavier et al. 2022, doi 10.1002/joc.7731)",
        "ponta_descartada": "2025", "regra_periodo": REGRA,
        "enquadramento": ("índices de chuva local (célula e média municipal): respondem por alagamento urbano e enxurrada; "
                          "NÃO respondem pela cheia do rio Uruguai, que depende da chuva na bacia de contribuição inteira"),
        "entradas": [{"arquivo": str(ARQ['extremos'].relative_to(RAIZ)), "sha256": sha256(ARQ["extremos"])}],
        "linhas": len(ch), "sha256": sha256(SAIDA_CHUVA)}, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("gravado %s (%d linhas)", SAIDA_CHUVA.relative_to(RAIZ), len(ch))


if __name__ == "__main__":
    try:
        main()
    except Exception as err:
        log.exception("%s", err)
        sys.exit(1)
