"""Pacote de conferência em QGIS da figura 8.4 (lote 94), passo 2: monta um .qgz NOVO (roda no Python do QGIS).

No WSL: python-qgis-ltr.bat do Windows via powershell. Não abre nem grava nenhum .qgz existente: para se o destino já
existir. Lê só a pasta de dados do passo 1 (pacote_8_4_juntar.py), ao lado do projeto:
  ./dados_conferencia_livro_<DATA>/   (os dois produtos copiados e o .gpkg de contexto)
Camadas SOMENTE LEITURA, caminhos relativos. CRS do projeto EPSG:31981 (SIRGAS 2000 / UTM 21S).

Ordem e simbologia equivalentes às da figura 8.4 (fig_8_4 em scripts/figuras_livro/figuras_lote83.py): de baixo para cima,
município, manchas cumulativas (a de 1.252 cm, mais escura, embaixo; a de 833 cm, mais clara, em cima; 85 % de opacidade),
água do OSM, vias do OSM, rodovias do DNIT, trechos interrompidos até 1.252 cm, DNIT dentro da mancha, escolas,
unidades ESF/UBS, equipamentos de mobilidade e limite municipal tracejado. Espessuras e tamanhos em mm de impressão da
figura (1 pt do matplotlib = 0,3528 mm). Abre enquadrado no painel (b) "área urbana" da figura.
Uso: python pacote_8_4_montar.py PROJETO_NOVO.qgz
"""
import json
import os
import re
import sys
from pathlib import Path

from qgis.core import (QgsApplication, QgsProject, QgsVectorLayer, QgsRasterLayer, QgsCoordinateReferenceSystem,
                       QgsFillSymbol, QgsLineSymbol, QgsMarkerSymbol, QgsSingleSymbolRenderer, QgsGraduatedSymbolRenderer,
                       QgsRendererRange, QgsPalLayerSettings, QgsTextFormat, QgsTextBufferSettings,
                       QgsVectorLayerSimpleLabeling, QgsLayerNotesUtils, QgsLayerTreeModel, QgsMapThemeCollection,
                       QgsReferencedRectangle, QgsRectangle, QgsMapSettings, QgsUnitTypes)
from qgis.PyQt.QtCore import QSize
from qgis.PyQt.QtGui import QColor

proj = Path(sys.argv[1]).resolve()
if proj.exists():
    raise SystemExit(f"já existe, não sobrescrevo: {proj}")
DATA = re.search(r"\d{4}-\d{2}-\d{2}", proj.stem).group(0)
D = proj.parent / f"dados_conferencia_livro_{DATA}"
CTX = D / "contexto-figura-8-4_varias-fontes_atual_vetorial.gpkg"
TRE = D / "trechos-interrompidos-cotas_osm-sgb_atual_linhas.gpkg"
MOB = D / "equipamentos-de-mobilidade_plano-diretor-uruguaiana_2013_vetorial_extraido-de-pdf.gpkg"
for f in (CTX, TRE, MOB):
    if not f.exists():
        raise SystemExit(f"rode antes o passo 1 (pacote_8_4_juntar.py): falta {f}")
META = json.loads(CTX.with_suffix(".json").read_text(encoding="utf-8"))
J = META["janela_urbana"]
JANELA = QgsRectangle(J["xmin"], J["ymin"], J["xmax"], J["ymax"])  # painel (b) da figura 8.4, EPSG:31981
PT = 0.3528 * 1.5  # mm por ponto tipográfico × 1,5: mesma proporção da figura, legível na tela (fator único, no LEIA-ME)

# cores da figura (scripts/figuras_livro/estilo.py e mapas_livro.py)
TINTA, CONTEXTO, DESTAQUE, AMARELO, PRIMARIA = "#1F2B38", "#a9b2ae", "#B83A42", "#fab219", "#1B6E8A"
TERRA, VIZINHO, AGUA = "#f7f6f3", "#eceae4", "#b9c3cc"
AZUIS = {833: "#d4e6f4", 952: "#8dbde0", 1205: "#3f8cc6", 1252: "#17457a"}

QgsApplication.setPrefixPath(os.environ.get("QGIS_PREFIX_PATH", "/usr"), True)
app = QgsApplication([], False)
app.initQgis()
p = QgsProject.instance()
p.clear()
p.setCrs(QgsCoordinateReferenceSystem("EPSG:31981"))
p.setTitle(f"Uruguaiana — conferência da figura 8.4 (trechos interrompidos e equipamentos de mobilidade) — {DATA}")
p.writeEntryBool("Paths", "/Absolute", False)
p.setBackgroundColor(QColor(VIZINHO))  # fora do município, como na figura
raiz = p.layerTreeRoot()


def nota(c, texto, origem):
    m = c.metadata(); m.setTitle(c.name()); m.setAbstract(texto); c.setMetadata(m)
    QgsLayerNotesUtils.setLayerNotes(c, f"<p>{texto}</p><p><i>{origem}</i></p>")


def vetor(arq, camada, nome, texto, filtro=None):
    c = QgsVectorLayer(f"{arq}|layername={camada}", nome, "ogr")
    if not c.isValid():
        raise SystemExit(f"camada inválida: {arq.name}|{camada}")
    if filtro:
        c.setSubsetString(filtro)
    c.setReadOnly(True)
    nota(c, texto, f"{arq.parent.name}/{arq.name} · camada {camada}")
    p.addMapLayer(c, False)
    return c


def linha(c, cor, pt, tracejado=False):
    s = QgsLineSymbol.createSimple({"color": cor, "width": str(round(pt * PT, 3)), "width_unit": "MM",
                                    "line_style": "dash" if tracejado else "solid", "capstyle": "round"})
    c.setRenderer(QgsSingleSymbolRenderer(s))


def area(c, cor, borda="no", opac=1.0, largura=0.0):
    s = QgsFillSymbol.createSimple({"color": cor, "outline_style": "solid" if borda != "no" else "no",
                                    "outline_color": borda if borda != "no" else "0,0,0,0", "outline_width": str(largura)})
    c.setRenderer(QgsSingleSymbolRenderer(s)); c.setOpacity(opac)


def marcador(c, forma, cor, borda, s_pt2, largura_pt):
    lado_mm = (s_pt2 ** 0.5) * PT  # scatter do matplotlib: s = área em pt²
    s = QgsMarkerSymbol.createSimple({"name": forma, "color": cor, "outline_color": borda, "size": str(round(lado_mm * 1.15, 2)),
                                      "size_unit": "MM", "outline_width": str(round(largura_pt * PT, 3)), "outline_width_unit": "MM"})
    c.setRenderer(QgsSingleSymbolRenderer(s))


def rotulo(c, expr, tam=8.0, cor=TINTA):
    pal = QgsPalLayerSettings(); pal.fieldName = expr; pal.isExpression = True
    fmt = QgsTextFormat(); fmt.setSize(tam); fmt.setColor(QColor(cor))
    buf = QgsTextBufferSettings(); buf.setEnabled(True); buf.setSize(0.8); buf.setColor(QColor("white")); fmt.setBuffer(buf)
    pal.setFormat(fmt)
    c.setLabelsEnabled(True); c.setLabeling(QgsVectorLayerSimpleLabeling(pal))


def grupo(nome, camadas, ligado=True, pai=None):
    g = (pai or raiz).addGroup(nome)
    for c, vis in camadas:
        no = g.addLayer(c); no.setItemVisibilityChecked(vis)
    g.setItemVisibilityChecked(ligado)
    return g


# ---------------------------------------------------------------- camadas (ordem da árvore = ordem de desenho, topo primeiro)
lim = vetor(CTX, "limite_municipal", "limite municipal", "Limite do município (config/area_estudo.geojson), tracejado como na figura.")
lim.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple(  # polígono: só o contorno tracejado
    {"color": "0,0,0,0", "style": "no", "outline_color": TINTA, "outline_style": "dash",
     "outline_width": str(round(0.6 * PT, 3)), "outline_width_unit": "MM"})))
mun = vetor(CTX, "limite_municipal", "município (fundo)", "Fundo do município (cor TERRA da figura).")
area(mun, TERRA)

mob = vetor(MOB, "equipamentos", "PRODUTO · equipamentos de mobilidade, Plano Diretor 2013 (9 pontos)",
            "PRODUTO EM CONFERÊNCIA (cópia byte a byte). Centro do círculo que o Mapa 2 do Plano Diretor (LC 3/2014, planta de "
            "10/11/2013) desenha em cada equipamento; georreferenciamento com RMS de 2,75 m. Triângulo branco, como na figura.")
marcador(mob, "triangle", "white", TINTA, 16, 0.6)
ubs = vetor(CTX, "unidades_esf_ubs", "unidades ESF/UBS", "Unidades ESF/UBS (CNES revisado), só geometria e nome, como na figura.")
marcador(ubs, "circle", PRIMARIA, "white", 11, 0.4)
esc = vetor(CTX, "escolas_inep", "escolas com coordenada (INEP)", "Escolas do INEP com coordenada, só geometria e nome.")
marcador(esc, "square", AMARELO, TINTA, 9, 0.3)
dnit_in = vetor(CTX, "dnit_dentro_mancha_1252", "DNIT dentro da mancha de 1.252 cm (Ponte Internacional)",
                "Interseção das rodovias do DNIT com a mancha cumulativa de 1.252 cm (o mesmo cruzamento do produto malha-dnit-x-manchas).")
linha(dnit_in, AMARELO, 2.6)
tre = vetor(TRE, "trechos", "PRODUTO · trechos OSM interrompidos até 1.252 cm (116)",
            "PRODUTO EM CONFERÊNCIA (cópia byte a byte), filtrado em int_1252 = 1, como na figura. Interrompido = pelo menos 5 m "
            "do trecho dentro da mancha cumulativa (ou o trecho todo, se mais curto). O trecho é pintado INTEIRO, mesmo quando "
            "só uma parte está dentro: veja a camada auxiliar 'pedaço dentro da mancha'.", filtro='"int_1252" = 1')
linha(tre, DESTAQUE, 1.3)
dnit = vetor(CTX, "rodovias_dnit", "rodovias federais (DNIT, SNV 202607A)", "Rodovias federais recortadas no município.")
linha(dnit, TINTA, 1.8)
osm = vetor(CTX, "vias_osm", "vias (OpenStreetMap)", "Malha viária do OSM do geoportal, a mesma desenhada na figura (cinza fino).")
linha(osm, CONTEXTO, 0.25)
agua = vetor(CTX, "agua_osm", "água (OpenStreetMap)", "Áreas de água do OSM, recorte no município + 3 km, como na figura.")
area(agua, AGUA, opac=0.55)
manchas = []
for k in (833, 952, 1205, 1252):  # a de 833 por cima, como o matplotlib desenha (maior cota primeiro)
    m = vetor(CTX, f"mancha_cumulativa_{k}", f"mancha cumulativa até {k:,} cm (SGB)".replace(",", "."),
              f"União das manchas do SGB das cotas até {k} cm (regra da figura e do cruzamento). Opacidade 85 %.")
    area(m, AZUIS[k], opac=0.85)
    manchas.append(m)

# extras pedidos para a conferência, fora do desenho da figura (desligados)
bai = vetor(CTX, "bairros", "bairros (IBGE 2022)", "Bairros do Censo 2022 (geoportal). Não estão na figura; só contorno e nome.")
area(bai, "0,0,0,0", borda=TINTA, largura=0.2)
rotulo(bai, '"NM_BAIRRO"', 7.0, "#555555")
rede = vetor(CTX, "rede_osm_cruzamento", "rede OSM do cruzamento (4.271 trechos, pontes separadas)",
             "A rede inteira do produto (todas as linhas, sem filtro), copiada para o contexto: é sobre ela que a interrupção foi "
             "calculada. Fica fora do arquivo do produto para que ele seja aberto uma vez só e continue idêntico ao original.")
linha(rede, "#7a7a7a", 0.5)
det = vetor(CTX, "aux_trechos_1252_detalhe", "AUX · 116 trechos por fração dentro da mancha",
            "Auxiliar, não é produto: os 116 trechos coloridos pela fração do comprimento dentro da mancha de 1.252 cm. "
            "Vermelho-claro = menos de 25 % dentro (17 trechos): os primeiros a olhar.")
faixas = [(0, 0.25, "#f4a582", "< 25 % dentro"), (0.25, 0.75, "#d6604d", "25–75 % dentro"), (0.75, 1.01, "#67001f", "> 75 % dentro")]
r = QgsGraduatedSymbolRenderer("fracao_dentro_1252", [QgsRendererRange(a, b, QgsLineSymbol.createSimple(
    {"color": cor, "width": "0.9", "width_unit": "MM"}), rot) for a, b, cor, rot in faixas])
det.setRenderer(r)
rotulo(det, "round(\"dentro_m_1252\") || ' m · ' || \"cota_entra\" || CASE WHEN \"ponte\" THEN ' · ponte' ELSE '' END", 6.5)
ped = vetor(CTX, "aux_trechos_1252_pedaco_dentro", "AUX · pedaço de cada trecho dentro da mancha de 1.252 cm",
            "Auxiliar, não é produto: só a parte do trecho que fica dentro da mancha.")
linha(ped, "#00e5ff", 1.6)
mobd = vetor(CTX, "aux_mobilidade_distancia_manchas", "AUX · nomes e distâncias dos 9 pontos às manchas",
             "Auxiliar, não é produto: rótulo com o nome, a primeira cota em que o ponto fica dentro e a distância à mancha de 833 cm.")
mobd.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol.createSimple({"name": "circle", "color": "0,0,0,0",
                                                                        "outline_style": "no", "size": "0.1"})))
rotulo(mobd, "\"nome\" || '\\n' || CASE WHEN \"primeira_cota_dentro\" > 0 THEN 'dentro desde ' || \"primeira_cota_dentro\" || ' cm' "
             "ELSE 'fora até 1.252 cm' END || ' · a ' || round(\"dist_mancha_833_m\", 1) || ' m da mancha de 833'", 7.0)
sat = QgsRasterLayer("type=xyz&zmin=0&zmax=20&url=https://mt1.google.com/vt/lyrs%3Ds%26x%3D{x}%26y%3D{y}%26z%3D{z}",
                     "Google Satellite", "wms")
p.addMapLayer(sat, False)
nota(sat, "Imagem de satélite de fundo (XYZ), a mesma dos pacotes anteriores. Requer internet; data da imagem não informada: "
          "serve para ver ruas, pontes e margens, não para datar nada.", "XYZ mt1.google.com lyrs=s")

# ---------------------------------------------------------------- árvore
g_conf = grupo("conferir · auxiliares (não estão na figura)", [(mobd, True), (ped, False), (det, False), (rede, False), (bai, False)])
g_fig = grupo("figura 8.4 · mesma ordem e simbologia", [(lim, True), (mob, True), (ubs, True), (esc, True), (dnit_in, True),
                                                       (tre, True), (dnit, True), (osm, True), (agua, True)]
              + [(m, True) for m in manchas] + [(mun, True)])
g_sat = grupo("fundo · satélite (desligado)", [(sat, True)], ligado=False)


# ---------------------------------------------------------------- temas
def tema(nome, ligar):
    for no in raiz.findLayers():
        no.setItemVisibilityChecked(no.layer() in ligar or no.layer() in g_fig_camadas)
    for g in (g_conf, g_fig, g_sat):
        g.setItemVisibilityChecked(any(n.layer() in ligar or n.layer() in g_fig_camadas for n in g.findLayers()))
    p.mapThemeCollection().insert(nome, QgsMapThemeCollection.createThemeFromCurrentState(raiz, QgsLayerTreeModel(raiz)))


g_fig_camadas = {n.layer() for n in g_fig.findLayers()}
tema("1 · figura 8.4 como no livro", set())
tema("2 · trechos: o que está dentro da mancha", {ped, det, rede})
tema("3 · trechos sobre o satélite", {ped, det, sat})
tema("4 · mobilidade: nomes e distâncias", {mobd})
tema("5 · mobilidade sobre o satélite", {mobd, sat})
p.mapThemeCollection().applyTheme("4 · mobilidade: nomes e distâncias", raiz, QgsLayerTreeModel(raiz))  # abre como a figura + nomes

p.viewSettings().setDefaultViewExtent(QgsReferencedRectangle(JANELA, p.crs()))


def gravar_canvas(doc):  # vista inicial fixa (headless não grava <mapcanvas> sozinho)
    ms = QgsMapSettings(); ms.setDestinationCrs(p.crs()); ms.setOutputSize(QSize(1000, 1280)); ms.setExtent(JANELA)
    no = doc.createElement("mapcanvas"); no.setAttribute("name", "theMapCanvas"); no.setAttribute("annotationsVisible", "1")
    doc.elementsByTagName("qgis").item(0).appendChild(no); ms.writeXml(no, doc)


p.writeProject.connect(gravar_canvas)
print("camadas:", len(p.mapLayers()))
assert p.write(str(proj))
print("gravado", proj)
app.exitQgis()
