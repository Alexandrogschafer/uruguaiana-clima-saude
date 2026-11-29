"""Baixa as notificações de leptospirose do SINAN (DATASUS) para um município,
por ano e mês — rodada A53.

Mesmo caminho, mesmo padrão e as MESMAS funções de
scripts/download/saude_sinan_arboviroses.py (importadas, não copiadas):
arquivo .dbc nacional por agravo/ano no FTP público do DATASUS,
`/dissemin/publicos/SINAN/DADOS/FINAIS/LEPTBR{aa}.dbc` para os anos fechados e
`.../PRELIM/LEPTBR{aa}.dbc` para os anos ainda preliminares; leitura só de
ID_MN_RESI, DT_NOTIFIC e CLASSI_FIN; filtro local por ID_MN_RESI (6 dígitos);
contagem de TODAS as notificações (sem filtro de classificação final), mês pela
data de notificação; meses posteriores à data máxima do arquivo preliminar
ficam null ("mes_ainda_nao_decorrido"), nunca zero.

Por que um roteiro próprio e não mais um agravo no dicionário AGRAVOS do script
das arboviroses: lá o fim da série é o último ano da DENGUE em FINAIS e a saída
tem nome fixo de arboviroses; acrescentar a leptospirose mudaria o arquivo bruto
das arboviroses, que alimenta um painel publicado. Aqui o dicionário do módulo
importado é trocado só para esta execução.

Nome do agravo no FTP conferido por listagem (rodada A53): LEPT, com arquivos
FINAIS de 2000 a 2024 (LEPTBR00-LEPTBR24) e PRELIM 2025-2026 na data do acesso.

Rede: pausa de 2 s antes de cada acesso ao servidor (listagem ou download que
não esteja em cache); idempotente (o .dbc só é baixado se não existir em
data/raw/cache_datasus/sinan/). FTP anônimo: não há User-Agent nem robots.txt
nesse protocolo.

Gera (data/raw, fora do git):
    leptospirose_sinan-datasus_{inicio}-{fim}_municipal.csv  (+ .json)   anos FINAIS
    leptospirose_sinan_{ano}_preliminar.csv                   (+ .json)   cada ano em PRELIM

Uso:
    .venv-pysus/bin/python scripts/download/saude_sinan_leptospirose.py [--codigo-ibge 4322400]
"""

import argparse
import json
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ / "scripts" / "download"))
import saude_sinan_arboviroses as base  # noqa: E402

logger = logging.getLogger("saude_sinan_leptospirose")

AGRAVO = {"LEPT": "leptospirose"}
ANO_INICIO_DEFAULT = 2000  # primeiro arquivo LEPTBR no FTP (LEPTBR00.dbc)
PAUSA_S = 2.0
SAIDA = RAIZ / "data" / "raw" / "leptospirose_sinan-datasus_{inicio}-{fim}_municipal.csv"
SAIDA_PRELIM = RAIZ / "data" / "raw" / "leptospirose_sinan_{ano}_preliminar.csv"

_listar, _baixar = base.listar_diretorio, base.baixar_dbc


def _listar_com_pausa(caminho):
    time.sleep(PAUSA_S)
    return _listar(caminho)


def _baixar_com_pausa(caminho_remoto, destino):
    if not Path(destino).exists():  # só pausa quando vai ao servidor
        time.sleep(PAUSA_S)
    return _baixar(caminho_remoto, destino)


FORMATO_ID_MN_RESI: dict[str, dict] = {}  # arquivo -> {comprimento: n}, vai para o .json


def _baixar_e_filtrar_6dig(diretorio, nome_arquivo, prefixo_agravo, codigo_municipio_6):
    """Igual a base.baixar_e_filtrar, mas compara os 6 PRIMEIROS dígitos de ID_MN_RESI: nos arquivos antigos da
    leptospirose (ex.: LEPTBR00) o campo vem com 7 dígitos (com o verificador) e a comparação por igualdade com o
    código de 6 dígitos do roteiro das arboviroses daria zero notificações em silêncio."""
    import pandas as pd
    destino = base.CACHE_DIR / f"{Path(nome_arquivo).stem}.dbc"
    baixado = base.baixar_dbc(f"{diretorio}/{nome_arquivo}", destino)
    if baixado is None:
        raise RuntimeError(f"Arquivo listado no FTP mas falhou ao baixar: {diretorio}/{nome_arquivo}")
    df = base.ler_dbc_como_dataframe(baixado, colunas=base.COLUNAS_NECESSARIAS)
    data_maxima = pd.to_datetime(df["DT_NOTIFIC"], format="%Y%m%d", errors="coerce").max()
    ids = df["ID_MN_RESI"].astype(str).str.strip()
    FORMATO_ID_MN_RESI[nome_arquivo] = {int(k): int(v) for k, v in ids.str.len().value_counts().items()}
    filtrado = df[ids.str[:6] == codigo_municipio_6].copy()
    logger.info("%s: %d notificações no Brasil, %d no município", nome_arquivo, len(df), len(filtrado))
    return filtrado, data_maxima


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--codigo-ibge", default=base.CODIGO_IBGE_DEFAULT)
    ap.add_argument("--ano-inicio", type=int, default=ANO_INICIO_DEFAULT)
    a = ap.parse_args()

    # mesmo código do roteiro das arboviroses, só com o agravo trocado e a pausa entre acessos
    base.AGRAVOS = AGRAVO
    # só as colunas da contagem: CLASSI_FIN não entra na conta (todas as notificações) e não existe nos
    # arquivos antigos (LEPTBR00 traz a classificação final como CON_CLASSI)
    base.COLUNAS_NECESSARIAS = ["ID_MN_RESI", "DT_NOTIFIC"]
    base.listar_diretorio = _listar_com_pausa
    base.baixar_dbc = _baixar_com_pausa
    base.baixar_e_filtrar = _baixar_e_filtrar_6dig
    base.CACHE_DIR.mkdir(parents=True, exist_ok=True)

    nome, uf = base.obter_uf_sigla(a.codigo_ibge)
    mun6 = base.codigo_municipio_6_digitos(a.codigo_ibge)
    agora = datetime.now(timezone.utc).isoformat()

    mapas = {ag: base.mapear_arquivos_por_ano(base.DIRETORIO_FINAIS, ag) for ag in AGRAVO}
    if not mapas["LEPT"]:
        sys.exit("nenhum arquivo LEPTBR em FINAIS — conferir o nome do agravo no FTP antes de prosseguir")
    primeiro, ano_fim = min(mapas["LEPT"]), max(mapas["LEPT"])
    inicio = max(a.ano_inicio, primeiro)
    logger.info("FINAIS: LEPT %d-%d (arquivos de %d a %d)", inicio, ano_fim, primeiro, ano_fim)
    tabela, limitacoes, _ = base.processar_serie(mapas, inicio, ano_fim, base.DIRETORIO_FINAIS, a.codigo_ibge, mun6, nome, preliminar=False)
    saida = Path(str(SAIDA).format(inicio=inicio, fim=ano_fim))
    tabela.to_csv(saida, index=False, encoding="utf-8")
    saida.with_suffix(".json").write_text(json.dumps({
        "fonte": "SINAN (Sistema de Informação de Agravos de Notificação) / DATASUS — FTP público ftp.datasus.gov.br/dissemin/publicos/SINAN/DADOS/FINAIS/ (LEPTBR{aa}.dbc)",
        "agravo": "leptospirose (A27), notificação compulsória",
        "metodo": "o mesmo de scripts/download/saude_sinan_arboviroses.py (funções importadas): .dbc nacional por ano, "
                  "colunas ID_MN_RESI, DT_NOTIFIC e CLASSI_FIN, filtro por ID_MN_RESI = código IBGE de 6 dígitos",
        "codigo_ibge": a.codigo_ibge, "nome_municipio": nome, "uf": uf,
        "periodo_coberto": f"{inicio}-{ano_fim}", "primeiro_arquivo_no_ftp": primeiro,
        "definicao_contagem": "notificacoes = todos os registros do SINAN para o agravo/ano com ID_MN_RESI do município "
                              "(suspeitos, descartados e confirmados), sem filtro por CLASSI_FIN; mês por DT_NOTIFIC",
        "limitacoes": limitacoes,
        "filtro_municipio": "6 primeiros dígitos de ID_MN_RESI (o campo vem com 6 ou 7 dígitos conforme o ano)",
        "comprimento_id_mn_resi_por_arquivo": {k: v for k, v in FORMATO_ID_MN_RESI.items()},
        "sigilo_e_dado_ausente": "microdado individual sem supressão na fonte; contagens pequenas são valores reais. "
                                 "notificacoes=NA significa sem arquivo para o ano — nunca ler como zero",
        "data_processamento": agora, "data_acesso": agora, "rodada": "A53",
        "script": "scripts/download/saude_sinan_leptospirose.py",
    }, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    logger.info("Salvo: %s (%d linhas)", saida.relative_to(RAIZ), len(tabela))

    mapas_p = {ag: base.mapear_arquivos_por_ano(base.DIRETORIO_PRELIM, ag) for ag in AGRAVO}
    for ano in sorted(x for x in mapas_p["LEPT"] if x > ano_fim):
        tp, lim_p, datas = base.processar_serie(mapas_p, ano, ano, base.DIRETORIO_PRELIM, a.codigo_ibge, mun6, nome, preliminar=True)
        sp = Path(str(SAIDA_PRELIM).format(ano=ano))
        tp.to_csv(sp, index=False, encoding="utf-8")
        sp.with_suffix(".json").write_text(json.dumps({
            "fonte": "SINAN / DATASUS — FTP público ftp.datasus.gov.br/dissemin/publicos/SINAN/DADOS/PRELIM/ (LEPTBR{aa}.dbc)",
            "agravo": "leptospirose (A27)", "ano": ano,
            "aviso": f"dado PRELIMINAR do ano {ano} — arquivo ainda não consolidado pelo DATASUS, sujeito a revisão, "
                     "notificação atrasada e reclassificação; fora da série de anos fechados",
            "codigo_ibge": a.codigo_ibge, "nome_municipio": nome, "uf": uf,
            "definicao_contagem": "a mesma da série de anos fechados: todas as notificações, mês por DT_NOTIFIC",
            "situacoes_possiveis": {
                "preliminar": "mês inteiro coberto pelo arquivo PRELIM — contagem real, sujeita a revisão",
                "preliminar_mes_incompleto": "mês em que cai a data máxima de notificação do arquivo — contagem parcial",
                "mes_ainda_nao_decorrido": "mês posterior à data máxima de notificação do arquivo — null, nunca zero",
            },
            "limitacoes": lim_p, "data_maxima_notificacao_no_arquivo": datas,
            "filtro_municipio": "6 primeiros dígitos de ID_MN_RESI",
            "comprimento_id_mn_resi_por_arquivo": {k: v for k, v in FORMATO_ID_MN_RESI.items() if k.startswith(f"LEPTBR{ano % 100:02d}")},
            "data_processamento": agora, "data_acesso": agora, "rodada": "A53",
            "script": "scripts/download/saude_sinan_leptospirose.py",
        }, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        logger.info("Salvo (preliminar): %s", sp.relative_to(RAIZ))


if __name__ == "__main__":
    main()
