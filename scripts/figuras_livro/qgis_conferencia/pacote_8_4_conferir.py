"""Pacote de conferência da figura 8.4 (lote 94), passo 3: confere o .qgz em processo novo (Python do QGIS).

Abre o projeto SOMENTE para ler (não grava): camadas válidas, somente leitura, EPSG:31981, os dois produtos presentes,
nenhuma camada de ponto de endereço, temas, vista inicial; renderiza cada tema num PNG (sem o fundo XYZ).
Uso: python pacote_8_4_conferir.py PROJETO.qgz PASTA_DOS_PNG
"""
import os
import sys
from pathlib import Path

from qgis.core import (QgsApplication, QgsProject, QgsMapSettings, QgsMapRendererParallelJob, QgsVectorLayer,
                       QgsLayerTreeModel)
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
ruins = [c.name() for c in p.mapLayers().values() if not c.isValid()]
print("camadas:", len(p.mapLayers()), "inválidas:", ruins)
assert not ruins
fontes = []
for c in p.mapLayers().values():
    if isinstance(c, QgsVectorLayer):
        assert c.readOnly(), c.name()
        assert c.crs().authid() == "EPSG:31981", (c.name(), c.crs().authid())
        fontes.append(c.source())
        print(f"  {c.name()}: {c.featureCount()} feições | filtro: {c.subsetString() or '-'}")
assert any("trechos-interrompidos-cotas_osm-sgb_atual_linhas.gpkg" in f for f in fontes)
assert any("equipamentos-de-mobilidade_plano-diretor-uruguaiana_2013" in f for f in fontes)
proibidos = ("cnefe", "endereco", "enderecos", "domicilio")
assert not any(any(x in f.lower() for x in proibidos) for f in fontes), "camada de endereço no projeto"
tre = [c for c in p.mapLayers().values() if c.name().startswith("PRODUTO · trechos")][0]
assert tre.featureCount() == 116, tre.featureCount()
mob = [c for c in p.mapLayers().values() if c.name().startswith("PRODUTO · equipamentos")][0]
assert mob.featureCount() == 9, mob.featureCount()
print("grupos:", [g.name() for g in p.layerTreeRoot().children()])
temas = p.mapThemeCollection().mapThemes()
print("temas:", temas)
ext = p.viewSettings().defaultViewExtent()
print("vista inicial:", round(ext.xMinimum()), round(ext.yMinimum()), round(ext.xMaximum()), round(ext.yMaximum()))
raiz = p.layerTreeRoot()
for t in temas:
    p.mapThemeCollection().applyTheme(t, raiz, QgsLayerTreeModel(raiz))
    cams = [c for c in raiz.checkedLayers() if c.isSpatial() and c.providerType() != "wms"]
    ordem = [n.layer() for n in raiz.findLayers() if n.layer() in cams]
    ms = QgsMapSettings(); ms.setDestinationCrs(p.crs()); ms.setLayers(ordem); ms.setExtent(ext)
    ms.setOutputSize(QSize(1000, 1280)); ms.setBackgroundColor(QColor(p.backgroundColor()))
    job = QgsMapRendererParallelJob(ms); job.start(); job.waitForFinished()
    arq = saida / f"tema_{t.split(' · ')[0]}.png"
    job.renderedImage().save(str(arq))
    print(f"{t}: {len(ordem)} camadas → {arq.name}")
app.exitQgis()
