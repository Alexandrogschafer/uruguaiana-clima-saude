"""
Compara os 121 municípios do anexo da Portaria 1.189/GM/MS/2006 (SIS-Fronteiras) com os
municípios da linha de fronteira (lindeiros) em três listas oficiais de safras diferentes
(lote 147). Só compara: não decide nada sobre o texto do livro.

Entradas (geradas por scripts/download/fronteira_sis-fronteiras_linha.py):
  data/processed/sis-fronteiras-municipios_ms-prt1189_2006_municipal.csv  (anexo, código de 6 dígitos)
  data/raw/fronteira/municipios-faixa-fronteira_mi-via-cnpq_2007.pdf      (Ministério da Integração; pop. 2007)
  data/raw/fronteira/municipios-faixa-fronteira_ibge_2018.xls             (IBGE 2018, ENC_LIN_FRONT)
  data/raw/fronteira/municipios-faixa-fronteira-cidades-gemeas_ibge_2024.xls (IBGE 2024, TOCA_LIM)

Chave: os 6 primeiros dígitos do código IBGE. O anexo traz o código SEM o dígito
verificador (Uruguaiana = 432240; IBGE = 4322400); os códigos de 7 dígitos são truncados.
Nunca se compara por nome (homônimos entre UFs; grafias divergem). Depois de truncar, a
unicidade da chave é conferida em cada lista.

Áreas operacionais do IBGE: as listas do IBGE trazem 4300001 (Lagoa Mirim) e 4300002 (Lagoa
dos Patos), que não são municípios e colidem na chave de 6 dígitos (430000). Saem da
comparação de municípios e entram no produto em linha própria, com o código de 7 dígitos e a
situação "área operacional"; a Lagoa Mirim é contada pelo IBGE entre os que tocam o limite.

Lindeiro, em cada lista:
  - MI (2007): classificação "linha de fronteira" OU "cidade-gêmea" (a lista do MI põe as
    cidades-gêmeas numa categoria à parte; a cidade-gêmea é sede seccionada pela linha);
    o script confere que toda cidade-gêmea do MI toca o limite na lista do IBGE 2024;
  - IBGE 2018: ENC_LIN_FRONT = "SIM";
  - IBGE 2024: TOCA_LIM = "SIM".

Arco (Programa de Desenvolvimento da Faixa de Fronteira; Cerroni e Carmo, 2015), pela UF:
  Norte = AP, PA, RR, AM, AC; Central = RO, MT, MS; Sul = PR, SC, RS.

Saída:
  data/processed/sis-fronteiras-x-linha-de-fronteira_comparacao_2006-2024_municipal.csv (+ .json)
  — uma linha por código que aparece no anexo OU em alguma das três listas de lindeiros.

Uso:
    python scripts/processamento/fronteira_sis-fronteiras_x_linha.py
"""

from __future__ import annotations

import csv
import json
import logging
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "utils"))
import conferencia  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("fronteira_sis_fronteiras_x_linha")

BRUTO = RAIZ / "data" / "raw" / "fronteira"
ANEXO = RAIZ / "data" / "processed" / "sis-fronteiras-municipios_ms-prt1189_2006_municipal.csv"
MI = BRUTO / "municipios-faixa-fronteira_mi-via-cnpq_2007.pdf"
IBGE18 = BRUTO / "municipios-faixa-fronteira_ibge_2018.xls"
IBGE24 = BRUTO / "municipios-faixa-fronteira-cidades-gemeas_ibge_2024.xls"
SAIDA = RAIZ / "data" / "processed" / "sis-fronteiras-x-linha-de-fronteira_comparacao_2006-2024_municipal.csv"

ARCO = {**dict.fromkeys(["AP", "PA", "RR", "AM", "AC"], "Norte"),
        **dict.fromkeys(["RO", "MT", "MS"], "Central"),
        **dict.fromkeys(["PR", "SC", "RS"], "Sul")}
AREAS_OPERACIONAIS = {"4300001", "4300002"}  # Lagoa Mirim, Lagoa dos Patos (IBGE): não são municípios
COLUNAS = ["codigo_ibge_6", "codigo_ibge_7", "uf", "arco", "municipio", "no_anexo_prt1189_2006",
           "classe_mi_2007", "lindeiro_mi_2007", "lindeiro_ibge_2018", "lindeiro_ibge_2024", "situacao"]


def agora() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def unico(chaves: list[str], nome: str) -> set[str]:
    rep = [k for k, n in Counter(chaves).items() if n > 1]
    if rep:
        raise ValueError(f"{nome}: chave de 6 dígitos repetida depois de truncar: {rep}")
    return set(chaves)


def ler_mi() -> dict[str, dict]:
    """PDF do MI (via CNPq) -> {cod6: {...}}; linha que tem código e não casa faz parar."""
    txt = subprocess.run(["pdftotext", "-layout", str(MI), "-"], capture_output=True, text=True, check=True).stdout
    pad = re.compile(r"\s*(.+?)\s+([A-Z]{2})\s+(\d{7})\s+(faixa de fronteira|linha de fronteira|cidade-gêmea)"
                     r"\s+([\d.]+)\s*$", re.IGNORECASE)
    out, chaves = {}, []
    for ln in txt.splitlines():
        m = pad.match(ln)
        if not m:
            if re.search(r"\d{7}", ln):
                raise ValueError(f"linha do MI não reconhecida: {ln!r}")
            continue
        nome, uf, c7, classe, _pop = m.groups()
        classe = classe.lower()
        chaves.append(c7[:6])
        out[c7[:6]] = {"codigo_ibge_7": c7, "uf": uf, "municipio": nome, "classe": classe}
    unico(chaves, "MI")
    log.info("MI/CNPq: %d municípios da faixa; classes %s", len(out), dict(Counter(v["classe"] for v in out.values())))
    return out


def ler_ibge18() -> pd.DataFrame:
    d = pd.read_excel(IBGE18, sheet_name="Mun_Faixa_Linha_Fronteira", dtype=str)
    d = d[d["CD_GCMUN"].fillna("").str.fullmatch(r"\d{7}")].copy()  # tira o dicionário colado embaixo
    d["area_operacional"] = d["CD_GCMUN"].isin(AREAS_OPERACIONAIS)
    ops = d[d["area_operacional"]]
    d = d[~d["area_operacional"]].copy()
    d["cod6"] = d["CD_GCMUN"].str[:6]
    unico(list(d["cod6"]), "IBGE 2018")
    d["lindeiro"] = d["ENC_LIN_FRONT"].str.strip().str.upper().eq("SIM")
    ops = {r["CD_GCMUN"]: (r["NM_MUN"], str(r["ENC_LIN_FRONT"]).strip().upper() == "SIM") for _, r in ops.iterrows()}
    return d, ops


def ler_ibge24() -> pd.DataFrame:
    d = pd.read_excel(IBGE24, sheet_name=0, dtype=str)
    d = d[d["CD_MUN"].fillna("").str.fullmatch(r"\d{7}")].copy()
    ops = d[d["CD_MUN"].isin(AREAS_OPERACIONAIS)]
    d = d[~d["CD_MUN"].isin(AREAS_OPERACIONAIS)].copy()
    d["cod6"] = d["CD_MUN"].str[:6]
    unico(list(d["cod6"]), "IBGE 2024")
    d["lindeiro"] = d["TOCA_LIM"].str.strip().str.upper().eq("SIM")
    ops = {r["CD_MUN"]: (r["NM_MUN"], str(r["TOCA_LIM"]).strip().upper() == "SIM") for _, r in ops.iterrows()}
    return d, ops


def main() -> None:
    anexo = pd.read_csv(ANEXO, dtype=str)
    a6 = unico(list(anexo["codigo_ibge_6"]), "anexo")
    mi = ler_mi()
    (i18, ops18), (i24, ops24) = ler_ibge18(), ler_ibge24()
    if any(c in AREAS_OPERACIONAIS for c in (v["codigo_ibge_7"] for v in mi.values())):
        raise ValueError("área operacional na lista do MI: rever o tratamento")

    lin_mi = {k for k, v in mi.items() if v["classe"] in ("linha de fronteira", "cidade-gêmea")}
    lin18 = set(i18.loc[i18["lindeiro"], "cod6"])
    lin24 = set(i24.loc[i24["lindeiro"], "cod6"])
    faixa18, faixa24 = set(i18["cod6"]), set(i24["cod6"])
    gem_mi = {k for k, v in mi.items() if v["classe"] == "cidade-gêmea"}
    if not gem_mi <= lin24:
        log.warning("cidade-gêmea do MI que NÃO toca o limite no IBGE 2024: %s", sorted(gem_mi - lin24))

    # nomes/UF/código de 7 dígitos para leitura: IBGE 2024, senão MI, senão anexo
    n24 = i24.set_index("cod6")
    n18 = i18.set_index("cod6")
    an = anexo.set_index("codigo_ibge_6")

    def info(k: str) -> tuple[str, str, str]:
        if k in n24.index:
            r = n24.loc[k]
            return r["CD_MUN"], r["SIGLA_UF"], r["NM_MUN"]
        if k in mi:
            return mi[k]["codigo_ibge_7"], mi[k]["uf"], mi[k]["municipio"]
        if k in n18.index:
            r = n18.loc[k]
            return r["CD_GCMUN"], r["CD_UF_SIG"], str(r["NM_MUN"]).title()
        return "", an.loc[k, "uf"], an.loc[k, "municipio_no_ato"]

    def lido(k: str, conj: set[str], universo: set[str]) -> str:
        return "sim" if k in conj else ("não" if k in universo else "fora da lista")

    linhas = []
    for k in sorted(a6 | lin_mi | lin18 | lin24):
        c7, uf, nome = info(k)
        r = {"codigo_ibge_6": k, "codigo_ibge_7": c7, "uf": uf, "arco": ARCO[uf], "municipio": nome,
             "no_anexo_prt1189_2006": "sim" if k in a6 else "não",
             "classe_mi_2007": mi[k]["classe"] if k in mi else "fora da lista",
             "lindeiro_mi_2007": lido(k, lin_mi, set(mi)),
             "lindeiro_ibge_2018": lido(k, lin18, faixa18),
             "lindeiro_ibge_2024": lido(k, lin24, faixa24)}
        todos = k in lin_mi and k in lin18 and k in lin24
        nenhum = k not in lin_mi and k not in lin18 and k not in lin24
        if k in a6:
            r["situacao"] = ("coincide (anexo e as três listas de lindeiros)" if todos else
                             "só no anexo (não é lindeiro em nenhuma lista)" if nenhum else
                             "no anexo; lindeiro em parte das listas")
        else:
            r["situacao"] = ("lindeiro nas três listas e fora do anexo" if todos else
                             "lindeiro em parte das listas e fora do anexo")
        linhas.append(r)
    for c7 in sorted(set(ops18) | set(ops24)):
        nome = ops24.get(c7, ops18.get(c7))[0]
        s = lambda ops: ("sim" if ops[c7][1] else "não") if c7 in ops else "fora da lista"  # noqa: E731
        linhas.append({"codigo_ibge_6": "", "codigo_ibge_7": c7, "uf": "RS", "arco": "Sul", "municipio": nome,
                       "no_anexo_prt1189_2006": "não", "classe_mi_2007": "fora da lista",
                       "lindeiro_mi_2007": "fora da lista", "lindeiro_ibge_2018": s(ops18),
                       "lindeiro_ibge_2024": s(ops24),
                       "situacao": "área operacional do IBGE (lagoa), não é município; fora da comparação"})

    # resumo para o .json e o log
    def contagem(conj: set[str]) -> dict:
        return {"total": len(conj), "por_uf": dict(sorted(Counter(info(k)[1] for k in conj).items())),
                "por_arco": dict(Counter(ARCO[info(k)[1]] for k in conj))}

    resumo = {
        "anexo": contagem(a6), "lindeiros_mi_2007": contagem(lin_mi),
        "lindeiros_ibge_2018": contagem(lin18), "lindeiros_ibge_2024": contagem(lin24),
        "anexo_e_mi": len(a6 & lin_mi), "so_anexo_vs_mi": sorted(a6 - lin_mi), "so_mi_vs_anexo": sorted(lin_mi - a6),
        "anexo_e_ibge2018": len(a6 & lin18), "so_anexo_vs_ibge2018": sorted(a6 - lin18), "so_ibge2018_vs_anexo": sorted(lin18 - a6),
        "anexo_e_ibge2024": len(a6 & lin24), "so_anexo_vs_ibge2024": sorted(a6 - lin24), "so_ibge2024_vs_anexo": sorted(lin24 - a6),
        "mi_vs_ibge2024_so_mi": sorted(lin_mi - lin24), "mi_vs_ibge2024_so_ibge": sorted(lin24 - lin_mi),
        "ibge2018_vs_ibge2024_diferencas": sorted(lin18 ^ lin24),
        "cidades_gemeas_mi_fora_do_ibge2024": sorted(gem_mi - lin24),
        "areas_operacionais_ibge_que_tocam_o_limite": {
            "2018": sorted(c for c, (_, s) in ops18.items() if s), "2024": sorted(c for c, (_, s) in ops24.items() if s)},
        "nota_contagem_ibge": ("as contagens de lindeiros do IBGE acima excluem as áreas operacionais; o IBGE, "
                               "na própria planilha, chega a 121 com a Lagoa Mirim (4300001)"),
    }
    for k, v in resumo.items():
        log.info("%s: %s", k, v)

    def escrever(tmp: Path) -> None:
        with tmp.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=COLUNAS, lineterminator="\n")
            w.writeheader()
            w.writerows(linhas)

    jsons = {p.name: json.loads(p.with_suffix(".json").read_text(encoding="utf-8")) for p in (MI, IBGE18, IBGE24)}
    meta = {
        "produto": SAIDA.name,
        "fonte": [
            "Ministério da Saúde — Portaria nº 1.189/GM/2006, anexos II e III (via " + ANEXO.name + ")",
            *(f"{j['fonte']} — {j['titulo']} ({j['url']}; acesso {j['data_acesso']}; sha256 {j['sha256']})"
              for j in jsons.values()),
        ],
        "data_processamento": agora(),
        "script": "scripts/processamento/fronteira_sis-fronteiras_x_linha.py",
        "transformacao": ("códigos de 7 dígitos truncados para os 6 primeiros (sem o dígito verificador), para casar com "
                          "o anexo; unicidade da chave conferida em cada lista; nenhuma comparação por nome; lindeiro "
                          "MI = 'linha de fronteira' ou 'cidade-gêmea'; arco atribuído pela UF"),
        "colunas": {
            "codigo_ibge_6": "chave de comparação (6 primeiros dígitos do código IBGE)",
            "codigo_ibge_7": "código de 7 dígitos (IBGE 2024; se ausente, MI; se ausente, IBGE 2018; vazio se em nenhuma)",
            "uf": "sigla da UF", "arco": "arco do PDFF pela UF (Norte, Central, Sul)",
            "municipio": "nome para leitura (IBGE 2024 > MI > IBGE 2018 > anexo); não é chave",
            "no_anexo_prt1189_2006": "sim/não: está nos anexos II ou III da Portaria 1.189/2006",
            "classe_mi_2007": "classificação na lista do Ministério da Integração (ou 'fora da lista')",
            "lindeiro_mi_2007": "sim/não/fora da lista",
            "lindeiro_ibge_2018": "ENC_LIN_FRONT = SIM (sim/não/fora da lista)",
            "lindeiro_ibge_2024": "TOCA_LIM = SIM (sim/não/fora da lista)",
            "situacao": "leitura da linha (coincide, só no anexo, fora do anexo)",
        },
        "resumo": resumo,
        "limites": ["a lista do MI não traz data de referência própria; a população é de 2007 e o PDF do CNPq é de 2010",
                    "nenhuma lista de lindeiros datada de 2005–2006 foi localizada em fonte oficial",
                    ("a lista do MI troca os códigos de Quaraí (dá 4315313) e Quatro Irmãos (dá 4315305); pelo IBGE, "
                     "Quaraí = 4315305. O produto segue o código, como publicado, e por isso mostra Quaraí 'não "
                     "lindeiro' e Quatro Irmãos 'cidade-gêmea' no MI; corrigida a troca, MI = IBGE 2018 = IBGE 2024 "
                     "(120 municípios). A troca não é corrigida aqui para não esconder o erro da fonte.")],
    }
    conferencia.gravar_produto(SAIDA, escrever, meta)
    log.info("gravado %s (%d linhas)", SAIDA.relative_to(RAIZ), len(linhas))


if __name__ == "__main__":
    main()
