"""
Extrai as linhas de um município (código IBGE) das planilhas de Base
Municipal do SINISA (água e esgoto) e das planilhas anuais do legado SNIS
(Água e Esgoto, anos de referência 2020-2022), baixadas por
scripts/download/saneamento_sinisa.py.

Saídas (formato longo, uma linha por variável):
    data/processed/saneamento_sinisa_{a0}-{a1}_municipal.csv  (+ .json)
    data/processed/saneamento_snis_{a0}-{a1}_municipal.csv    (+ .json)

Cabeçalho das planilhas do SINISA (conferido em todas as bases municipais
de 2023 e 2024): a linha cujo 1º campo é "cod_IBGE" traz os códigos das
variáveis; duas linhas acima vem a descrição e uma acima a unidade. Os
arquivos são lidos de dentro do zip, sem descompactar no disco.

Os dados são autodeclarados pelo prestador e pelo município. SNIS e SINISA
não formam série contínua: o SINISA mudou o formulário, as definições e a
base de cálculo (população de referência IBGE 2024 com taxa de urbanização
do Censo 2022).

Uso:
    python scripts/processamento/saneamento_sinisa_municipio.py --codigo-ibge 4322400
"""

import argparse
import io
import json
import logging
import re
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import openpyxl
import pandas as pd

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("saneamento_sinisa_municipio")

RAIZ = Path(__file__).resolve().parents[2]
DIR_SINISA = RAIZ / "data" / "raw" / "sinisa"
DIR_SNIS = RAIZ / "data" / "raw" / "snis"
DIR_PROC = RAIZ / "data" / "processed"
ABAS_IGNORADAS = {"nota metodológica", "nota metodologica"}
# colunas de identificação: o número delas muda entre planilhas (9 ou 10), por isso
# a variável é reconhecida pelo padrão do código (ex.: IAG0001, GTE0002), não pela posição
COLS_IDENTIFICACAO = {"CAD0002", "CAD0003", "CAD0005", "CAD0006"}
PADRAO_VARIAVEL = re.compile(r"^[A-Z]{3}\d{4}[A-Z]?$")


def _modulo(nome: str) -> str:
    n = nome.upper()
    return "agua" if "AGUA" in n or "ÁGUA" in n else "esgoto" if "ESGOTO" in n else "outro"


def _tipo(nome: str) -> str:
    return "indicador" if "INDICADORES" in nome.upper() else "informacao"


def ler_planilha_sinisa(conteudo: bytes, codigo_ibge: str) -> list[dict]:
    """Devolve as variáveis do município em todas as abas de dados de uma planilha."""
    wb = openpyxl.load_workbook(io.BytesIO(conteudo), read_only=True, data_only=True)
    saida = []
    for ws in wb.worksheets:
        if ws.title.strip().lower() in ABAS_IGNORADAS:
            continue
        cab, linha_cod = [], None
        for i, r in enumerate(ws.iter_rows(values_only=True)):
            cab.append(r)
            if r and str(r[0]).strip().lower() == "cod_ibge":
                linha_cod = i
                break
            if i > 30:
                break
        if linha_cod is None or linha_cod < 2:
            logger.warning("Aba %s sem linha cod_IBGE — ignorada", ws.title)
            continue
        codigos, unidades, descricoes = cab[linha_cod], cab[linha_cod - 1], cab[linha_cod - 2]
        for r in ws.iter_rows(min_row=linha_cod + 2, values_only=True):
            if r and str(r[0]).strip().split(".")[0] == codigo_ibge:
                gerais = {str(c).strip(): r[j] for j, c in enumerate(codigos) if c and j < len(r)}
                for j, cod in enumerate(codigos):
                    cod = str(cod).strip() if cod else ""
                    if not PADRAO_VARIAVEL.match(cod) or cod in COLS_IDENTIFICACAO:
                        continue
                    saida.append({
                        "aba": ws.title, "codigo": str(cod).strip(),
                        "descricao": (str(descricoes[j]).strip() if descricoes[j] else None),
                        "unidade": (str(unidades[j]).strip() if unidades[j] else None),
                        "valor": r[j] if j < len(r) else None,
                        "prestador": gerais.get("CAD0005"), "sigla_prestador": gerais.get("CAD0006"),
                        "natureza_juridica": gerais.get("CAD0002"), "abrangencia": gerais.get("CAD0003"),
                    })
    wb.close()
    return saida


def extrair_sinisa(codigo_ibge: str) -> pd.DataFrame:
    linhas = []
    for zpath in sorted(DIR_SINISA.glob("ref*/*.zip")):
        ano = int(zpath.parent.name[3:])
        with zipfile.ZipFile(zpath) as zf:
            for n in zf.namelist():
                if "Base Municipal" not in n or not n.endswith(".xlsx") or _modulo(n) == "outro":
                    continue
                for v in ler_planilha_sinisa(zf.read(n), codigo_ibge):
                    linhas.append({"ano_referencia": ano, "sistema": "SINISA", "modulo": _modulo(n),
                                   "tipo": _tipo(n), "arquivo": Path(n).name, "zip": zpath.name, **v})
                logger.info("SINISA ref%d %s", ano, Path(n).name)
    return pd.DataFrame(linhas)


def _arquivos_zip(conteudo: bytes, caminho: str):
    """Percorre zips aninhados (o SNIS publica zip de zips) e devolve (caminho, bytes) das planilhas."""
    with zipfile.ZipFile(io.BytesIO(conteudo)) as zf:
        for n in zf.namelist():
            if n.lower().endswith(".zip"):
                yield from _arquivos_zip(zf.read(n), f"{caminho}/{n}")
            elif n.lower().endswith((".xls", ".xlsx")):
                yield f"{caminho}/{n}", zf.read(n)


def extrair_snis(codigo_ibge: str) -> pd.DataFrame:
    """Linhas do município nas planilhas completas do SNIS (código do município com 6 dígitos).

    Cabeçalho (conferido em 2020-2022): a linha com "Código do município" na 1ª coluna abre o
    cabeçalho; a linha de códigos (IN055, AG001, ES005...) vem 2 linhas abaixo nos indicadores e
    3 nas informações, com a unidade logo acima dela.
    """
    cod6 = codigo_ibge[:6]
    linhas = []
    for zpath in sorted(DIR_SNIS.glob("ref*/*.zip")):
        ano = int(zpath.parent.name[3:])
        for caminho, conteudo in _arquivos_zip(zpath.read_bytes(), zpath.name):
            nome = Path(caminho).name
            if "Resumo" in nome:  # agregados por UF/abrangência, sem linha municipal
                continue
            try:
                abas = pd.read_excel(io.BytesIO(conteudo), header=None, sheet_name=None, dtype=object)
            except Exception as erro:  # planilha corrompida ou formato não suportado
                logger.warning("Não li %s: %s", caminho, erro)
                continue
            for aba, df in abas.items():
                col0 = df.iloc[:, 0].astype(str).str.strip()
                cab = col0[col0.str.lower() == "código do município"].index
                if len(cab) == 0:
                    continue
                r = cab[0]
                alvo = df[col0 == cod6]
                if alvo.empty:
                    continue
                # a linha de códigos é a que tem mais células no padrão AG001/IN055 logo abaixo
                # do cabeçalho (indicadores: r+2; informações têm um subtítulo a mais: r+3)
                padrao = re.compile(r"^[A-Z]{2}\d{3}$")
                rc = max(range(r + 1, r + 7),
                         key=lambda k: df.iloc[k].astype(str).str.strip().str.match(padrao).sum())
                unid, cods = df.iloc[rc - 1], df.iloc[rc]
                for _, lin in alvo.iterrows():
                    for j in range(df.shape[1]):
                        cod = str(cods.iloc[j]).strip()
                        if not padrao.match(cod):
                            continue
                        # descrição: a célula não vazia mais baixa entre o cabeçalho e a unidade
                        textos = [df.iloc[k, j] for k in range(rc - 2, r - 1, -1) if pd.notna(df.iloc[k, j])]
                        desc_j = str(textos[0]).strip() if textos else None
                        linhas.append({
                            "ano_referencia": ano, "sistema": "SNIS", "modulo": "agua_esgoto",
                            "tipo": "indicador" if cod.startswith("IN") else "informacao",
                            "arquivo": nome, "zip": caminho.split("/")[0], "aba": aba, "codigo": cod,
                            "descricao": desc_j,
                            "unidade": str(unid.iloc[j]).strip() if pd.notna(unid.iloc[j]) else None,
                            "valor": lin.iloc[j], "prestador": lin.iloc[5], "sigla_prestador": lin.iloc[6],
                            "natureza_juridica": lin.iloc[8], "abrangencia": lin.iloc[7],
                        })
                logger.info("SNIS ref%d %s: %d linha(s) do município", ano, nome, len(alvo))
    return pd.DataFrame(linhas)


def gravar_snis(codigo_ibge: str, manifesto: dict) -> None:
    df = extrair_snis(codigo_ibge)
    if df.empty:
        logger.warning("Município não encontrado nas planilhas do SNIS")
        return
    anos = sorted(df["ano_referencia"].unique())
    destino = DIR_PROC / f"saneamento_snis_{anos[0]}-{anos[-1]}_municipal.csv"
    df.to_csv(destino, index=False)
    meta = {
        "fonte": "SNIS — Sistema Nacional de Informações sobre Saneamento, Diagnóstico dos Serviços de Água e Esgotos",
        "modulos": ["Água e Esgotos"], "anos_referencia": [int(x) for x in anos], "codigo_ibge": codigo_ibge,
        "urls": sorted({v["url"] for v in manifesto.values() if v.get("modulo") == "snis_agua_esgoto"}),
        "data_acesso": min((v["acesso_utc"][:10] for v in manifesto.values()
                            if v.get("modulo") == "snis_agua_esgoto"), default=None),
        "data_processamento_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "autodeclarado": True,
        "observacao": ("planilhas anuais públicas só para 2020-2022 no caminho /cidades/ do gov.br; série "
                       "1995-2019 só no app Série Histórica (não automatizado); não forma série contínua com o "
                       "SINISA (mudança de metodologia de coleta)"),
        "transformacao": "linhas do município (código de 6 dígitos) nas planilhas completas de indicadores e "
                         "informações, em formato longo; nenhum valor recalculado",
        "script": "scripts/processamento/saneamento_sinisa_municipio.py",
    }
    destino.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    logger.info("Gravado %s (%d linhas)", destino.relative_to(RAIZ), len(df))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--codigo-ibge", default="4322400")
    a = ap.parse_args()
    if not re.fullmatch(r"\d{7}", a.codigo_ibge):
        sys.exit("código IBGE deve ter 7 dígitos")
    manifesto = {}
    for m in [DIR_SINISA / "_manifesto.json"]:  # o download grava um manifesto só, em data/raw/sinisa/
        if m.exists():
            manifesto.update(json.loads(m.read_text(encoding="utf-8")))

    df = extrair_sinisa(a.codigo_ibge)
    if df.empty:
        logger.error("Município %s não encontrado nas bases municipais do SINISA", a.codigo_ibge)
        sys.exit(1)
    df["valor_preenchido"] = df["valor"].notna() & (df["valor"].astype(str).str.strip() != "")
    anos = sorted(df["ano_referencia"].unique())
    destino = DIR_PROC / f"saneamento_sinisa_{anos[0]}-{anos[-1]}_municipal.csv"
    df.to_csv(destino, index=False)
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    resumo = (df.groupby(["ano_referencia", "modulo", "tipo"])
                .agg(variaveis=("codigo", "count"), preenchidas=("valor_preenchido", "sum")).reset_index())
    meta = {
        "fonte": "SINISA — Sistema Nacional de Informações em Saneamento Básico, Ministério das Cidades / SNSA",
        "modulos": ["Abastecimento de Água", "Esgotamento Sanitário"],
        "anos_referencia": [int(x) for x in anos],
        "codigo_ibge": a.codigo_ibge,
        "urls": sorted({v["url"] for v in manifesto.values() if v.get("modulo") in ("agua", "esgoto")}),
        "paginas": ["https://www.gov.br/cidades/pt-br/acesso-a-informacao/acoes-e-programas/saneamento/sinisa/resultados-sinisa",
                    "https://www.gov.br/cidades/pt-br/acesso-a-informacao/acoes-e-programas/saneamento/sinisa/resultados-sinisa/resultados-sinisa-2025"],
        "data_acesso": min((v["acesso_utc"][:10] for v in manifesto.values()), default=None),
        "data_processamento_utc": agora,
        "autodeclarado": True,
        "observacao": ("dados declarados pelo prestador e pelo município ao SINISA; base municipal = valores "
                       "consolidados por município; ref. 2023 só tem planilha de água (esgoto 2023 só em "
                       "relatório PDF); planilhas de 2024 de água são a versão retificada de 25/05/2026; "
                       "SINISA e SNIS não formam série contínua (mudança de metodologia de coleta)"),
        "transformacao": "linhas do código IBGE extraídas de todas as abas das planilhas 'Base Municipal' "
                         "(indicadores e informações), em formato longo; nenhum valor recalculado",
        "resumo": resumo.to_dict(orient="records"),
        "script": "scripts/processamento/saneamento_sinisa_municipio.py",
    }
    destino.with_suffix(".json").write_text(json.dumps(meta, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    logger.info("Gravado %s (%d linhas)", destino.relative_to(RAIZ), len(df))
    print(resumo.to_string(index=False))
    gravar_snis(a.codigo_ibge, manifesto)


if __name__ == "__main__":
    main()
