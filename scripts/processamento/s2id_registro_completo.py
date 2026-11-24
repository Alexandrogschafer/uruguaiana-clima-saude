"""Verificação do registro completo do S2ID para um município (rodada A40).

Confere se a contagem de reconhecimentos federais usada nos produtos está
completa, olhando o arquivo bruto estadual inteiro, sem filtro de ano. Não
baixa nada: lê só o bruto já existente e, para saber o período de cada
consulta e os totais declarados pela fonte, os exports de
data/raw/cache_s2id/ (os mesmos de onde o bruto foi montado).

Gera, em data/processed/ (cada um com .json irmão):
    desastres-registro-completo_s2id_{periodo}_municipal.csv
        todos os registros do município, com a marca de dentro/fora da janela
    desastres-contagem-comparada_s2id_{periodo}_municipal.csv
        contagem por ano e por tipo (SE/ECP): janela usada hoje × arquivo inteiro

Não altera nenhum produto, painel ou portal. A regra de ano é a mesma de
scripts/paineis/dados_riscos.py: ano do decreto e, sem decreto, ano do D.O.U.

Uso:
    python scripts/processamento/s2id_registro_completo.py --codigo-ibge 4322400
"""

import argparse
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

RAIZ = Path(__file__).resolve().parents[2]
BRUTO = RAIZ / "data" / "raw" / "desastres_s2id_2013-2026_estadual.csv"
CACHE = RAIZ / "data" / "raw" / "cache_s2id"
SAIDA = RAIZ / "data" / "processed"

# janela usada hoje nos produtos (painel de riscos e catálogo): 17 reconhecimentos
JANELA_ATUAL = (2014, 2025)
CONTAGEM_ATUAL = 17

# O arquivo só traz a descrição da tipologia. O código vem da tabela COBRADE
# (Instrução Normativa do MIDR); é atribuído aqui, não está na fonte.
COBRADE = {
    "INUNDAÇÕES": "1.2.1.0.0",
    "ENXURRADAS": "1.2.2.0.0",
    "ALAGAMENTOS": "1.2.3.0.0",
    "TEMPESTADE LOCAL/CONVECTIVA - GRANIZO": "1.3.2.1.3",
    "TEMPESTADE LOCAL/CONVECTIVA - CHUVAS INTENSAS": "1.3.2.1.4",
    "TEMPESTADE LOCAL/CONVECTIVA - VENDAVAL": "1.3.2.1.5",
    "ESTIAGEM": "1.4.1.1.0",
    "DOENÇAS INFECCIOSAS VIRAIS": "1.5.1.1.0",
}
TIPO = {"SE": "Situação de Emergência", "ECP": "Estado de Calamidade Pública"}


def ler_cache() -> pd.DataFrame:
    """Período consultado e totais declarados em cada export do cache."""
    linhas = []
    for f in sorted(CACHE.glob("reconhecimentos_*_p*.csv")):
        texto = f.read_text(encoding="latin1").splitlines()
        m = re.search(r"entre (\d{2}/\d{2}/\d{4}) e (\d{2}/\d{2}/\d{4})", texto[2])
        total = next((ln.split(";")[1] for ln in texto if ln.startswith("Total de reconhecimentos")), None)
        linhas.append({"arquivo": f.name, "inicio": m.group(1), "fim": m.group(2), "total_declarado": int(total)})
    return pd.DataFrame(linhas)


def processo_por_consulta() -> dict[str, str]:
    """Processo → período da consulta em que o registro veio (filtro da fonte = data do reconhecimento)."""
    mapa = {}
    for f in sorted(CACHE.glob("reconhecimentos_*_p*.csv")):
        df = pd.read_csv(f, sep=";", encoding="latin1", skiprows=3, dtype=str)
        ano = re.search(r"_(\d{4})_p", f.name).group(1)
        for p in df["Processo"].dropna():
            mapa[p] = ano
    return mapa


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--codigo-ibge", default="4322400")
    args = ap.parse_args()

    try:
        bruto = pd.read_csv(BRUTO, dtype=str)
        meta_bruto = json.loads(BRUTO.with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SystemExit(f"não consegui ler o bruto do S2ID: {e}")
    periodo = meta_bruto["periodo_coberto"]

    # linhas de total ("Total de ...") entraram no bruto em 3 anos: o filtro do
    # download aceita UF com 2 caracteres e o total "54"/"81"/"59" passa. Descarto aqui.
    lixo = bruto["Código IBGE"].isna()
    reg = bruto[~lixo].copy()
    cache = ler_cache()

    datas = {
        "decreto": pd.to_datetime(reg["Data do Decreto"], errors="coerce"),
        "portaria": pd.to_datetime(reg["Data da Portaria"], format="%d/%m/%Y", errors="coerce"),
        "dou": pd.to_datetime(reg["Data do D.O.U."], format="%d/%m/%Y", errors="coerce"),
    }
    inventario = {
        "arquivo": str(BRUTO.relative_to(RAIZ)),
        "linhas_no_arquivo": len(bruto),
        "linhas_de_total_descartadas": int(lixo.sum()),
        "registros": len(reg),
        "soma_dos_totais_declarados_no_cache": int(cache["total_declarado"].sum()),
        "consultas": cache.to_dict("records"),
        "intervalo_datas": {k: {"min": str(v.min().date()), "max": str(v.max().date()), "vazias": int(v.isna().sum())}
                            for k, v in datas.items()},
        "decreto_posterior_ao_dou": int((datas["decreto"] > datas["dou"]).sum()),
        "colunas": {c: (reg[c].dropna().iloc[0] if reg[c].notna().any() else None) for c in reg.columns},
        "data_download_json_irmao": meta_bruto.get("data_processamento"),
    }

    mun = reg[reg["Código IBGE"] == args.codigo_ibge].copy()
    if mun.empty:
        raise SystemExit(f"nenhum registro com Código IBGE {args.codigo_ibge}")
    d_dec = pd.to_datetime(mun["Data do Decreto"], errors="coerce")
    d_dou = pd.to_datetime(mun["Data do D.O.U."], format="%d/%m/%Y", errors="coerce")
    mun["ano"] = d_dec.dt.year.fillna(d_dou.dt.year).astype(int)
    mun["ano_pela"] = d_dec.notna().map({True: "decreto", False: "D.O.U. (sem decreto)"})
    mun["consulta_s2id"] = mun["Processo"].map(processo_por_consulta())
    mun["cobrade"] = mun["Desastre"].map(COBRADE)
    mun["tipo"] = mun["SE/ECP"].map(TIPO)
    mun["situacao_federal"] = "reconhecido (portaria publicada no D.O.U.)"
    mun["na_janela_atual"] = mun["ano"].between(*JANELA_ATUAL)
    mun = mun.sort_values(["ano", "Data do D.O.U."]).reset_index(drop=True)

    colunas = ["Processo", "ano", "ano_pela", "Nº do Decreto", "Data do Decreto", "cobrade", "Desastre", "SE/ECP", "tipo",
               "situacao_federal", "Nº da Portaria", "Data da Portaria", "Nº do D.O.U.", "Data do D.O.U.", "Rito",
               "consulta_s2id", "na_janela_atual"]
    base = f"s2id_{periodo}_municipal"
    arq_reg = SAIDA / f"desastres-registro-completo_{base}.csv"
    mun[colunas].to_csv(arq_reg, index=False, encoding="utf-8")

    anos = range(int(cache["inicio"].str[-4:].min()), int(cache["fim"].str[-4:].max()) + 1)
    comp = []
    for a in anos:
        sel = mun[mun["ano"] == a]
        dentro = JANELA_ATUAL[0] <= a <= JANELA_ATUAL[1]
        for t in ("SE", "ECP"):
            n = int((sel["SE/ECP"] == t).sum())
            comp.append({"ano": a, "tipo": t, "janela_atual": n if dentro else None, "arquivo_inteiro": n})
    comp = pd.DataFrame(comp)
    arq_comp = SAIDA / f"desastres-contagem-comparada_{base}.csv"
    comp.to_csv(arq_comp, index=False, encoding="utf-8")

    total = len(mun)
    resumo = {
        "codigo_ibge": args.codigo_ibge,
        "registros_do_municipio": total,
        "na_janela_atual": int(mun["na_janela_atual"].sum()),
        "fora_da_janela_atual": int((~mun["na_janela_atual"]).sum()),
        "contagem_publicada": CONTAGEM_ATUAL,
        "contagem_confere": total == CONTAGEM_ATUAL,
        "por_tipo": mun["SE/ECP"].value_counts().to_dict(),
        "por_desastre": mun["Desastre"].value_counts().to_dict(),
        "registros_em_2026": int((mun["ano"] == 2026).sum()),
        "distingue_decreto_sem_reconhecimento": False,
    }
    agora = datetime.now(timezone.utc).isoformat()
    comum = {
        "fonte": meta_bruto["fonte"],
        "origem": [str(BRUTO.relative_to(RAIZ)), str(CACHE.relative_to(RAIZ)) + "/ (só cabeçalho e totais)"],
        "script": "scripts/processamento/s2id_registro_completo.py",
        "rodada": "A40 (verificação; nenhum produto alterado)",
        "data_processamento": agora,
    }
    (arq_reg.with_suffix(".json")).write_text(json.dumps({
        **comum,
        "transformacao": ("todos os registros do município no bruto estadual, sem filtro de ano; ano = ano do decreto e, sem "
                          "decreto, ano do D.O.U. (regra de dados_riscos.py); cobrade atribuído pela descrição; "
                          "consulta_s2id = ano da consulta do cache (o formulário filtra pela data do reconhecimento)"),
        "colunas": {
            "Processo": "número do processo no MIDR (o arquivo não tem campo de protocolo; 'Nº' é só a ordem da linha no export)",
            "cobrade": "código COBRADE atribuído pela descrição; não vem no arquivo",
            "situacao_federal": "o relatório da fonte só lista reconhecimentos realizados, então é sempre 'reconhecido'",
            "na_janela_atual": f"ano entre {JANELA_ATUAL[0]} e {JANELA_ATUAL[1]}",
        },
        "campos_ausentes_na_fonte": ["protocolo", "código COBRADE", "situação do pedido", "danos", "população afetada"],
        "inventario_do_bruto": inventario,
        "resumo": resumo,
    }, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    (arq_comp.with_suffix(".json")).write_text(json.dumps({
        **comum,
        "transformacao": f"contagem por ano e tipo; janela_atual vazia fora de {JANELA_ATUAL[0]}–{JANELA_ATUAL[1]}",
        "anos": f"{min(anos)}–{max(anos)} (períodos das consultas do cache; 2026 só até a data do download)",
        "resumo": resumo,
    }, indent=2, ensure_ascii=False, default=str), encoding="utf-8")

    logger.info("registros do município: %d (janela atual %d, fora %d); publicada %d", total,
                resumo["na_janela_atual"], resumo["fora_da_janela_atual"], CONTAGEM_ATUAL)
    logger.info("gravado: %s e %s", arq_reg.relative_to(RAIZ), arq_comp.relative_to(RAIZ))


if __name__ == "__main__":
    main()
