"""Tabela única por evento: decreto municipal × ato estadual (homologação ou
declaração) × reconhecimento federal × pessoas fora de casa — rodada A41.

Entradas (todas já em disco, nada é baixado):
    data/processed/decretos-municipais_portal-municipal_{p}_municipal.csv   (portal da prefeitura)
    data/processed/decretos-homologacao_doe-rs_{p}_municipal.csv            (Diário Oficial do RS)
    data/processed/desastres-registro-completo_s2id_2013-2026_municipal.csv (S2ID, rodada A40)
    data/processed/desabrigados-desalojados_portal-municipal_serie_boletim.csv

Regras
------
1. Declaração municipal = decreto do portal cuja ementa declara situação de
   emergência, calamidade ou anormalidade por desastre COBRADE (inclui epidemia
   viral, que o S2ID também conta). Retificação, consolidação, "mantém" e
   "reitera" não são declaração nova. Emergência setorial (transporte,
   hospital) e financeira ficam fora e são listadas no .json.
2. Declarações municipais do mesmo tipo com até 30 dias entre si = um evento.
3. Casamento com o Estado: número do decreto municipal (+ ano, quando a data do
   portal é confiável); declaração estadual sem número casa por data (até 45
   dias), com qualquer tipo, porque o Estado às vezes classifica o mesmo
   desastre com outro COBRADE (2024: chuvas intensas × inundação).
4. Casamento com o S2ID: número + ano; sem número, tipo e data do decreto (45
   dias) ou do D.O.U. (até 200 dias depois).
5. Data do portal de carga em lote (23/04/2019) não é usada: a data vem do
   Estado ou do S2ID quando casam; senão o evento fica sem data.
6. Pessoas fora de casa: maior total dos boletins de 10 dias antes a 120 dias
   depois da data do evento, só para inundação (os boletins são da cheia do rio
   Uruguai). Boletins que não caem em nenhum evento viram linha própria
   ("só boletins"), agrupados quando há menos de 15 dias entre eles.

Não altera nenhum produto publicado. Gera:
    data/processed/decretos-tres-niveis_consolidado_{p}_evento.csv (+ .json)
"""

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
P = RAIZ / "data" / "processed"

GRUPO_COBRADE = {"1.2.1.0.0": "inundação", "1.2.2.0.0": "enxurrada", "1.2.3.0.0": "alagamento",
                 "1.3.2.1.3": "granizo", "1.3.2.1.4": "chuvas intensas", "1.3.2.1.5": "vendaval",
                 "1.4.1.1.0": "estiagem", "1.4.1.2.0": "seca", "1.5.1.1.0": "doença infecciosa viral"}
TIPO_S2ID = {"INUNDAÇÕES": "inundação", "ENXURRADAS": "enxurrada", "ESTIAGEM": "estiagem",
             "TEMPESTADE LOCAL/CONVECTIVA - CHUVAS INTENSAS": "chuvas intensas",
             "TEMPESTADE LOCAL/CONVECTIVA - VENDAVAL": "vendaval", "DOENÇAS INFECCIOSAS VIRAIS": "doença infecciosa viral"}
EVENTO_TEXTO = [("inundação", r"inunda|enchente|cheia"), ("enxurrada", r"enxurrada"), ("alagamento", r"alagamento"),
                ("chuvas intensas", r"chuvas?\s+intensas"), ("vendaval", r"vendaval"), ("granizo", r"granizo"),
                ("estiagem", r"estiagem"), ("seca", r"\bseca\b"),
                ("doença infecciosa viral", r"covid|coronav|v[íi]rus|doen[çc]as?\s+infec|dengue|epidemi")]
NAO_DECLARA = r"^\s*(?:retifica|consolida|mant[ée]m|reitera|revoga|prorroga|ratifica)"
SETORIAL = r"transporte|setor hospitalar|financeira"
CHEIA = ("inundação",)  # os boletins tratam da cheia do rio Uruguai


def numero(s) -> str | None:
    """'Decreto 751-2025' → '751'; '012/2019' → '12'; '55.799' → '55799'."""
    if s is None or (isinstance(s, float) and pd.isna(s)):
        return None
    m = re.search(r"(\d[\d.]*)", str(s))
    return str(int(m.group(1).replace(".", ""))) if m else None


def tipo_por_texto(s) -> str | None:
    for nome, rx in EVENTO_TEXTO:
        if re.search(rx, str(s or ""), re.I):
            return nome
    return None


def carregar(periodo: str):
    mun = pd.read_csv(P / f"decretos-municipais_portal-municipal_{periodo}_municipal.csv", dtype=str)
    mun["tipo"] = mun["ementa"].map(tipo_por_texto)
    decl = mun["declaracao_situacao_anormal"].eq("True") & ~mun["ementa"].str.contains(NAO_DECLARA, case=False, na=False)
    setorial = mun["ementa"].str.contains(SETORIAL, case=False, na=False)
    fora = mun[decl & (mun["tipo"].isna() | setorial)]
    mun = mun[decl & mun["tipo"].notna() & ~setorial].copy()
    mun["num"] = mun["numero"].map(numero)
    mun["data"] = pd.to_datetime(mun["data"])
    mun["suspeita"] = mun["data_portal_suspeita"].eq("True")

    est = pd.read_csv(P / f"decretos-homologacao_doe-rs_{periodo}_municipal.csv", dtype=str)
    est["tipo"] = est["cobrade"].map(GRUPO_COBRADE).fillna(est["evento"].map(tipo_por_texto))
    est["num"] = est["decreto_municipal"].map(numero)
    est["data_mun"] = pd.to_datetime(est["data_decreto_municipal"], errors="coerce")
    est["data_pub"] = pd.to_datetime(est["data_publicacao"])
    est["declaracao"] = est["tipo_ato"].str.startswith("declaração", na=False)

    fed = pd.read_csv(P / "desastres-registro-completo_s2id_2013-2026_municipal.csv", dtype=str)
    fed["tipo"] = fed["Desastre"].map(TIPO_S2ID)
    fed["num"] = fed["Nº do Decreto"].map(numero)
    fed["data_dec"] = pd.to_datetime(fed["Data do Decreto"], errors="coerce")
    fed["data_dou"] = pd.to_datetime(fed["Data do D.O.U."], dayfirst=True)

    bol = pd.read_csv(P / "desabrigados-desalojados_portal-municipal_serie_boletim.csv", parse_dates=["data_referencia"])
    return mun, fora, est, fed, bol


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--periodo", default="2014-2026")
    ap.add_argument("--janela-dias", type=int, default=45)
    a = ap.parse_args()
    ini, fim = map(int, a.periodo.split("-"))
    mun, fora, est, fed, bol = carregar(a.periodo)
    jan = pd.Timedelta(days=a.janela_dias)
    usados_est, usados_fed = set(), set()

    # 1) agrupa declarações municipais (mesmo tipo, até 30 dias) — datas suspeitas ficam sozinhas
    grupos, atual = [], None
    for _, m in mun.sort_values(["data", "num"]).iterrows():
        if (atual is not None and not m["suspeita"] and not atual[-1]["suspeita"] and m["tipo"] == atual[-1]["tipo"]
                and (m["data"] - atual[-1]["data"]).days <= 30):
            atual.append(m)
        else:
            atual = [m]
            grupos.append(atual)

    def estaduais_por_numero(nums, tipo, ano):
        c = est[~est.index.isin(usados_est) & est["num"].isin(nums)]
        if ano is not None:
            c = c[c["data_mun"].dt.year.eq(ano)]
        return c[c["tipo"].eq(tipo)] if len(c[c["tipo"].eq(tipo)]) else c

    def declaracoes_por_data(d):
        return est[~est.index.isin(usados_est) & est["declaracao"] & est["num"].isna()
                   & (est["data_pub"] - d).abs().le(jan)]

    def federal(nums, tipo, d):
        cand = fed[~fed.index.isin(usados_fed) & fed["tipo"].eq(tipo)]
        if d is not None:
            c = cand[cand["num"].isin(nums) & cand["data_dec"].dt.year.eq(d.year)]
            if len(c):
                return c.index[0], "número e ano"
            c = cand[(cand["data_dec"] - d).abs().le(jan)]
            if len(c):
                return c.index[0], "tipo e data do decreto"
            c = cand[cand["data_dec"].isna() & (cand["data_dou"] - d).between(pd.Timedelta(0), pd.Timedelta(days=200))]
            if len(c):
                return c.index[0], "tipo e data do D.O.U."
        else:
            c = cand[cand["num"].isin(nums)]
            if len(c):
                return c.index[0], "número (data do portal suspeita)"
        return None, None

    eventos = []
    for g in grupos:
        nums = [m["num"] for m in g]
        tipo = g[0]["tipo"]
        confiavel = not g[0]["suspeita"]
        d = g[0]["data"] if confiavel else None
        casos = []
        e_idx = list(estaduais_por_numero(nums, tipo, d.year if d is not None else None).index)
        if e_idx:
            casos.append("estadual: número" + (" e ano" if d is not None else " (data do portal suspeita)"))
            if d is None:
                d = est.loc[e_idx[0], "data_mun"]
        f_idx, cf = federal(nums, tipo, d)
        if f_idx is not None:
            casos.append(f"federal: {cf}")
            if d is None:
                d = fed.loc[f_idx, "data_dec"] if pd.notna(fed.loc[f_idx, "data_dec"]) else None
        if d is not None:
            extra = list(declaracoes_por_data(d).index)
            if extra:
                casos.append("estadual: declaração por data")
                e_idx += extra
        usados_est.update(e_idx)
        if f_idx is not None:
            usados_fed.add(f_idx)
        eventos.append({"mun": g, "est": e_idx, "fed": f_idx, "data": d, "tipo": tipo, "casamento": "; ".join(casos)})

    # 2) atos estaduais que sobraram (sem decreto no portal); declarações próximas se juntam
    for ie, e in est[~est.index.isin(usados_est)].sort_values("data_pub").iterrows():
        if ie in usados_est:
            continue
        d = e["data_mun"] if pd.notna(e["data_mun"]) else e["data_pub"]
        e_idx = [ie] + [j for j in declaracoes_por_data(e["data_pub"]).index if j != ie]
        usados_est.update(e_idx)
        f_idx, cf = federal([e["num"]] if e["num"] else [], e["tipo"], d)
        if f_idx is not None:
            usados_fed.add(f_idx)
        eventos.append({"mun": [], "est": e_idx, "fed": f_idx, "data": d, "tipo": e["tipo"],
                        "casamento": f"federal: {cf}" if cf else ""})

    # 3) reconhecimentos federais que sobraram
    for ifd, f in fed[~fed.index.isin(usados_fed)].iterrows():
        d = f["data_dec"] if pd.notna(f["data_dec"]) else f["data_dou"]
        eventos.append({"mun": [], "est": [], "fed": ifd, "data": d, "tipo": f["tipo"], "casamento": ""})

    # 4) boletins fora de qualquer evento de inundação: evento "só boletins"
    datas_inund = [ev["data"] for ev in eventos if ev["tipo"] in CHEIA and ev["data"] is not None and pd.notna(ev["data"])]
    soltos = bol.dropna(subset=["fora_de_casa"])
    soltos = soltos[[not any(d - pd.Timedelta(days=10) <= x <= d + pd.Timedelta(days=120) for d in datas_inund)
                     for x in soltos["data_referencia"]]].sort_values("data_referencia")
    grupo_b = (soltos["data_referencia"].diff().dt.days.fillna(999) > 15).cumsum()
    for _, gb in soltos.groupby(grupo_b):
        eventos.append({"mun": [], "est": [], "fed": None, "data": gb["data_referencia"].min(), "tipo": "inundação",
                        "casamento": "só boletins da Defesa Civil", "boletins": gb})

    linhas = []
    for ev in eventos:
        g, E, d = ev["mun"], est.loc[ev["est"]] if ev["est"] else None, ev["data"]
        f = fed.loc[ev["fed"]] if ev["fed"] is not None else None
        pico, nb = None, 0
        if ev.get("boletins") is not None or (d is not None and pd.notna(d) and ev["tipo"] in CHEIA):
            if ev.get("boletins") is not None:
                b = ev["boletins"]
            else:
                b = bol[(bol["data_referencia"] >= d - pd.Timedelta(days=10)) & (bol["data_referencia"] <= d + pd.Timedelta(days=120))]
                b = b.dropna(subset=["fora_de_casa"])
            nb = len(b)
            if nb:
                pico = b.loc[b["fora_de_casa"].idxmax()]
        dec_mun = [f"{m['numero']} ({'data do portal suspeita' if m['suspeita'] else m['data'].date().isoformat()})" for m in g]
        if not dec_mun and E is not None:
            dec_mun = [f"{x} (citado pelo Estado)" for x in E["decreto_municipal"].dropna()]
        if not dec_mun and f is not None and pd.notna(f["Nº do Decreto"]) and ev["tipo"] != "doença infecciosa viral":
            dec_mun = [f"{f['Nº do Decreto']} (citado pelo S2ID)"]
        linhas.append({
            "data_evento": d.date().isoformat() if d is not None and pd.notna(d) else None,
            "tipo_evento": ev["tipo"],
            "decreto_municipal": "; ".join(dec_mun) or None,
            "decreto_municipal_no_portal": bool(g),
            "ato_estadual": "; ".join(f"Decreto {r['decreto_estadual']}, de {r['data_decreto_estadual']} ({r['tipo_ato']})"
                                      for _, r in E.iterrows()) if E is not None else None,
            "ato_estadual_tipo": ("homologação" if E is not None and (E["tipo_ato"] == "homologação").any() else
                                  "só declaração estadual" if E is not None else None),
            "ato_estadual_processo": "; ".join(E["processo"].dropna()) if E is not None else None,
            "ato_estadual_cobrade": "; ".join(sorted(set(E["cobrade"].dropna()))) if E is not None else None,
            "ato_estadual_extracao": "; ".join(sorted(set(E["extracao"].dropna()))) if E is not None else None,
            "reconhecimento_federal": (None if f is None else
                                       f"{f['SE/ECP']} — Portaria {f['Nº da Portaria']}, D.O.U. {f['Data do D.O.U.']}" if pd.notna(f["Nº da Portaria"])
                                       else f"{f['SE/ECP']} — D.O.U. {f['Data do D.O.U.']} (sem portaria no arquivo)"),
            "reconhecimento_processo": f["Processo"] if f is not None else None,
            "pessoas_fora_de_casa_max": int(pico["fora_de_casa"]) if pico is not None else None,
            "pessoas_fora_de_casa_data": pico["data_referencia"].date().isoformat() if pico is not None else None,
            "boletins_no_evento": nb,
            "casamento": ev["casamento"],
        })
    df = pd.DataFrame(linhas)
    df["nivel_mun"] = df["decreto_municipal"].notna()
    df["nivel_est"] = df["ato_estadual"].notna()
    df["nivel_fed"] = df["reconhecimento_federal"].notna()

    def situacao(r):
        if r.nivel_mun and r.nivel_est and r.nivel_fed:
            return "três níveis"
        if r.nivel_est and not r.nivel_fed:
            return "estadual sem reconhecimento federal"
        if r.nivel_mun and not r.nivel_est and not r.nivel_fed:
            return "municipal sem ato estadual nem federal"
        if r.nivel_fed and not r.nivel_est:
            return "federal sem ato estadual achado"
        if not (r.nivel_mun or r.nivel_est or r.nivel_fed) and r.pessoas_fora_de_casa_max == r.pessoas_fora_de_casa_max:
            return "só boletins (nenhum decreto achado)"
        return "outro"
    df["situacao"] = df.apply(situacao, axis=1)
    df["ano"] = pd.to_datetime(df["data_evento"]).dt.year
    df["no_periodo"] = df["ano"].between(ini, fim)
    df = df.sort_values(["data_evento"], na_position="last").reset_index(drop=True)

    out = P / f"decretos-tres-niveis_consolidado_{a.periodo}_evento.csv"
    df.to_csv(out, index=False, encoding="utf-8")
    nper = df[df["no_periodo"]]
    decl_mun = mun[~mun["suspeita"] & mun["data"].dt.year.between(ini, fim)]
    resumo = {
        "eventos_com_data_no_periodo": int(len(nper)),
        "eventos_sem_data": int(df["data_evento"].isna().sum()),
        "eventos_com_declaracao_municipal": int(nper["nivel_mun"].sum()),
        "eventos_com_ato_estadual": int(nper["nivel_est"].sum()),
        "eventos_com_homologacao_estadual": int(nper["ato_estadual_tipo"].eq("homologação").sum()),
        "eventos_com_reconhecimento_federal": int(nper["nivel_fed"].sum()),
        "declaracoes_municipais_no_portal_com_data_confiavel": int(len(decl_mun)),
        "atos_estaduais_no_periodo": int(est["data_pub"].dt.year.between(ini, fim).sum()),
        "reconhecimentos_federais": int(len(fed)),
        "contagem_atual_publicada": 17,
        "por_situacao": nper["situacao"].value_counts().to_dict(),
    }
    out.with_suffix(".json").write_text(json.dumps({
        "fonte": "consolidação: portal municipal (decretos), DOE-RS (homologações e declarações), S2ID (reconhecimentos) e boletins da Defesa Civil",
        "origem": [f"data/processed/decretos-municipais_portal-municipal_{a.periodo}_municipal.csv",
                   f"data/processed/decretos-homologacao_doe-rs_{a.periodo}_municipal.csv",
                   "data/processed/desastres-registro-completo_s2id_2013-2026_municipal.csv",
                   "data/processed/desabrigados-desalojados_portal-municipal_serie_boletim.csv"],
        "script": "scripts/processamento/decretos_tres_niveis.py",
        "transformacao": "ver docstring do script (regras 1 a 6); coluna 'casamento' diz a regra usada em cada linha",
        "excluidos_da_contagem": [{"numero": r["numero"], "data_portal": r["data"], "ementa": r["ementa"]} for _, r in fora.iterrows()],
        "resumo": resumo, "rodada": "A41", "data_processamento": datetime.now(timezone.utc).isoformat(),
    }, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print(json.dumps(resumo, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
