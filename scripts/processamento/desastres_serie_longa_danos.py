"""Série longa de desastres do município com danos humanos, reconciliação com o
Atlas de Risco de Inundações da ANA e consolidado por evento — rodada A42.

Entradas (todas em data/raw/, geradas por scripts/download/):
    desastres-danos_s2id_{ini}-{fim}_estadual.csv        S2ID "Danos informados" (UF)
    desastres-serie-historica_s2id_2003-2016_estadual.csv S2ID "Série Histórica" (UF)
    cache_s2id/reconhecimentos_{UF}_{ano}_p0_{data}.csv  reconhecimentos do ano corrente
    atlas_digital/BD_Atlas_*_Consolidado.csv             Atlas Digital (Brasil)
    atos-situacao-anormal_doe-rs_1935-2013_complemento.csv  atos estaduais transcritos
    documentos/atlas-risco-inundacoes-rs_planilha_ana_2025.xlsx  Atlas da ANA (linha do município)
e o consolidado da A41 (data/processed/decretos-tres-niveis_consolidado_2014-2026_evento.csv).

Regras do consolidado (uma linha por evento):
 1. Espinha: cada protocolo do S2ID "Danos informados" é um evento; a data é a
    do protocolo (UF-{letra}-{IBGE}-{COBRADE}-{AAAAMMDD}).
 2. Eventos da A41 (2014-2026) casam com o protocolo do mesmo grupo de
    tipologia (água, seca, vento, biológico) a até 20 dias; o que não casa vira
    evento próprio (covid 2020, dengue 2024, chuvas 09/01/2019, boletins 2026).
 3. Atos estaduais anteriores a 2014 (complemento do DOE) casam com o evento do
    mesmo grupo cuja data esteja a até 60 dias da data do decreto municipal
    citado ou, sem ela, da data do decreto estadual; o mais próximo vence.
 4. Série Histórica (reconhecimentos 2003-2016) casa pelo decreto municipal
    (±30 dias) ou, se o campo traz decreto estadual ou nada, pelo evento do
    mesmo grupo nos 180 dias antes da portaria.
 5. Reconhecimento federal = A41, Série Histórica, status "Reconhecido" no
    S2ID ou reconhecimentos do ano corrente. O status do S2ID para registros em
    papel (letras P, O, R, A) é quase sempre "Registro" e não prova ausência de
    reconhecimento.
 6. A lei estadual de crédito de 1952 entra na tabela, mas não conta como
    declaração em nenhum nível.

Nenhum dado pessoal: o S2ID e o Atlas só trazem contagens por evento.

Uso:
    python scripts/processamento/desastres_serie_longa_danos.py --codigo-ibge 4322400
"""

import argparse
import glob
import json
import logging
import re
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

RAIZ = Path(__file__).resolve().parents[2]
RAW = RAIZ / "data" / "raw"
PROC = RAIZ / "data" / "processed"

DH = ["DH_Mortos", "DH_Feridos", "DH_Enfermos", "DH_Desabrigados", "DH_Desalojados",
      "DH_Desaparecidos", "DH_Outros Afetados"]
DH_NOMES = {c: "dh_" + c[3:].lower().replace(" ", "_") for c in DH}

GRUPOS = {
    "agua": r"inunda|enxurr|enchente|alagam|chuvas? intensas|chuva",
    "seca": r"estiagem|seca",
    "vento": r"vendaval|granizo|tornado|ciclone",
    "bio": r"doen|viral|epidem|covid|dengue|influenza",
}


def grupo(tipo: str) -> str:
    t = (tipo or "").lower()
    for g, rx in GRUPOS.items():
        if re.search(rx, t):
            return g
    return "outro"


TIPOS = [  # ordem importa: o primeiro que casar define o tipo
    ("enxurrada", r"enxurr"), ("inundação", r"inunda|enchente"), ("alagamento", r"alagam"),
    ("chuvas intensas", r"chuvas? intensas|precipita"), ("estiagem", r"estiagem|seca"),
    ("vendaval", r"vendaval"), ("doença infecciosa viral", r"doen|viral|covid|dengue|influenza"),
]


def tipo_canonico(t: str) -> str:
    t = (t or "").lower()
    return next((nome for nome, rx in TIPOS if re.search(rx, t)), t)


def cobrade_fmt(c: str) -> str:
    c = re.sub(r"\D", "", str(c))[:5]
    return ".".join(c) if len(c) == 5 else ""


def mais_recente(padrao: str) -> Path:
    arqs = sorted(glob.glob(str(padrao)))
    if not arqs:
        raise FileNotFoundError(padrao)
    return Path(arqs[-1])


def agora() -> str:
    return datetime.now(timezone.utc).isoformat()


def gravar(df: pd.DataFrame, caminho: Path, meta: dict) -> None:
    df.to_csv(caminho, index=False, encoding="utf-8")
    meta = {**meta, "linhas": len(df), "data_processamento": agora(), "rodada": "A42",
            "script": "scripts/processamento/desastres_serie_longa_danos.py"}
    caminho.with_suffix(".json").write_text(json.dumps(meta, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    log.info("%s (%d linhas)", caminho.relative_to(RAIZ), len(df))


# ---------------------------------------------------------------- S2ID danos
def danos_municipio(cod: str) -> tuple[pd.DataFrame, Path]:
    bruto = mais_recente(RAW / "desastres-danos_s2id_*_estadual.csv")
    d = pd.read_csv(bruto, dtype=str, keep_default_na=False)
    m = d[d["Protocolo"].str.contains(f"-{cod}-", regex=False)].copy()
    m["data_evento"] = pd.to_datetime(m["Protocolo"].str[-8:], format="%Y%m%d", errors="coerce").dt.date
    m["letra_protocolo"] = m["Protocolo"].str.split("-").str[1]
    m["cobrade"] = m["COBRADE"].str.extract(r"^(\d{5})")[0].map(cobrade_fmt)
    m["tipologia"] = m["COBRADE"].str.replace(r"^\d{5}\s*-\s*", "", regex=True)
    for c in DH:
        m[DH_NOMES[c]] = pd.to_numeric(m[c], errors="coerce").fillna(0).astype(int)
    m["dh_desabrigados_desalojados"] = m["dh_desabrigados"] + m["dh_desalojados"]
    m = m.rename(columns={"Protocolo": "protocolo", "Registro": "data_registro", "Status": "status_s2id",
                          "População": "populacao_informada"})
    cols = ["protocolo", "letra_protocolo", "data_evento", "data_registro", "cobrade", "tipologia",
            "status_s2id", "populacao_informada"] + list(DH_NOMES.values()) + ["dh_desabrigados_desalojados"]
    return m[cols].sort_values("data_evento").reset_index(drop=True), bruto


def faixa(n: int) -> str:
    if n <= 0:
        return "sem dano"
    return "1-9" if n < 10 else "10-99" if n < 100 else "100-999" if n < 1000 else ">=1000"


# ------------------------------------------------------------ Atlas Digital
def atlas_digital_municipio(cod: str) -> tuple[pd.DataFrame, Path]:
    arq = mais_recente(RAW / "atlas_digital" / "BD_Atlas_*_Consolidado.csv")
    a = pd.read_csv(arq, sep=";", encoding="latin1", dtype=str, keep_default_na=False)
    a = a[a["Cod_IBGE_Mun"].str.strip() == cod].copy()
    a["data_evento"] = pd.to_datetime(a["Data_Evento"], format="%d/%m/%Y", errors="coerce").dt.date
    num = {"DH_MORTOS": "dh_mortos", "DH_FERIDOS": "dh_feridos", "DH_ENFERMOS": "dh_enfermos",
           "DH_DESABRIGADOS": "dh_desabrigados", "DH_DESALOJADOS": "dh_desalojados",
           "DH_DESAPARECIDOS": "dh_desaparecidos", "DH_OUTROS AFETADOS": "dh_outros_afetados",
           "DH_total_danos_humanos_diretos": "dh_total_diretos"}
    for k, v in num.items():
        a[v] = pd.to_numeric(a[k].str.replace(",", "."), errors="coerce").fillna(0).astype(int)
    a["dh_desabrigados_desalojados"] = a["dh_desabrigados"] + a["dh_desalojados"]
    a = a.rename(columns={"Protocolo_S2iD": "protocolo", "Cod_Cobrade": "cobrade_num",
                          "descricao_tipologia": "tipologia_atlas", "Status": "status_atlas"})
    a["cobrade"] = a["cobrade_num"].map(cobrade_fmt)
    cols = ["protocolo", "data_evento", "cobrade", "tipologia_atlas", "status_atlas"] + list(num.values()) + ["dh_desabrigados_desalojados"]
    return a[cols].sort_values("data_evento").reset_index(drop=True), arq


# ------------------------------------------------------- reconciliação ANA
def resumo_ana(df: pd.DataFrame, ini: int, fim: int) -> dict:
    j = df[df["data_evento"].map(lambda d: ini <= d.year <= fim)]
    hid = j[j["cobrade"].isin(["1.2.1.0.0", "1.2.2.0.0"])]
    dh = hid["dh_desabrigados_desalojados"]
    top = hid.loc[dh.idxmax()] if len(hid) and dh.max() > 0 else None
    return {
        "inundacoes": int((j["cobrade"] == "1.2.1.0.0").sum()),
        "enxurradas": int((j["cobrade"] == "1.2.2.0.0").sum()),
        "eventos_com_dano_humano": int((dh > 0).sum()),
        "faixa_1_9": int(((dh >= 1) & (dh < 10)).sum()),
        "faixa_10_99": int(((dh >= 10) & (dh < 100)).sum()),
        "faixa_100_999": int(((dh >= 100) & (dh < 1000)).sum()),
        "faixa_1000_ou_mais": int((dh >= 1000).sum()),
        "maior_dano_humano": int(dh.max()) if len(dh) else 0,
        "maior_dano_evento": None if top is None else {
            "protocolo": top["protocolo"], "data_evento": str(top["data_evento"]), "cobrade": top["cobrade"],
            "desabrigados": int(top["dh_desabrigados"]), "desalojados": int(top["dh_desalojados"])},
    }


def linha_ana(cod: str) -> tuple[dict, Path]:
    arq = RAW / "documentos" / "atlas-risco-inundacoes-rs_planilha_ana_2025.xlsx"
    x = pd.read_excel(arq, sheet_name="Atlas Inundacoes RS")
    r = x[x["Código"].astype(str) == cod].iloc[0]
    return {
        "inundacoes": int(r["Inundações S2iD"]), "enxurradas": int(r["Enxurradas S2iD"]),
        "eventos_com_dano_humano": int(r["Eventos com dano humano (desabrigado e/ou desalojados)"]),
        "faixa_1_9": int(r["Eventos com dano humano entre 1 e 9"]),
        "faixa_10_99": int(r["Eventos com dano humano entre 10 e 99"]),
        "faixa_100_999": int(r["Eventos com dano humano entre 100 e 999"]),
        "faixa_1000_ou_mais": int(r["Eventos com dano humano igual ou superior a 1000"]),
        "maior_dano_humano": int(r["Maior dano humano registrado"]),
    }, arq


# ------------------------------------------------------- Série Histórica
def serie_municipio(cod: str) -> pd.DataFrame:
    s = pd.read_csv(RAW / "desastres-serie-historica_s2id_2003-2016_estadual.csv", dtype=str, keep_default_na=False)
    s = s[s["codigo_ibge"] == cod].copy()
    s["decreto"] = s["decreto"].str.strip().replace({"-": ""})
    return s.reset_index(drop=True)


def reconhecimentos_ano_corrente(cod: str) -> pd.DataFrame:
    import sys
    sys.path.insert(0, str(RAIZ / "scripts" / "download"))
    import desastres_s2id as rec
    arqs = sorted(glob.glob(str(RAW / "cache_s2id" / "reconhecimentos_*_p0_????-??-??.csv")))
    if not arqs:
        return pd.DataFrame()
    d = rec.ler_csv_s2id(Path(arqs[-1]))
    d = d[d["Código IBGE"] == cod].copy()
    d["arquivo"] = Path(arqs[-1]).name
    return d


# ------------------------------------------------------- consolidado
def d_(s) -> date | None:
    if s is None or (isinstance(s, float) and pd.isna(s)) or str(s).strip() in ("", "nan", "NaT", "<NA>"):
        return None
    s = str(s).strip()[:10]
    for f in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            pass
    return None


def casar(eventos: list[dict], g: str, ref: date, antes: int, depois: int) -> dict | None:
    """Evento do grupo g com data em [ref - antes, ref + depois]; o mais próximo."""
    cand = [e for e in eventos if e["grupo"] == g and e["data_evento"] and
            -antes <= (e["data_evento"] - ref).days <= depois]
    return min(cand, key=lambda e: abs((e["data_evento"] - ref).days)) if cand else None


def novo_evento(data_ev, tipo, origem) -> dict:
    return {"data_evento": data_ev, "tipo_evento": tipo, "grupo": grupo(tipo), "origem_da_linha": origem,
            "protocolo_s2id": None, "status_s2id": None, "cobrade": None,
            "decreto_municipal": [], "ato_estadual": [], "reconhecimento_federal": [],
            "fontes": set(), "evento_a41": False, "conta": True, "observacao": []}


def consolidar(cod: str, danos: pd.DataFrame, serie: pd.DataFrame, rec_atual: pd.DataFrame) -> pd.DataFrame:
    eventos: list[dict] = []
    # 1. espinha S2ID
    for _, r in danos.iterrows():
        e = novo_evento(r["data_evento"], r["tipologia"].lower(), "S2ID danos")
        e.update({"protocolo_s2id": r["protocolo"], "status_s2id": r["status_s2id"], "cobrade": r["cobrade"]})
        for c in list(DH_NOMES.values()) + ["dh_desabrigados_desalojados"]:
            e[c] = int(r[c])
        e["fontes"].add("S2ID danos")
        if r["status_s2id"] == "Reconhecido":
            e["reconhecimento_federal"].append("status 'Reconhecido' no S2ID")
        eventos.append(e)
    espinha = list(eventos)

    # 2. A41
    a41 = pd.read_csv(PROC / "decretos-tres-niveis_consolidado_2014-2026_evento.csv", dtype=str, keep_default_na=False)
    sem_data = a41[a41["data_evento"].eq("")]
    for _, r in a41[a41["data_evento"].ne("")].iterrows():
        dt = d_(r["data_evento"])
        e = casar(espinha, grupo(r["tipo_evento"]), dt, 20, 20) if dt else None
        if e is None:
            e = novo_evento(dt, r["tipo_evento"], "A41")
            eventos.append(e)
        e["evento_a41"] = bool(dt)
        e["tipo_evento_a41"] = r["tipo_evento"]
        e["fontes"].add("A41")
        if r["decreto_municipal"]:
            e["decreto_municipal"].append(r["decreto_municipal"])
        if r["ato_estadual"]:
            e["ato_estadual"].append(r["ato_estadual"])
        if r["reconhecimento_federal"]:
            e["reconhecimento_federal"].append(r["reconhecimento_federal"])
        if r["pessoas_fora_de_casa_max"]:
            e["pessoas_fora_de_casa_boletim"] = r["pessoas_fora_de_casa_max"]
        e["situacao_a41"] = r["situacao"]
        if not dt:
            e["conta"] = False
            e["observacao"].append("decreto municipal sem data real no portal (A41)")

    # 3. DOE antes de 2014
    comp = pd.read_csv(RAW / "atos-situacao-anormal_doe-rs_1935-2013_complemento.csv", dtype=str, keep_default_na=False)
    por_ref: dict[str, dict] = {}
    for _, r in comp.iterrows():
        e = por_ref.get(r["evento_ref"])
        if e is None:
            ref = d_(r["data_decreto_municipal"]) or d_(r["data_decreto_estadual"])
            e = casar(espinha, grupo(r["evento"]), ref, 60, 60)
            if e is None:
                e = novo_evento(ref, r["evento"], "DOE-RS")
                eventos.append(e)
                if r["data_decreto_municipal"]:
                    e["observacao"].append("data = decreto municipal citado pelo Estado")
                else:
                    e["observacao"].append("data = decreto estadual (evento sem protocolo no S2ID)")
            por_ref[r["evento_ref"]] = e
        e["fontes"].add("DOE-RS")
        if r["decreto_municipal"]:
            dm = r["decreto_municipal"] + (f", de {r['data_decreto_municipal']}" if r["data_decreto_municipal"] else "")
            e["decreto_municipal"].append(dm + " (citado pelo Estado)")
        txt = f"Decr. {r['decreto_estadual']}, de {r['data_decreto_estadual']} ({r['tipo_ato']})"
        if r["decreto_estadual"].startswith("Lei"):
            txt = f"{r['decreto_estadual']}, de {r['data_decreto_estadual']} ({r['tipo_ato']})"
            e["so_lei_de_credito"] = True
        e["ato_estadual"].append(txt)

    # 4. Série Histórica
    for _, r in serie.iterrows():
        dec = r["decreto"]
        estadual_no_campo = bool(re.match(r"^\d{2}\.\d{3}", dec))
        ref_dec = d_(r["data_decreto"])
        port = d_(r["data_portaria"]) or d_(r["data_dou"])
        g = grupo(r["desastre"])
        e = None
        if ref_dec and not estadual_no_campo:
            e = casar(espinha, g, ref_dec, 30, 30)
        if e is None and (ref_dec or port):
            e = casar(espinha, g, ref_dec or port, 180 if not ref_dec else 30, 0 if not ref_dec else 30)
        if e is None:
            e = novo_evento(port, r["desastre"].lower(), "S2ID série histórica")
            e["observacao"].append("data = portaria de reconhecimento (sem decreto nem protocolo)")
            eventos.append(e)
        e["fontes"].add("S2ID série histórica")
        e["reconhecimento_federal"].append(
            f"{r['se_ecp']} — Portaria {r['portaria']}" + (f", de {r['data_portaria']}" if r['data_portaria'] else "")
            + (f"; D.O.U. {r['data_dou']}" if r['data_dou'] else "") + " (série histórica)")
        if dec and not estadual_no_campo:
            e["decreto_municipal"].append(f"{dec}" + (f", de {r['data_decreto']}" if r['data_decreto'] else "") + " (série histórica)")

    # 4b. decretos municipais sem data (A41): casa pelo número se outra fonte o cita
    for _, r in sem_data.iterrows():
        num = re.match(r"\d+", r["decreto_municipal"]).group(0)
        alvo = next((e for e in eventos if e["grupo"] == grupo(r["tipo_evento"]) and any(
            re.match(rf"0*{num}/\d{{4}}", x) for x in e["decreto_municipal"])), None)
        if alvo is not None:
            alvo["fontes"].add("A41")
            alvo["decreto_municipal"].append(f"{num} (portal municipal; data pela citação estadual/federal)")
            alvo["observacao"].append(f"decreto {num} sem data no portal resolvido pela citação de outra fonte")
            continue
        e = novo_evento(None, r["tipo_evento"], "A41")
        e["fontes"].add("A41")
        e["decreto_municipal"].append(r["decreto_municipal"])
        e["conta"] = False
        e["observacao"].append("decreto municipal sem data real no portal (A41) e sem citação em outra fonte")
        eventos.append(e)

    # 5. reconhecimentos do ano corrente
    for _, r in rec_atual.iterrows():
        ref = d_(r["Data do Decreto"])
        e = casar(espinha, grupo(r["Desastre"]), ref, 20, 20) if ref else None
        if e is None:
            continue
        e["fontes"].add("S2ID reconhecimentos (atualizado)")
        e["reconhecimento_federal"].append(
            f"{r['SE/ECP']} — Portaria {r['Nº da Portaria']}, de {r['Data da Portaria']}; D.O.U. {r['Data do D.O.U.']} (extrato de {r['arquivo'][-14:-4]})")

    # ------ achatamento
    linhas = []
    for e in eventos:
        lei = e.get("so_lei_de_credito", False)
        if lei:
            e["conta"] = False
            e["observacao"].append("só lei estadual de crédito para vítimas; não é declaração")
        mun = bool(e["decreto_municipal"])
        est = bool(e["ato_estadual"]) and not lei
        fed = bool(e["reconhecimento_federal"])
        reg = e["protocolo_s2id"] is not None
        if not e["conta"]:
            sit = "fora da contagem"
        elif mun or est or fed:
            sit = "+".join(n for n, v in (("municipal", mun), ("estadual", est), ("federal", fed)) if v)
        elif reg:
            sit = "só registro no S2ID (sem reconhecimento)"
        elif e.get("pessoas_fora_de_casa_boletim"):
            sit = "só boletins"
        else:
            sit = "sem ato"
        de = e["data_evento"]
        linhas.append({
            "data_evento": de, "ano": de.year if de else None,
            "tipo_evento": tipo_canonico(e.get("tipo_evento_a41") or e["tipo_evento"]), "grupo": e["grupo"],
            "cobrade": e["cobrade"], "protocolo_s2id": e["protocolo_s2id"], "status_s2id": e["status_s2id"],
            "decreto_municipal": "; ".join(dict.fromkeys(e["decreto_municipal"])) or None,
            "ato_estadual": "; ".join(dict.fromkeys(e["ato_estadual"])) or None,
            "reconhecimento_federal": "; ".join(dict.fromkeys(e["reconhecimento_federal"])) or None,
            **{c: e.get(c) for c in list(DH_NOMES.values()) + ["dh_desabrigados_desalojados"]},
            "pessoas_fora_de_casa_boletim": e.get("pessoas_fora_de_casa_boletim"),
            "nivel_mun": mun, "nivel_est": est, "nivel_fed": fed, "registro_s2id": reg,
            "situacao": sit, "conta": e["conta"], "evento_a41": e["evento_a41"],
            "situacao_a41": e.get("situacao_a41"),
            "fontes": "; ".join(sorted(e["fontes"])), "observacao": "; ".join(e["observacao"]) or None,
        })
    df = pd.DataFrame(linhas)
    for c in list(DH_NOMES.values()) + ["dh_desabrigados_desalojados", "ano"]:
        df[c] = pd.to_numeric(df[c], errors="coerce").astype("Int64")
    df["_o"] = df["data_evento"].map(lambda d: d or date(9999, 1, 1))
    return df.sort_values("_o").drop(columns="_o").reset_index(drop=True)


def contagens(df: pd.DataFrame, filtro) -> dict:
    j = df[filtro & df["conta"]]
    com_ato = j[j["nivel_mun"] | j["nivel_est"] | j["nivel_fed"]]
    return {
        "eventos_com_ato_em_algum_nivel": len(com_ato),
        "eventos_so_registro_s2id": int((j["situacao"] == "só registro no S2ID (sem reconhecimento)").sum()),
        "eventos_so_boletins": int((j["situacao"] == "só boletins").sum()),
        "municipal": int(j["nivel_mun"].sum()), "estadual": int(j["nivel_est"].sum()),
        "federal": int(j["nivel_fed"].sum()), "tres_niveis": int((j["nivel_mun"] & j["nivel_est"] & j["nivel_fed"]).sum()),
        "por_grupo_com_ato": com_ato["grupo"].value_counts().to_dict(),
        "por_tipo_com_ato": com_ato["tipo_evento"].value_counts().to_dict(),
    }


def contagens_a41() -> dict:
    """Contagem como publicada na A41 (sem as informações novas da A42)."""
    a = pd.read_csv(PROC / "decretos-tres-niveis_consolidado_2014-2026_evento.csv", dtype=str, keep_default_na=False)
    a = a[a["no_periodo"].eq("True")]
    for c in ("nivel_mun", "nivel_est", "nivel_fed"):
        a[c] = a[c].eq("True")
    com = a[a["nivel_mun"] | a["nivel_est"] | a["nivel_fed"]]
    return {"eventos_com_ato_em_algum_nivel": len(com), "eventos_so_boletins": int((~(a["nivel_mun"] | a["nivel_est"] | a["nivel_fed"])).sum()),
            "municipal": int(a["nivel_mun"].sum()), "estadual": int(a["nivel_est"].sum()), "federal": int(a["nivel_fed"].sum()),
            "tres_niveis": int((a["nivel_mun"] & a["nivel_est"] & a["nivel_fed"]).sum()),
            "por_tipo_com_ato": com["tipo_evento"].map(tipo_canonico).value_counts().to_dict()}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--codigo-ibge", default="4322400")
    a = ap.parse_args()
    cod = a.codigo_ibge

    danos, bruto = danos_municipio(cod)
    danos["faixa_desabrigados_desalojados"] = danos["dh_desabrigados_desalojados"].map(faixa)
    ini, fim = danos["data_evento"].min().year, danos["data_evento"].max().year
    gravar(danos, PROC / f"desastres-danos_s2id_{ini}-{fim}_municipal.csv", {
        "fonte": "S2ID — Relatório Gerencial - Danos informados", "origem": str(bruto.relative_to(RAIZ)),
        "codigo_ibge": cod,
        "transformacao": "filtro pelo código IBGE dentro do protocolo; data do evento = data do protocolo; DH_ convertidos em inteiro; dh_desabrigados_desalojados = soma (critério do Atlas da ANA)",
        "letra_protocolo": "F = FIDE eletrônico; P, O, R, A = documentos antigos digitalizados (AVADAN, NOPRED etc.; o S2ID não publica a legenda)",
        "status_s2id": "Registro / Reconhecido / Não reconhecido, como no S2ID na data de acesso",
    })

    atlas, arq_atlas = atlas_digital_municipio(cod)
    gravar(atlas, PROC / "desastres-danos_atlas-digital_1991-2025_municipal.csv", {
        "fonte": "Atlas Digital de Desastres no Brasil (Sedec/MIDR, Ceped/UFSC)", "origem": str(arq_atlas.relative_to(RAIZ)),
        "codigo_ibge": cod, "transformacao": "filtro por Cod_IBGE_Mun; números como na base (valores monetários não usados)",
    })

    # reconciliação com o Atlas da ANA (janela 1991-2024, critérios do dicionário da planilha)
    ana, arq_ana = linha_ana(cod)
    s2 = resumo_ana(danos, 1991, 2024)
    ad = resumo_ana(atlas, 1991, 2024)
    longa = resumo_ana(danos, ini, fim)
    linhas = []
    for k in ana:
        linhas.append({"indicador": k, "atlas_ana": ana[k], "s2id_1991_2024": s2[k], "atlas_digital_1991_2024": ad[k],
                       "s2id_serie_inteira": longa[k], "bate_s2id": ana[k] == s2[k], "bate_atlas_digital": ana[k] == ad[k]})
    rec_df = pd.DataFrame(linhas)
    gravar(rec_df, PROC / "desastres-reconciliacao-ana_s2id_1991-2024_municipal.csv", {
        "fonte": "Atlas de Risco de Inundações do RS (ANA, 2025) × S2ID Danos informados × Atlas Digital",
        "origem": [str(arq_ana.relative_to(RAIZ)), str(bruto.relative_to(RAIZ)), str(arq_atlas.relative_to(RAIZ))],
        "criterio": "dicionário da planilha da ANA: inundações (1.2.1.0.0) e enxurradas (1.2.2.0.0) de 1991 a 2024; dano humano = desabrigados + desalojados",
        "maior_dano_s2id": s2["maior_dano_evento"], "maior_dano_atlas_digital": ad["maior_dano_evento"],
        "serie_inteira": f"{ini}-{fim}",
    })

    serie = serie_municipio(cod)
    gravar(serie, PROC / "desastres-serie-historica_s2id_2003-2016_municipal.csv", {
        "fonte": "S2ID — Série Histórica (reconhecimentos 2003-2016)",
        "origem": "data/raw/desastres-serie-historica_s2id_2003-2016_estadual.csv", "codigo_ibge": cod,
        "observacao": "o campo 'decreto' às vezes traz o decreto estadual (2014: 51.621; jul/2015: 52.467/2015)",
    })

    rec_atual = reconhecimentos_ano_corrente(cod)
    cons = consolidar(cod, danos, serie, rec_atual)
    p0 = int(cons.loc[cons["conta"], "ano"].min())
    p1 = int(cons["ano"].max())
    jan_a41 = cons["ano"].between(2014, 2026) & cons["evento_a41"]
    jan_nova_14 = cons["ano"].between(2014, 2026)
    meta = {
        "fonte": "consolidação: S2ID (danos informados, série histórica, reconhecimentos), DOE-RS (A41 e A42), portal municipal e boletins (A41)",
        "transformacao": "ver docstring do script (regras 1 a 6)",
        "codigo_ibge": cod,
        "contagens": {
            "a41_publicada_2014_2026": contagens_a41(),
            "a41_eventos_com_informacao_a42": contagens(cons, jan_a41),
            "a42_2014_2026": contagens(cons, jan_nova_14),
            f"a42_{p0}_{p1}": contagens(cons, cons["ano"].notna()),
            f"a42_{p0}_2013": contagens(cons, cons["ano"].fillna(0).between(p0, 2013)),
        },
        "nota": "não altera nenhuma contagem publicada em painel ou portal",
    }
    gravar(cons, PROC / f"desastres-eventos-consolidado_s2id-doe-portal_{p0}-{p1}_evento.csv", meta)


if __name__ == "__main__":
    main()
