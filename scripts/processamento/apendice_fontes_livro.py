"""
Apêndice A do livro: tabela de fontes em Markdown, gerada de data/catalogo_fontes.csv (lote 83).

Colunas: tema, fonte, órgão, recorte espacial, período, data de acesso, licença. Ordem por tema.
Regras:
  - entram só as fontes primárias; linhas de produto derivado do projeto (fonte "Derivado: ...") ficam fora
    e são contadas no rodapé da tabela;
  - nenhuma coluna de URL, caminho ou script; trechos de texto com caminho local, URL ou identificador de
    projeto de nuvem são removidos;
  - licença vazia ou duvidosa vira "não declarada pela fonte".

Uso:
    python scripts/processamento/apendice_fontes_livro.py --saida <arquivo.md>
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[2]
CATALOGO = RAIZ / "data" / "catalogo_fontes.csv"

# órgão responsável, por palavra-chave na fonte (a primeira que casar)
ORGAOS = [
    (r"AdaptaBrasil", "MCTI"), (r"BR-DWGD", "Xavier et al. (UFES/UTexas)"), (r"MapBiomas", "Projeto MapBiomas"),
    (r"OpenStreetMap|\bOSM\b|Geofabrik|osmnx|Overpass", "OpenStreetMap (colaborativo)"), (r"Overture", "Overture Maps Foundation"),
    (r"INMET|BDMEP", "INMET"), (r"\bANA\b|HidroWeb", "ANA"), (r"SGB|CPRM", "SGB (Serviço Geológico do Brasil)"),
    (r"INPE|CPTEC|MERGE", "INPE"), (r"DATASUS|SIM\b|SIH|SINAN|CNES|SISAGUA", "Ministério da Saúde"),
    (r"ANATEL", "ANATEL"), (r"ANEEL", "ANEEL"), (r"DNIT", "DNIT"), (r"DAER", "DAER-RS"), (r"INEP", "INEP"),
    (r"RAIS|CAGED|Trabalho", "MTE"), (r"CadÚnico|Cadastro Único|MDS|Bolsa", "MDS"), (r"SICONFI|Tesouro", "STN"),
    (r"SNIS|SINISA", "Ministério das Cidades"), (r"S2ID|SEDEC|MIDR|Atlas Digital de Desastres", "MIDR (SEDEC)"),
    (r"Defesa Civil do RS", "Defesa Civil do RS"), (r"FEPAM", "FEPAM-RS"), (r"DOE-RS|Diário Oficial", "Governo do RS (DOE)"),
    (r"Plano Diretor|Prefeitura|portal municipal|Portal da Prefeitura", "Prefeitura de Uruguaiana"),
    (r"USGS|Landsat", "USGS"), (r"NASA|MODIS|ECOSTRESS", "NASA"), (r"Sentinel|Copernicus|ESA", "ESA / Copernicus"),
    (r"GloFAS", "Copernicus (ECMWF)"), (r"Atlas do Desenvolvimento Humano", "PNUD, Ipea, FJP"),
    (r"INDEC", "INDEC (Argentina)"), (r"SISDEPEN", "SENAPPEN (MJSP)"), (r"\bINA\b", "INA (Argentina)"),
    (r"Natural Earth", "Natural Earth"), (r"Zenodo", "Zenodo (Possantti e Barbedo)"), (r"CAR\b|SICAR", "SFB (CAR)"),
    (r"UFSM|AIMON", "UFSM"), (r"UFRGS", "UFRGS"), (r"Plus Jakarta", "Google Fonts (OFL)"), (r"IBGE", "IBGE"),
]
DUVIDOSA = re.compile(r"não informad|sem licença|pendente|duvid|não declarad|desconhecid|sem restrição informada", re.I)
URL = re.compile(r"https?://\S+")
CAMINHO = re.compile(r"(?:(?:/mnt|/home|[A-Za-z]:\\)\S+|\b(?:data|scripts|docs|config)/\S+)")
PROJETO_NUVEM = re.compile(r"projects/\S+|\bee-[\w-]+")


def limpar(t: str, maximo: int = 170) -> str:
    t = "" if pd.isna(t) else str(t)
    t = PROJETO_NUVEM.sub("", CAMINHO.sub("", URL.sub("", t)))
    t = re.sub(r"\(\s*[,;]?\s*\)", "", t)
    t = re.sub(r"\s{2,}", " ", t).strip(" ;,")
    t = re.sub(r"[;,]?\s*\b(lista em|ver|em|no arquivo|arquivo)\s*$", "", t).strip(" ;,:")  # sobra de caminho removido
    if len(t) > maximo:
        corte = t[:maximo]
        corte = corte[: max(corte.rfind(";"), corte.rfind(","), maximo - 30)]
        t = corte.rstrip(" ;,") + " …"
    return t.replace("|", "/").replace("\n", " ")


def orgao(fonte: str) -> str:
    for pad, nome in ORGAOS:
        if re.search(pad, fonte):
            return nome
    return re.split(r" — | \(|,", fonte)[0].strip()


def licenca(t) -> str:
    if not pd.isna(t) and re.match(r"CC-BY,", str(t)):  # MapBiomas: CC-BY no fact sheet, versão não declarada (mesmo texto nas 3 linhas)
        return "CC-BY (fact sheet do MapBiomas; versão não declarada)"
    if pd.isna(t) or not str(t).strip() or DUVIDOSA.search(str(t)):
        return "não declarada pela fonte"
    return limpar(t, 120)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--saida", required=True, type=Path)
    a = ap.parse_args()
    c = pd.read_csv(CATALOGO)
    deriv = c["fonte"].astype(str).str.startswith("Derivado") | c["tipo"].astype(str).str.contains("derivad", case=False)
    deriv |= c["tema"].isin(["licencas_fontes_terceiros_registros"])  # registro interno do projeto, não é fonte
    p = c[~deriv].sort_values("tema")
    linhas = ["| Tema | Fonte | Órgão | Recorte espacial | Período | Acesso | Licença |", "|---|---|---|---|---|---|---|"]
    for _, r in p.iterrows():
        linhas.append("| " + " | ".join([str(r.tema).replace("_", " "), limpar(r.fonte), orgao(str(r.fonte)),
                                          limpar(r.resolucao_espacial, 90), limpar(r.resolucao_temporal, 90),
                                          limpar(r.data_acesso, 12), licenca(r.licenca)]) + " |")
    linhas.append("")
    linhas.append(f"{len(p)} fontes primárias. Ficaram fora {int(deriv.sum())} linhas do catálogo: produtos derivados do projeto, que herdam a "
                  "licença das fontes acima, e um registro interno de licenças. Sem URL, caminho local ou identificador de projeto de nuvem.")
    texto = "\n".join(linhas) + "\n"
    for pad in (CAMINHO, URL, PROJETO_NUVEM):
        if pad.search(texto):
            raise SystemExit(f"sobrou texto proibido no apêndice: {pad.search(texto).group(0)[:40]}")
    a.saida.write_text(texto, encoding="utf-8")
    print(f"{len(p)} fontes; {int(deriv.sum())} derivados fora; gravado {a.saida}")


if __name__ == "__main__":
    main()
