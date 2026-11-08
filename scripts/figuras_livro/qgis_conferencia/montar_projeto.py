"""Projeto do QGIS de conferência das figuras pendentes do livro (rodada A24), passo 2: monta um .qgz NOVO.

Roda no Python do QGIS (no WSL: python-qgis-ltr.bat do Windows via powershell). Não abre nem grava nenhum
.qgz existente: para se o destino já existir. Camadas SOMENTE LEITURA, caminhos relativos ao projeto:
  ./dados_conferencia_livro/<gpkg do passo 1>   (camadas e tabelas dos ativos)
  ./dados/imagens_sentinel/imagem-radar-vv-db_sentinel1-rtc_<data>_10m.tif   (radar das cenas do IN23, se houver)
Fundo: Google Satellite (XYZ), a mesma camada já registrada no projeto v6.

Grupos = figura que as camadas liberam; um tema de mapa por grupo. CRS do projeto EPSG:31981.
Uso: python montar_projeto.py PROJETO_NOVO.qgz
"""
import os
import sys
from pathlib import Path

from osgeo import gdal
from qgis.core import (QgsApplication, QgsProject, QgsVectorLayer, QgsRasterLayer, QgsCoordinateReferenceSystem,
                       QgsFillSymbol, QgsLineSymbol, QgsSingleSymbolRenderer, QgsCategorizedSymbolRenderer,
                       QgsRendererCategory, QgsGraduatedSymbolRenderer, QgsRendererRange, QgsPalLayerSettings,
                       QgsTextFormat, QgsTextBufferSettings, QgsVectorLayerSimpleLabeling, QgsLayerNotesUtils,
                       QgsLayerTreeModel, QgsMapThemeCollection, QgsLayerTreeGroup, QgsLayerTreeLayer,
                       QgsReferencedRectangle, QgsRectangle, QgsMapSettings, QgsContrastEnhancement,
                       QgsSingleBandGrayRenderer)
from qgis.PyQt.QtCore import QSize
from qgis.PyQt.QtGui import QColor

gdal.UseExceptions()
proj = Path(sys.argv[1]).resolve()
if proj.exists():
    raise SystemExit(f"já existe, não sobrescrevo: {proj}")
GPKG_NOME = "conferencia-livro_varias-fontes_2026-11-08_vetorial.gpkg"
D = proj.parent / "dados_conferencia_livro"
G = D / GPKG_NOME
if not G.exists():
    raise SystemExit(f"rode antes o passo 1 (juntar_camadas.py): falta {G}")
IMG = proj.parent / "dados" / "imagens_sentinel"
JANELA = QgsRectangle(486207, 6702568, 501359, 6710802)  # recorte urbano da sede (janela_m do PNG do IN16), EPSG:31981

QgsApplication.setPrefixPath(os.environ.get("QGIS_PREFIX_PATH", "/usr"), True)
app = QgsApplication([], False)
app.initQgis()
p = QgsProject.instance()
p.clear()
p.setCrs(QgsCoordinateReferenceSystem("EPSG:31981"))  # SIRGAS 2000 / UTM 21S, padrão do projeto
p.setTitle("Uruguaiana — conferência das camadas das figuras pendentes do livro (5.2, 5.4, 9.2, 9.3, 9.4) — 2026-11-08")
p.writeEntryBool("Paths", "/Absolute", False)
raiz = p.layerTreeRoot()


def nota(c, texto, origem):
    m = c.metadata(); m.setTitle(c.name()); m.setAbstract(texto); c.setMetadata(m)
    QgsLayerNotesUtils.setLayerNotes(c, f"<p>{texto}</p><p><i>{origem}</i></p>")


def vetor(camada, titulo, grupo, texto, filtro=None, ligado=True):
    c = QgsVectorLayer(f"{G}|layername={camada}", titulo, "ogr")
    assert c.isValid(), camada
    if c.isSpatial():
        assert c.crs().authid() == "EPSG:31981", (camada, c.crs().authid())
    if filtro:
        assert c.setSubsetString(filtro), filtro
    c.setReadOnly(True)
    p.addMapLayer(c, False)
    n = grupo.addLayer(c); n.setExpanded(False); n.setItemVisibilityChecked(ligado)
    nota(c, texto + " SOMENTE LEITURA.", f"dados_conferencia_livro/{GPKG_NOME}, camada {camada}" + (f", filtro {filtro}" if filtro else ""))
    return c


def preenchido(c, cor, borda="#333333", larg="0.3", alfa=255, estilo_borda="solid"):
    q = QColor(cor); q.setAlpha(alfa)
    c.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple(
        {"color": q.name(QColor.HexArgb), "outline_color": borda, "outline_width": larg, "outline_style": estilo_borda})))


def contorno(c, cor, larg="0.6", estilo="solid"):
    c.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple(
        {"style": "no", "outline_color": cor, "outline_width": larg, "outline_style": estilo})))


def rotulo(c, expr, cor="#000000", tam=8, ligado=True, prioridade=5):
    s = QgsPalLayerSettings(); s.fieldName = expr; s.isExpression = True; s.enabled = True
    s.priority = prioridade  # 0–10: na colisão, o rótulo do ativo vence o nome do bairro de referência
    f = QgsTextFormat(); f.setSize(tam); f.setColor(QColor(cor))
    b = QgsTextBufferSettings(); b.setEnabled(True); b.setSize(1.0); b.setColor(QColor("white")); f.setBuffer(b)
    s.setFormat(f)
    c.setLabeling(QgsVectorLayerSimpleLabeling(s)); c.setLabelsEnabled(ligado)


def categorias(c, campo, pares, borda="#555555"):
    cats = [QgsRendererCategory(v, QgsFillSymbol.createSimple({"color": cor, "outline_color": borda, "outline_width": "0.2"}), v)
            for v, cor in pares]
    c.setRenderer(QgsCategorizedSymbolRenderer(campo, cats))


# ---------------------------------------------------------------- grupos (o primeiro é desenhado por cima)
g_ref = raiz.addGroup("Referência")
g52 = raiz.addGroup("5.2 pirâmides")
g54 = raiz.addGroup("5.4 variação intraurbana")
g92 = raiz.addGroup("9.2 água por satélite")
g93 = raiz.addGroup("9.3 comparação de delimitações")
g94 = raiz.addGroup("9.4 exposição por bairro")
g_fundo = raiz.addGroup("Fundo")

# ---------------------------------------------------------------- referência
lim = vetor("ref_limite_municipal", "Limite municipal (IBGE)", g_ref, "Limite municipal da área de estudo (config/area_estudo.geojson).")
contorno(lim, "#000000", "0.8")
bai = vetor("ref_bairros_ibge_2022", "Bairros — Censo 2022 (IBGE)", g_ref, "Malha de bairros do Censo 2022 (26 bairros), só contorno e nome.")
contorno(bai, "#ffffff", "0.45")
rotulo(bai, '"NM_BAIRRO"', "#1f1f1f", 7.5, prioridade=0)

# ---------------------------------------------------------------- 5.2 pirâmides (PD03)
pd03 = vetor("pd03_piramide_etaria_tabela", "PD03 · pirâmide etária 1970–2022 (tabela)", g52,
             "PD03 — população por sexo e grupo quinquenal (SIDRA 200, 1552, 9514). Sem geometria: abrir a tabela de atributos.")

# ---------------------------------------------------------------- 5.4 variação intraurbana (PD07)
DIV5 = ["#b2182b", "#ef8a62", "#f0efec", "#67a9cf", "#2166ac"]  # mesma paleta dos mapas do estudo
REL = ["muito abaixo da média", "abaixo da média", "perto da média", "acima da média", "muito acima da média"]
pd07r = vetor("pd07_areas_comparaveis_2010_2022", "PD07 · variação relativa à média do município (classe_rel_pop)", g54,
              "PD07 — 148 áreas comparáveis 2010–2022; classe pela diferença em pontos percentuais entre a variação da área e a do "
              "município (±5 / ±15 p.p.). É a classificação da figura candidata F0468.")
categorias(pd07r, "classe_rel_pop", list(zip(REL, DIV5)))
rotulo(pd07r, "format_number(\"var_pop_pct\", 0) || ' %'", "#000000", 6, ligado=False)
pd07a = vetor("pd07_areas_comparaveis_2010_2022", "PD07 · variação absoluta da população (classe_mudanca)", g54,
              "PD07 — classe pela variação % da própria área (perda forte < −20 %, perda −20 a −5 %, estável ±5 %, ganho, ganho forte > +20 %).",
              ligado=False)
categorias(pd07a, "classe_mudanca", list(zip(["perda forte", "perda", "estável", "ganho", "ganho forte"], DIV5)))

# ---------------------------------------------------------------- 9.2 água por satélite (IN23, IN20)
ret = vetor("in23_retangulo_area_urbana_sgb", "Retângulo da área urbana do SGB (base de area_km2)", g92,
            "Área urbana que o SGB declara mapear (71,4 km²). O area_km2 das camadas do IN23 é medido aqui dentro, só do lado brasileiro.")
contorno(ret, "#ffd400", "0.6", "dash")
in20 = vetor("in20_curva_nivel_area_tabela", "IN20 · curva nível × área alagada (tabela)", g92,
             "IN20 — pontos da curva crescente nível da régua × área alagada ajustada, antes e depois da cheia de outubro de 2026, "
             "por sensor e definição (A1, A2). Sem geometria.")
cam23 = vetor("in23_inundacao_em_terra", "x", g92, "x")  # só para ler as datas
datas = sorted({(f["data"], f["nivel_regua_cm"]) for f in cam23.getFeatures()})
p.removeMapLayer(cam23.id())
ultima = None
for data, nivel in datas:
    sg = g92.addGroup(f"cena {data} · régua {nivel:.0f} cm")
    filtro = f"\"data\" = '{data}'"
    t = vetor("in23_inundacao_em_terra", f"IN23 · inundação em terra {data}", sg,
              "IN23 — água fora do leito de referência ligada ao rio (Sentinel-1 RTC, 10 m).", filtro)
    preenchido(t, "#e31a1c", "#e31a1c", "0.2", 150)
    l = vetor("in23_agua_ligada_ao_rio", f"IN23 · água ligada ao rio {data}", sg,
              "IN23 — toda a água ligada ao leito principal (inclui o rio).", filtro)
    contorno(l, "#00e5ff", "0.4")
    a = vetor("in23_agua_total", f"IN23 · água total {data}", sg,
              "IN23 — toda a água classificada na cena, ligada ou não ao rio.", filtro, ligado=False)
    preenchido(a, "#1f78b4", "#1f78b4", "0.1", 110)
    tif = IMG / f"imagem-radar-vv-db_sentinel1-rtc_{data}_10m.tif"
    if tif.exists():
        r = QgsRasterLayer(str(tif), f"radar VV (dB) {data}", "gdal")
        assert r.isValid(), tif
        ren = QgsSingleBandGrayRenderer(r.dataProvider(), 1)
        ce = QgsContrastEnhancement(r.dataProvider().dataType(1))
        ce.setContrastEnhancementAlgorithm(QgsContrastEnhancement.StretchToMinimumMaximum)
        ce.setMinimumValue(-25.0); ce.setMaximumValue(0.0)  # água lisa escura (< −15 dB)
        ren.setContrastEnhancement(ce); r.setRenderer(ren)
        p.addMapLayer(r, False); n = sg.addLayer(r); n.setItemVisibilityChecked(False)
        nota(r, "Imagem de radar Sentinel-1 RTC, VV em dB (−25 a 0), da mesma cena. Já registrada no projeto v6. SOMENTE LEITURA.",
             f"dados/imagens_sentinel/{tif.name}")
    sg.setExpanded(False)
    ultima = sg
for sg in g92.children():  # abre só na cena de maior nível (a do pico de outubro); as outras ficam desligadas
    if isinstance(sg, QgsLayerTreeGroup):
        sg.setItemVisibilityChecked(sg is ultima)

# Pontos cinza da figura 9.2 ("cenas boas já existentes"): IN19 (radar 2017–2024, A25), IN32 (óptico 2017–2024) e IN33
# (cenas novas 2016–2026, radar e óptico), A26. Um subgrupo por ativo e sensor: a camada filtrada na cena de maior nível
# (troque a data no filtro para conferir outra), a camada inteira desligada para a tabela e a imagem da mesma cena.
def subgrupo_cenas(prefixo, ativo, sensor, titulo, descricao):
    g = g92.addGroup(titulo)
    tmp = vetor(f"{prefixo}_inundacao_em_terra", "x", g, "x")  # só para achar a cena de maior nível
    cenas = [(f["data"], f["nivel_regua_cm"]) for f in tmp.getFeatures()]  # featureCount() dá -1 antes da leitura
    n_cenas = len(cenas)
    d, nivel = max(cenas, key=lambda t: t[1])
    p.removeMapLayer(tmp.id())
    filtro = f"\"data\" = '{d}'"
    t = vetor(f"{prefixo}_inundacao_em_terra", f"{ativo} · inundação em terra {d} (régua {nivel:.0f} cm)", g,
              f"{ativo} — {descricao}: água fora do leito ligada ao rio na cena de maior nível. Para outra cena, troque a data "
              "no filtro (clique direito › Filtrar).", filtro)
    preenchido(t, "#ff7f00", "#ff7f00", "0.2", 150)
    l = vetor(f"{prefixo}_agua_ligada_ao_rio", f"{ativo} · água ligada ao rio {d}", g, f"{ativo} — toda a água ligada ao leito principal.", filtro)
    contorno(l, "#00e5ff", "0.4")
    todas = vetor(f"{prefixo}_inundacao_em_terra", f"{ativo} · inundação em terra, todas as {n_cenas} cenas (tabela)", g,
                  f"{ativo} — uma feição por cena boa com inundação em terra. Use a tabela de atributos.", ligado=False)
    preenchido(todas, "#ff7f00", "#ff7f00", "0.1", 40)
    if sensor == "radar":
        tif = IMG / f"imagem-radar-vv-db_sentinel1-rtc_{d}_10m.tif"
        rot, txt = f"radar VV (dB) {d}", "Imagem de radar Sentinel-1 RTC, VV em dB (−25 a 0), da mesma cena."
    else:
        tif = IMG / f"imagem-cornatural-b04b03b02_sentinel2-l2a_{d}_10m.tif"
        rot, txt = f"óptico cor natural {d}", "Imagem Sentinel-2 L2A em cor natural (B04-B03-B02), da mesma cena."
    if tif.exists():
        r = QgsRasterLayer(str(tif), rot, "gdal")
        assert r.isValid(), tif
        if sensor == "radar":
            ren = QgsSingleBandGrayRenderer(r.dataProvider(), 1)
            ce = QgsContrastEnhancement(r.dataProvider().dataType(1))
            ce.setContrastEnhancementAlgorithm(QgsContrastEnhancement.StretchToMinimumMaximum)
            ce.setMinimumValue(-25.0); ce.setMaximumValue(0.0)
            ren.setContrastEnhancement(ce); r.setRenderer(ren)
        p.addMapLayer(r, False); n = g.addLayer(r); n.setItemVisibilityChecked(False)
        nota(r, txt + " Já registrada no projeto v6. SOMENTE LEITURA.", f"dados/imagens_sentinel/{tif.name}")
    else:
        print(f"aviso: sem imagem para {ativo} {d} ({tif.name})")
    g.setExpanded(False)
    g.setItemVisibilityChecked(False)  # o tema 9.2 abre na cheia de outubro; ligue o subgrupo para comparar
    print(f"{ativo} {sensor}: {n_cenas} cenas, maior nível {d} ({nivel:.0f} cm), imagem {'sim' if tif.exists() else 'não'}")


subgrupo_cenas("in19", "IN19", "radar", "IN19 · cenas de radar 2017–2024 (pontos cinza)", "cenas boas de radar 2017–2024 na área urbana")
subgrupo_cenas("in32", "IN32 óptico", "optico", "IN32 · cenas ópticas 2017–2024 (pontos cinza)", "cenas boas do Sentinel-2 2017–2024 na área urbana")
subgrupo_cenas("in33_radar", "IN33 radar", "radar", "IN33 · cenas novas de radar 2016–2026 (pontos cinza)", "cenas novas boas de radar 2016–2026")
subgrupo_cenas("in33_optico", "IN33 óptico", "optico", "IN33 · cenas novas ópticas 2016–2026 (pontos cinza)", "cenas novas boas do Sentinel-2 2016–2026")

# ---------------------------------------------------------------- 9.3 comparação de delimitações (IN14, IN15, IN16)
m1252 = vetor("in16_manchas_sgb_cumulativas", "IN16 · mancha SGB até 1.252 cm (cumulativa, no limite)", g93,
              "Mancha cumulativa (união das cotas ≤ 1.252 cm) recortada no limite municipal, como na figura.", "\"cota_cm\" = 1252")
preenchido(m1252, "#54278f", "#54278f", "0.3", 90)
setr = vetor("in16_setorizacao_risco_sgb_2014", "IN16 · setorização de risco SGB (2014) — S1–S4", g93,
             "Setores de risco do SGB (levantamento de 2014).")
contorno(setr, "#d95f02", "0.9")
rotulo(setr, '"rotulo"', "#d95f02", 9)
aris = vetor("in16_areas_de_risco_ibge_2018", "IN16 · áreas de risco IBGE (2018) — A1–A3", g93,
             "Áreas de risco da BATER (IBGE 2018), base territorial do Censo 2010.")
contorno(aris, "#1b7837", "0.8", "dash")
rotulo(aris, '"rotulo"', "#1b7837", 9)
fep = vetor("in16_area_atingida_fepam_2024_municipio", "IN16 · área diretamente atingida FEPAM (maio 2024)", g93,
            "FEPAM — área diretamente atingida em maio de 2024, só a parte dentro do limite municipal.")
contorno(fep, "#c51b7d", "0.7", "dash dot")
fepc = vetor("in16_area_atingida_fepam_2024_cidade", "IN14/IN15 · FEPAM 2024 só na cidade", g93,
             "A mesma área cortada pelos setores de 2022 urbanos do distrito-sede (linha 'na cidade' das tabelas).", ligado=False)
preenchido(fepc, "#c51b7d", "#c51b7d", "0.3", 70)
cum = vetor("in16_manchas_sgb_cumulativas", "Manchas SGB cumulativas 833 / 952 / 1.205 / 1.252 cm (no limite)", g93,
            "As quatro manchas cumulativas recortadas no limite (as tabelas medem a área sem esse recorte).", ligado=False)
cum.setRenderer(QgsCategorizedSymbolRenderer("cota_cm", [
    QgsRendererCategory(v, QgsFillSymbol.createSimple({"color": cor, "outline_style": "no"}), f"{v} cm")
    for v, cor in ((1252, "#cbc9e2"), (1205, "#9e9ac8"), (952, "#756bb1"), (833, "#54278f"))]))
lin = vetor("in14_in15_delimitacoes_por_linha", "IN14/IN15 · uma feição por linha das tabelas", g93,
            "Oito polígonos, um por linha das tabelas IN15 (contagem) e IN14 (três métodos, colunas in14_*), com area_km2 publicada, "
            "area_km2_recalculada e dif_area_km2. Use 'Selecionar' na tabela para ver cada delimitação.", ligado=False)
preenchido(lin, "#ffff00", "#000000", "0.4", 60)
t15 = vetor("in15_delimitacoes_contagem_tabela", "IN15 · delimitações oficiais × contagem (tabela)", g93, "IN15, como gravado.")
t14 = vetor("in14_tres_metodos_tabela", "IN14 · métodos de população exposta (tabela)", g93, "IN14, como gravado.")

# ---------------------------------------------------------------- 9.4 exposição por bairro (IN10)
b10 = vetor("in10_bairros_expostos_por_cota", "IN10 · endereços expostos por bairro, mancha de 1.252 cm", g94,
            "IN10 ligado aos bairros pelo nome: colunas posicao_/enderecos_/pop_estimada_/pct_do_bairro_exposto_ por cota. "
            "Bairro sem linha na tabela = sem endereço exposto. A linha '(sem bairro — setor rural)' não tem polígono.")
fx = [(0.5, 25, "#fee5d9"), (25, 75, "#fcae91"), (75, 150, "#fb6a4a"), (150, 1e6, "#cb181d")]
b10.setRenderer(QgsGraduatedSymbolRenderer("enderecos_1252", [
    QgsRendererRange(lo, hi, QgsFillSymbol.createSimple({"color": cor, "outline_color": "#444444", "outline_width": "0.25"}),
                     f"{lo:.0f}–{hi:.0f}" if hi < 1e5 else f"> {lo:.0f}") for lo, hi, cor in fx]))
rotulo(b10, "if(\"enderecos_1252\" > 0, \"NM_BAIRRO\" || '\\n' || to_string(\"enderecos_1252\") || ' end. · ' || "
       "format_number(\"pct_do_bairro_exposto_1252\", 1) || ' %', '')", "#000000", 7, prioridade=10)
m94 = vetor("in16_manchas_sgb_cumulativas", "Mancha SGB até 1.252 cm (contorno)", g94, "Borda da mancha cumulativa de 1.252 cm.",
            "\"cota_cm\" = 1252")
contorno(m94, "#54278f", "0.7")
t10 = vetor("in10_bairros_expostos_tabela", "IN10 · bairros expostos por cota (tabela)", g94, "IN10, como gravado (cumulativo).")

# ---------------------------------------------------------------- fundo (mesma camada registrada no v6)
sat = QgsRasterLayer("type=xyz&zmin=0&zmax=20&url=https://mt1.google.com/vt/lyrs%3Ds%26x%3D{x}%26y%3D{y}%26z%3D{z}",
                     "Google Satellite", "wms")
assert sat.isValid()
p.addMapLayer(sat, False); g_fundo.addLayer(sat)
nota(sat, "Imagem de satélite de fundo (XYZ), a mesma do projeto uruguaiana_inundacao_2026-10-21_v6. Requer internet; data da imagem "
          "não informada pelo serviço: não usar para conferir datas.", "XYZ mt1.google.com lyrs=s")

# ---------------------------------------------------------------- temas: um por figura
def folhas(g):
    for f in g.children():
        if isinstance(f, QgsLayerTreeGroup):
            yield from folhas(f)
        else:
            yield f


def tema(nome, grupo_aberto):
    for g in raiz.children():
        g.setItemVisibilityChecked(g.name() in ("Referência", "Fundo", grupo_aberto))
    p.mapThemeCollection().insert(nome, QgsMapThemeCollection.createThemeFromCurrentState(raiz, QgsLayerTreeModel(raiz)))
    print(nome, "→", sorted(c.name() for c in raiz.checkedLayers()))


FIGS = ["5.2 pirâmides", "5.4 variação intraurbana", "9.2 água por satélite", "9.3 comparação de delimitações", "9.4 exposição por bairro"]
for f in FIGS:
    tema(f, f)
p.mapThemeCollection().applyTheme("9.3 comparação de delimitações", raiz, QgsLayerTreeModel(raiz))
for g in raiz.children():
    g.setExpanded(g.name() in FIGS)
for c in p.mapLayers().values():
    if isinstance(c, QgsVectorLayer):
        assert c.readOnly(), c.name()
p.viewSettings().setDefaultViewExtent(QgsReferencedRectangle(JANELA, p.crs()))


def gravar_canvas(doc):  # vista inicial fixa (headless não grava <mapcanvas> sozinho)
    ms = QgsMapSettings(); ms.setDestinationCrs(p.crs()); ms.setOutputSize(QSize(1600, 1000)); ms.setExtent(JANELA)
    no = doc.createElement("mapcanvas"); no.setAttribute("name", "theMapCanvas"); no.setAttribute("annotationsVisible", "1")
    doc.elementsByTagName("qgis").item(0).appendChild(no); ms.writeXml(no, doc)


p.writeProject.connect(gravar_canvas)
print("camadas:", len(p.mapLayers()))
assert p.write(str(proj))
print("gravado", proj)
app.exitQgis()
