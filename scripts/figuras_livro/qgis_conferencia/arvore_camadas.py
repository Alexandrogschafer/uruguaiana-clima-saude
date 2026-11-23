"""Árvore de camadas de um projeto do QGIS (.qgz), em Markdown (rodada A36).

Lê o .qgz SOMENTE para leitura (zip + XML, sem abrir o QGIS) e confere o md5 antes e depois. Escreve a hierarquia na
ordem do painel de camadas, com a caixa de cada grupo e camada ([x] ligada, [ ] desligada), e uma tabela com uma linha por
camada: grupo, nome, tipo, ativo (código no início do nome), caixa e se fica visível ao abrir (a camada e todos os grupos
acima ligados). Não roda no Python do QGIS: só biblioteca padrão.
Uso: python3 arvore_camadas.py PROJETO.qgz SAIDA.md
"""
from __future__ import annotations

import hashlib
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from datetime import date
from pathlib import Path


def md5(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest()


def main() -> None:
    proj, saida = Path(sys.argv[1]), Path(sys.argv[2])
    if saida.resolve() == proj.resolve():
        raise SystemExit("a saída não pode ser o projeto")
    antes = md5(proj)
    with zipfile.ZipFile(proj) as z:
        raiz = ET.fromstring(z.read(next(n for n in z.namelist() if n.endswith(".qgs"))))
    tipo = {}
    for m in raiz.iter("maplayer"):
        lid = m.findtext("id")
        prov = m.findtext("provider") or ""
        geom = m.get("geometry") or m.get("type") or ""
        tipo[lid] = "raster" if m.get("type") == "raster" else ("tabela sem geometria" if geom in ("No geometry", "") and m.get("type") == "vector" else f"vetor ({geom.lower()})")
        if prov == "wms":
            tipo[lid] = "raster (XYZ)"
    ligado = lambda n: n.get("checked") == "Qt::Checked"  # noqa: E731
    linhas, tab, n_grupos = [], [], 0

    def walk(no, nivel, caminho, vis):
        nonlocal n_grupos
        for ch in no:
            if ch.tag == "layer-tree-group":
                n_grupos += 1
                linhas.append(f"{'    ' * nivel}[{'x' if ligado(ch) else ' '}] {ch.get('name')}/")
                walk(ch, nivel + 1, caminho + [ch.get("name")], vis and ligado(ch))
            elif ch.tag == "layer-tree-layer":
                nome = ch.get("name")
                linhas.append(f"{'    ' * nivel}[{'x' if ligado(ch) else ' '}] {nome}")
                m = re.match(r"(PD\d+|IN\d+|A\d+(?:/A\d+)?)\b", nome)
                tab.append([" › ".join(caminho), nome, tipo.get(ch.get("id"), "?"), m.group(1) if m else "—",
                            "ligada" if ligado(ch) else "desligada", "sim" if vis and ligado(ch) else "não"])

    walk(raiz.find("layer-tree-group"), 0, [], True)
    depois = md5(proj)
    if antes != depois:
        raise SystemExit("o .qgz mudou durante a leitura")
    temas = [t.get("name") for t in raiz.iter("visibility-preset")]
    txt = [f"# Árvore de camadas — {proj.name}", "",
           f"Projeto: `{proj.name}`, lido sem alteração (zip + XML; md5 `{antes}` antes e depois). Gerado em {date.today().isoformat()} "
           "por `scripts/figuras_livro/qgis_conferencia/arvore_camadas.py`.", "",
           f"{n_grupos} grupos e subgrupos, {len(tab)} camadas, na ordem do painel de camadas (de cima para baixo). "
           f"Temas: {', '.join(temas)}.", "",
           "- **Caixa:** se a camada ou o grupo abre ligado [x] ou desligado [ ].",
           "- **Visível ao abrir:** a camada só é desenhada se ela e todos os grupos acima estiverem ligados. Uma camada ligada "
           "dentro de grupo desligado aparece ao ligar o grupo (ou ao escolher o tema do item em Exibir › Temas).", "",
           "## Hierarquia", "", "```", *linhas, "```", "", "## Camadas", "",
           "| Grupo | Camada | Tipo | Ativo | Caixa | Visível ao abrir |", "|---|---|---|---|---|---|"]
    txt += ["| " + " | ".join(x.replace("|", "/") for x in r) + " |" for r in tab]
    saida.write_text("\n".join(txt) + "\n", encoding="utf-8")
    print(f"{saida}: {n_grupos} grupos, {len(tab)} camadas; md5 inalterado {antes}")


if __name__ == "__main__":
    main()
