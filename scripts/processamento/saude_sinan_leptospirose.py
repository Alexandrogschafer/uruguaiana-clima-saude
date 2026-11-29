"""Série anual e mensal das notificações de leptospirose (SINAN) de residentes
do município — rodada A53.

Entrada (data/raw, de scripts/download/saude_sinan_leptospirose.py):
    leptospirose_sinan-datasus_{inicio}-{fim}_municipal.csv   anos FINAIS, por mês
    leptospirose_sinan_{ano}_preliminar.csv                   anos em PRELIM, por mês

Regras (as mesmas da série anual das arboviroses, saude_sinan_serie_anual,
scripts/paineis/dados_saude.py):
  - anual = soma dos meses do ano;
  - ano sem nenhum mês com valor = null (nunca zero), com a situação do bruto
    (ex.: anterior ao início da série no SINAN);
  - ano preliminar (arquivo PRELIM) = soma só dos meses com valor, marcado
    preliminar, com a data máxima de notificação do arquivo nacional;
  - mensal = as linhas do bruto como vieram (sem cálculo), com a situação de
    cada mês; meses ainda não decorridos do ano em curso ficam null.
Contagem = todas as notificações (suspeitos, descartados e confirmados), mês
pela data de notificação. Nenhum dado pessoal: só contagens municipais.

Gera (data/processed, fora do git):
    leptospirose_sinan-datasus_{inicio}-{fim}_anual.csv   (+ .json)
    leptospirose_sinan-datasus_{inicio}-{fim}_mensal.csv  (+ .json)

Uso:
    python scripts/processamento/saude_sinan_leptospirose.py
"""

import json
import logging
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
RAW = RAIZ / "data" / "raw"
PROC = RAIZ / "data" / "processed"

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("saude_sinan_leptospirose")

# o critério dos produtos do SINAN nos painéis (scripts/paineis/dados_saude.py), sem a frase de exclusividade, que lá é
# verdadeira e aqui não (rodada A55)
SUPRESSAO_NOTA = ("supressão primária não aplicada: série municipal anual oficial, de microdados públicos já divulgados pelo "
                  "DATASUS; contagens pequenas são valores reais da fonte.")
# lastro do selo "conferido" (rodada A55): o selo veio de decisão (A54), não de conferência nova; isto diz o que foi visto
CONFERENCIA = {
    "base_do_selo": "selo 'conferido' atribuído por decisão do responsável na rodada A54, para dar à série o mesmo tratamento de "
                    "chikungunya e zika; não houve conferência nova além do que está listado em 'conferido'",
    "conferido": [
        "listagem do diretório do FTP do DATASUS antes do download: agravo LEPT, arquivos LEPTBR00 a LEPTBR24 em FINAIS e "
        "LEPTBR25 e LEPTBR26 em PRELIM (rodada A53)",
        "contagem por ano e por mês de residentes do município, com as mesmas funções do roteiro das arboviroses",
        "idempotência do roteiro de download: a segunda execução não baixou nada e leu os 27 arquivos do cache",
        "código do município de residência: ID_MN_RESI vem com 7 dígitos de 2000 a 2006 (2005 e 2006 mistos) e com 6 depois; "
        "o filtro compara os 6 primeiros dígitos, e o comprimento do campo por arquivo ficou registrado no bruto",
    ],
    "nao_conferido": [
        "dengue, chikungunya e zika têm versão anterior própria no projeto, conferida campo a campo, junto com as demais séries "
        "da tela de saúde, contra o painel que as publicava antes (rodada 111: 148 campos no conjunto, 0 diferenças de valor; "
        "9 células de chikungunya e zika passaram de 0 a null por regra); a leptospirose não tem versão anterior no projeto "
        "contra a qual se comparar",
        "nenhuma das quatro séries do SINAN (dengue, chikungunya, zika e leptospirose) foi comparada com fonte independente "
        "do DATASUS",
        "a contagem não separa caso confirmado de caso descartado: são todas as notificações (a classificação final não foi "
        "lida; em 2000 ela tem outro nome de coluna, CON_CLASSI)",
    ],
}


def main() -> None:
    finais = sorted(RAW.glob("leptospirose_sinan-datasus_*_municipal.csv"))
    if not finais:
        sys.exit("bruto ausente — rodar scripts/download/saude_sinan_leptospirose.py")
    arq_f = finais[-1]
    meta_f = json.loads(arq_f.with_suffix(".json").read_text(encoding="utf-8"))
    prelims = sorted(RAW.glob("leptospirose_sinan_*_preliminar.csv"))
    metas_p = {int(re.search(r"_(\d{4})_preliminar", p.name).group(1)): json.loads(p.with_suffix(".json").read_text(encoding="utf-8"))
               for p in prelims}

    m = pd.concat([pd.read_csv(arq_f).assign(preliminar=False)] +
                  [pd.read_csv(p).assign(preliminar=True) for p in prelims], ignore_index=True)
    m = m.sort_values(["ano", "mes"]).reset_index(drop=True)
    if m.duplicated(["ano", "mes"]).any():
        sys.exit("ano/mês repetido entre FINAIS e PRELIM — conferir os brutos")
    m["notificacoes"] = m["notificacoes"].astype("Int64")

    linhas = []
    for ano, g in m.groupby("ano"):
        v = g["notificacoes"].dropna()
        prel = bool(g["preliminar"].any())
        dmax = None
        if prel:
            dmax = (metas_p[ano].get("data_maxima_notificacao_no_arquivo") or {}).get("LEPT", {}).get(str(ano))
        linhas.append({
            "ano": int(ano),
            "notificacoes": int(v.sum()) if len(v) else None,  # ano sem mês com valor = null, nunca zero
            "meses_com_valor": int(len(v)),
            "preliminar": prel,
            "data_maxima_notificacao_no_arquivo": dmax,
            "situacao": "; ".join(sorted(g["situacao"].astype(str).unique())),
        })
    anual = pd.DataFrame(linhas)
    ini, fim = int(anual.ano.min()), int(anual.ano.max())
    agora = datetime.now(timezone.utc).isoformat()
    inicio_serie = int(meta_f.get("primeiro_arquivo_no_ftp", ini))
    ultimo_consolidado = int(anual.loc[~anual.preliminar, "ano"].max())  # regra do livro (A54): a série do livro termina aqui

    avisos = [
        {"tipo": "metodo", "texto": "todas as notificações do SINAN (suspeitos, descartados e confirmados), sem filtro de classificação "
                                    "final; mês pela data de notificação; município de residência"},
        {"tipo": "lacuna", "texto": f"a leptospirose só tem arquivo próprio no SINAN a partir de {inicio_serie}; antes disso não há "
                                    "série (null), o que não é contagem zero"},
    ]
    for a, mt in sorted(metas_p.items()):
        d = (mt.get("data_maxima_notificacao_no_arquivo") or {}).get("LEPT", {}).get(str(a))
        avisos.append({"tipo": "preliminar", "onde": {"ano": a},
                       "texto": f"{a} preliminar: arquivo PRELIM do DATASUS, notificações até {d}, sujeitas a revisão e a notificação atrasada"})

    comum = {
        "fonte": "SINAN (Sistema de Informação de Agravos de Notificação), DATASUS; leptospirose (A27), notificação compulsória; "
                 "FTP público /dissemin/publicos/SINAN/DADOS/FINAIS e /PRELIM (LEPTBR{aa}.dbc)",
        "codigo_ibge": meta_f.get("codigo_ibge"), "unidade_espacial": "município (residência)",
        "data_acesso": meta_f.get("data_acesso"),
        "data_acesso_preliminares": {a: mt.get("data_acesso") for a, mt in metas_p.items()},
        # rodada A54: mesmo tratamento de chikungunya e zika (saude_sinan_serie_anual): selo conferido, sem supressão
        "selo": "conferido", "ligado_ao_portal": False,
        "supressao": {"limiar": 5, "campos": [], "suprimir_zero": False, "n_suprimidos": 0, "n_secundarios": 0},
        "supressao_nota": SUPRESSAO_NOTA,
        "conferencia": CONFERENCIA,
        "ultimo_ano_consolidado": ultimo_consolidado,
        "anos_preliminares": {int(r.ano): r.data_maxima_notificacao_no_arquivo for r in anual[anual.preliminar].itertuples()},
        "avisos": avisos, "data_processamento": agora, "rodada": "A53",
        "script": "scripts/processamento/saude_sinan_leptospirose.py",
        "origem": [str(arq_f.relative_to(RAIZ))] + [str(p.relative_to(RAIZ)) for p in prelims],
    }
    sa = PROC / f"leptospirose_sinan-datasus_{ini}-{fim}_anual.csv"
    anual.to_csv(sa, index=False, encoding="utf-8")
    sa.with_suffix(".json").write_text(json.dumps({**comum, "produto": sa.name,
        "transformacao": "soma dos meses por ano; ano sem nenhum mês com valor = null; ano preliminar somado só nos meses com "
                         "valor e marcado como preliminar, com a data máxima de notificação do arquivo nacional",
        "inicio_serie": inicio_serie}, indent=2, ensure_ascii=False, default=str), encoding="utf-8")

    sm = PROC / f"leptospirose_sinan-datasus_{ini}-{fim}_mensal.csv"
    m[["ano", "mes", "notificacoes", "situacao", "preliminar"]].to_csv(sm, index=False, encoding="utf-8")
    sm.with_suffix(".json").write_text(json.dumps({**comum, "produto": sm.name,
        "supressao_nota": SUPRESSAO_NOTA.replace("série municipal anual oficial", "série municipal mensal oficial"),
        "transformacao": "as linhas mensais do bruto, sem cálculo: notificações por mês de notificação, com a situação de cada mês "
                         "(final, preliminar, preliminar_mes_incompleto, mes_ainda_nao_decorrido = null)"},
        indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    log.info("%s e %s", sa.name, sm.name)
    print(anual.to_string(index=False))


if __name__ == "__main__":
    main()
