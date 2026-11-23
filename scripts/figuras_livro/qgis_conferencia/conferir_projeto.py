"""Projeto do QGIS de conferência das figuras pendentes do livro (rodada A24), passo 3: confere o .qgz em processo novo.

Abre o projeto SOMENTE para ler (não grava), checa camadas válidas, CRS EPSG:31981, grupos e temas, e renderiza
cada tema num PNG (sem o fundo XYZ, que depende de internet) para inspeção visual.
Uso (Python do QGIS): python conferir_projeto.py PROJETO.qgz PASTA_DOS_PNG
"""
import os
import sys
from pathlib import Path

from qgis.core import (QgsApplication, QgsProject, QgsMapSettings, QgsMapRendererParallelJob, QgsVectorLayer,
                       QgsLayerTreeModel, QgsRasterLayer)
from qgis.PyQt.QtCore import QSize
from qgis.PyQt.QtGui import QColor

proj, saida = Path(sys.argv[1]), Path(sys.argv[2])
saida.mkdir(parents=True, exist_ok=True)
QgsApplication.setPrefixPath(os.environ.get("QGIS_PREFIX_PATH", "/usr"), True)
app = QgsApplication([], False)
app.initQgis()
p = QgsProject.instance()
assert p.read(str(proj)), proj
assert p.crs().authid() == "EPSG:31981", p.crs().authid()
grupos = [g.name() for g in p.layerTreeRoot().children()]
print("grupos:", grupos)
esperados = ["5.2 pirâmides", "5.4 variação intraurbana", "9.2 água por satélite", "9.3 comparação de delimitações", "9.4 exposição por bairro"]
# rodada A36: o grupo pode trazer os códigos dos ativos depois do nome da figura ("9.2 água por satélite · IN19, …")
assert all(any(g == e or g.startswith(e + " · ") for g in grupos) for e in esperados), grupos
ruins = [c.name() for c in p.mapLayers().values() if not c.isValid()]
print("camadas:", len(p.mapLayers()), "inválidas:", ruins)
assert not ruins
for c in p.mapLayers().values():
    if isinstance(c, QgsVectorLayer):
        assert c.readOnly(), c.name()
        if c.isSpatial():
            assert c.crs().authid() == "EPSG:31981", (c.name(), c.crs().authid())
        print(f"  {c.name()}: {c.featureCount()} feições{'' if c.isSpatial() else ' (tabela)'}")
temas = p.mapThemeCollection().mapThemes()
print("temas:", temas)
assert sorted(temas) == sorted(esperados), temas
ext = p.viewSettings().defaultViewExtent()
raiz = p.layerTreeRoot()
for t in temas:
    p.mapThemeCollection().applyTheme(t, raiz, QgsLayerTreeModel(raiz))
    cams = [c for c in raiz.checkedLayers() if c.isSpatial() and c.providerType() != "wms"]  # sem XYZ: render offline
    if not cams:
        print(f"{t}: nenhuma camada espacial (só tabela)")
        continue
    ordem = [n.layer() for n in raiz.findLayers() if n.layer() in cams]  # ordem da árvore = ordem de desenho
    ms = QgsMapSettings(); ms.setDestinationCrs(p.crs()); ms.setLayers(ordem); ms.setExtent(ext)
    ms.setOutputSize(QSize(2000, 1100)); ms.setBackgroundColor(QColor("#6b6b6b"))
    job = QgsMapRendererParallelJob(ms); job.start(); job.waitForFinished()
    arq = saida / f"tema_{t.split()[0]}.png"
    job.renderedImage().save(str(arq))
    print(f"{t}: {len(ordem)} camadas desenhadas → {arq.name}")
app.exitQgis()
