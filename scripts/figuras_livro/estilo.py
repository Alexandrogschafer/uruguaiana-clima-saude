"""
Padrão visual único das figuras do livro.

- Tamanho: paisagem, 16 x 9 cm (padrão) ou 16 x 10 cm; 16 x 12 cm só quando a legenda
  de um mapa exige (rodada A37, figura 5.4).
- Saída: PNG a 300 dpi e PDF vetorial com o mesmo nome.
- Paleta: derivada dos tokens de css/paineis.css (tema claro). A conferência
  para daltonismo está em conferir_paleta(): simulação de Machado et al.
  (2009), severidade 1, para protanopia, deuteranopia e tritanopia, com a
  distância ΔE76 em CIELAB entre os pares de cores categóricas.
- Regra: cor nunca é o único portador de informação. Toda série leva rótulo
  direto, marcador ou tracejado próprio (ver MARCADORES e TRACOS).
- Sem título dentro da imagem. A fonte do dado vai como nota curta no rodapé
  (rodape()). Eixos com unidade. Fundo branco e grade leve só no eixo y.

A fonte tipográfica é a Plus Jakarta Sans dos painéis (fonts/, OFL), no
subconjunto latin (o latin-ext só traz os glifos extras do Leste Europeu e não
tem as minúsculas nem os acentos do português). O arquivo é woff2 variável
(eixo wght 200–800) e o matplotlib não lê woff2 nem escolhe instância de fonte
variável, então fontTools.varLib.instancer gera duas instâncias estáticas em
TTF, regular (wght 400) e negrito (wght 700), num diretório temporário fora do
repositório. Glifos que o subconjunto não tem (≥, →) caem na DejaVu Sans, a
segunda da lista de famílias. Se a conversão falhar, a figura sai toda em
DejaVu Sans e um aviso vai para o log.
"""

from __future__ import annotations

import contextlib
import logging
import os
import tempfile
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib import font_manager  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2]
logger = logging.getLogger("figuras_livro.estilo")
logging.getLogger("fontTools").setLevel(logging.WARNING)  # subsetting do PDF é verboso

CM = 1 / 2.54
LARGURA_CM = 16.0
# 12 cm: mapa com encarte e legenda longa (rodada A37) ou figura agrupada de dois painéis;
# 15 cm: figura agrupada de três painéis (rodada A49: figura com mais de um painel conta como uma só,
# com numeração e legenda únicas)
ALTURAS_CM = (9.0, 10.0, 12.0, 15.0)
DPI = 300

# Tokens de css/paineis.css (tema claro) e css/paineis-componentes.css.
CORES = {
    "tinta": "#1F2B38",      # --ink
    "tinta2": "#54616F",     # --ink-secondary
    "grade": "#e3e7e1",      # --grid
    "base": "#c7cec9",       # --baseline
    "contexto": "#a9b2ae",   # --series-context
    "primaria": "#1B6E8A",   # --accent
    "azul": "#2a78d6",       # --series-blue
    "laranja": "#eb6834",    # --series-orange
    "verde": "#1baf7a",      # --series-aqua
    "destaque": "#B83A42",   # --rotulo
    "amarelo": "#fab219",    # --status-warning
    "fundo_suave": "#E3F0F5",  # --accent-soft
    # Hidrônimos nos mapas (rodada A23): a fonte não tem itálico, então rio, oceano e lagoa se
    # distinguem pela cor, com a mesma família e o mesmo peso dos demais rótulos. Contraste 6,9:1
    # sobre o halo branco e 4,6:1 direto sobre a água clara dos mapas.
    "hidronimo": "#1f5c99",
}
# Ordem das séries categóricas (conferida em conferir_paleta()).
CATEGORICAS = [CORES["primaria"], CORES["laranja"], CORES["tinta"], CORES["amarelo"]]
MARCADORES = ["o", "s", "^", "D"]
TRACOS = ["-", "--", ":", "-."]

TAM_TEXTO = 7.5
TAM_RODAPE = 6.0

_FONTE_OK: bool | None = None


# Lote 116: PDF reproduzível byte a byte. Duas fontes de carimbo de tempo: a /CreationDate que o Matplotlib grava no PDF
# (tirada em salvar() com metadata={"CreationDate": None}) e as datas created/modified da tabela head da fonte embutida,
# que o fontTools tira do relógio (ou de SOURCE_DATE_EPOCH, se definido) ao gravar a instância TTF e o subconjunto. A
# época fixa é 1980-01-01T00:00:00Z, piso do formato ZIP e valor convencional de builds reproduzíveis.
SOURCE_DATE_EPOCH_FIXO = "315532800"


@contextlib.contextmanager
def _epoca_fixa():
    """SOURCE_DATE_EPOCH fixo só durante o bloco; o valor anterior (ou a ausência) volta depois."""
    anterior = os.environ.get("SOURCE_DATE_EPOCH")
    os.environ["SOURCE_DATE_EPOCH"] = SOURCE_DATE_EPOCH_FIXO
    try:
        yield
    finally:
        if anterior is None:
            os.environ.pop("SOURCE_DATE_EPOCH", None)
        else:
            os.environ["SOURCE_DATE_EPOCH"] = anterior


def _data_fixa(ttf: Path) -> bool:
    """A instância em cache foi gravada com a época fixa (lote 116)? Instância antiga, com a data do relógio, é refeita."""
    from fontTools.misc.timeTools import epoch_diff
    from fontTools.ttLib import TTFont
    try:
        return TTFont(str(ttf), lazy=True)["head"].modified == int(SOURCE_DATE_EPOCH_FIXO) - epoch_diff
    except Exception:
        return False


SUBCONJUNTO_FONTE = "plus-jakarta-sans_latin.woff2"
PESOS_FONTE = {400: "Regular", 700: "Bold"}


def _instancia(woff2: Path, destino: Path, peso: int, estilo: str) -> None:
    """Instância estática da fonte variável no peso pedido, gravada como TTF."""
    from fontTools.ttLib import TTFont
    from fontTools.varLib import instancer

    f = instancer.instantiateVariableFont(TTFont(str(woff2)), {"wght": peso})
    f.flavor = None
    # nomes e peso explícitos: o matplotlib decide o negrito por usWeightClass e pelo estilo (name ID 2)
    familia = "Plus Jakarta Sans"
    nomes = f["name"]
    for nid, valor in ((1, familia), (2, estilo), (4, f"{familia} {estilo}"),
                       (6, f"PlusJakartaSans-{estilo}"), (16, familia), (17, estilo)):
        nomes.setName(valor, nid, 3, 1, 0x409)
    f["OS/2"].usWeightClass = peso
    f["OS/2"].fsSelection = (f["OS/2"].fsSelection & ~0b1100001) | (0b100000 if peso >= 700 else 0b1000000)
    f["head"].macStyle = 1 if peso >= 700 else 0
    destino.parent.mkdir(parents=True, exist_ok=True)
    with _epoca_fixa():  # lote 116: a data da head vai para a fonte embutida no PDF
        f.save(str(destino))


def _registrar_fonte() -> str:
    """Gera as instâncias regular e negrito da Plus Jakarta Sans (latin) e registra; devolve a família."""
    global _FONTE_OK
    woff2 = RAIZ / "fonts" / "plus-jakarta-sans" / SUBCONJUNTO_FONTE
    pasta = Path(tempfile.gettempdir()) / "climapampa_fontes"
    try:
        nome = None
        for peso, estilo in PESOS_FONTE.items():
            # nome do TTF leva subconjunto e peso: um TTF velho de outro subconjunto não é reaproveitado
            destino = pasta / f"PlusJakartaSans-{woff2.stem.split('_')[-1]}-{peso}.ttf"
            if not destino.exists() or destino.stat().st_mtime < woff2.stat().st_mtime or not _data_fixa(destino):
                _instancia(woff2, destino, peso, estilo)
            font_manager.fontManager.addfont(str(destino))
            nome = font_manager.FontProperties(fname=str(destino)).get_name()
        _FONTE_OK = True
        return nome
    except Exception as erro:  # sem a fonte, segue com a padrão
        logger.warning("fonte dos painéis indisponível (%s); usando DejaVu Sans", erro)
        _FONTE_OK = False
        return "DejaVu Sans"


def aplicar_padrao() -> None:
    familia = _registrar_fonte()
    plt.rcParams.update({
        "font.family": [familia, "DejaVu Sans"],
        "font.size": TAM_TEXTO,
        "axes.titlesize": TAM_TEXTO,
        "axes.labelsize": TAM_TEXTO,
        "xtick.labelsize": TAM_TEXTO - 0.5,
        "ytick.labelsize": TAM_TEXTO - 0.5,
        "legend.fontsize": TAM_TEXTO - 0.5,
        "legend.frameon": False,
        "axes.edgecolor": CORES["base"],
        "axes.labelcolor": CORES["tinta"],
        "axes.linewidth": 0.6,
        "xtick.color": CORES["tinta2"],
        "ytick.color": CORES["tinta2"],
        "xtick.major.width": 0.6,
        "ytick.major.width": 0.6,
        "xtick.major.size": 2.5,
        "ytick.major.size": 0,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "axes.grid.axis": "y",
        "grid.color": CORES["grade"],
        "grid.linewidth": 0.5,
        "axes.axisbelow": True,
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "savefig.facecolor": "white",
        "text.color": CORES["tinta"],
        "lines.linewidth": 1.3,
        "lines.markersize": 3.2,
        "pdf.fonttype": 42,  # texto como texto no PDF
        "axes.formatter.use_locale": False,
    })


def nova_figura(altura_cm: float = 9.0, nrows: int = 1, ncols: int = 1, mosaico=None, rodape_cm: float = 0.55, **kw):
    """Figura paisagem 16 x altura cm; reserva a faixa do rodapé.

    mosaico: lista de listas para plt.subplot_mosaic (devolve dict de eixos);
    width_ratios/height_ratios vão em kw.
    """
    if altura_cm not in ALTURAS_CM:
        raise ValueError(f"altura deve ser uma de {ALTURAS_CM} cm")
    aplicar_padrao()
    tam = (LARGURA_CM * CM, altura_cm * CM)
    if mosaico is not None:
        fig, ax = plt.subplot_mosaic(mosaico, figsize=tam, **kw)
    else:
        fig, ax = plt.subplots(nrows, ncols, figsize=tam, **kw)
    # rodapé ocupa ~0,55 cm na base
    fig.set_layout_engine("constrained", rect=(0, rodape_cm / altura_cm, 1, 1 - rodape_cm / altura_cm), h_pad=0.04, w_pad=0.04)
    return fig, ax


# ---------------------------------------------------------------- mapas
CRS_MAPA = "EPSG:31981"  # SIRGAS 2000 / UTM 21S, CRS de trabalho do projeto


def eixo_mapa(ax) -> None:
    """Eixo de mapa: proporção 1:1, sem ticks nem grade, moldura fina."""
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.grid(False)
    for lado in ("top", "right", "bottom", "left"):
        ax.spines[lado].set_visible(True)
        ax.spines[lado].set_color(CORES["base"])
        ax.spines[lado].set_linewidth(0.5)


def barra_escala(ax, km: float, pos=(0.04, 0.05)) -> None:
    """Barra de escala em km (o eixo precisa estar em metros, CRS projetado)."""
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    bx = x0 + pos[0] * (x1 - x0)
    by = y0 + pos[1] * (y1 - y0)
    m = km * 1000
    h = 0.012 * (y1 - y0)
    ax.add_patch(plt.Rectangle((bx, by), m / 2, h, facecolor=CORES["tinta"], edgecolor=CORES["tinta"], lw=0.5, zorder=20))
    ax.add_patch(plt.Rectangle((bx + m / 2, by), m / 2, h, facecolor="white", edgecolor=CORES["tinta"], lw=0.5, zorder=20))
    for xx, t in ((bx, "0"), (bx + m / 2, num(km / 2, 0) if km / 2 >= 1 else num(km / 2, 1)), (bx + m, f"{num(km, 0)} km")):
        ax.text(xx, by + 1.8 * h, t, ha="center", va="bottom", fontsize=TAM_TEXTO - 2, color=CORES["tinta"], zorder=20)


def seta_norte(ax, pos=(0.95, 0.90)) -> None:
    """Seta de norte (o norte da grade UTM coincide com o geográfico a menos de 1° aqui)."""
    ax.annotate("N", xy=pos, xytext=(pos[0], pos[1] - 0.09), xycoords="axes fraction", textcoords="axes fraction",
                ha="center", va="center", fontsize=TAM_TEXTO - 0.5, color=CORES["tinta"], fontweight="bold",
                arrowprops=dict(arrowstyle="-|>", color=CORES["tinta"], lw=0.8), zorder=20)


def nota_crs(ax, extra: str = "", pos=(0.99, 0.01)) -> None:
    ax.text(*pos, f"SIRGAS 2000 / UTM 21S (EPSG:31981){extra}", transform=ax.transAxes, ha="right", va="bottom",
            fontsize=TAM_TEXTO - 2.5, color=CORES["tinta2"], zorder=20)


def rodape(fig, texto: str) -> None:
    """Nota curta da fonte do dado, no canto inferior esquerdo."""
    fig.text(0.012, 0.012, texto, ha="left", va="bottom", fontsize=TAM_RODAPE, color=CORES["tinta2"])


def milhar(x, _pos=None) -> str:
    """Separador de milhar com ponto e decimal com vírgula (pt-BR)."""
    if abs(x - round(x)) < 1e-9:
        return f"{int(round(x)):,}".replace(",", ".")
    return f"{x:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")


def num(x, casas: int = 1) -> str:
    return f"{x:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def salvar(fig, saida: Path, nome: str) -> list[Path]:
    """Grava PNG (300 dpi) e PDF com o mesmo nome. Sem bbox 'tight' para manter 16 x 9/10 cm.

    Lote 116: o PDF sai sem /CreationDate e com SOURCE_DATE_EPOCH fixo durante a gravação (datas da fonte embutida),
    para ser reproduzível byte a byte. O PNG não muda (já reproduzia)."""
    # ATENÇÃO (lotes 128 a 130): o constrained_layout de nova_figura NÃO é idempotente. Cada gravação resolve a
    # disposição de novo, partindo do estado deixado pela anterior, e uma segunda resolução da mesma figura desloca
    # os eixos (na 2.3, x0 de 0,08929 para 0,09093).
    # - Por isso NINGUÉM deve acrescentar draw(), tight_layout() ou uma gravação a mais com o motor ligado antes ou
    #   entre as duas gravações abaixo: isso muda os bytes de figura congelada em 10_figuras_livro/.
    # - O PNG congelado vem da PRIMEIRA resolução e o PDF congelado da SEGUNDA, por efeito desta ordem de gravação.
    #   Trocar a ordem (PDF antes do PNG) muda os bytes do PDF, e também do PNG.
    # - Mesmo sem nada disso, a resolução varia 1 ulp com o estado da memória do processo (lote 128), e o PNG da
    #   2.3 às vezes sai com 2 pixels de 1 unidade; a conferência tolera isso (conferencia.comparar_figura, lote 130).
    # - Existe saída determinística: o patch do lote 129 resolve uma vez por formato, arredonda a posição dos eixos a
    #   1e-9 e desliga o motor. NÃO foi adotada porque troca 21 PNG e 52 PDF e muda o desenho de 31 figuras; adotá-la
    #   exige recongelar e reconferir no mapa, decisão do responsável.
    saida.mkdir(parents=True, exist_ok=True)
    arqs = [saida / f"{nome}.png", saida / f"{nome}.pdf"]
    fig.savefig(arqs[0], dpi=DPI)
    with _epoca_fixa():
        fig.savefig(arqs[1], metadata={"CreationDate": None})
    plt.close(fig)
    return arqs


# ---------------------------------------------------------------- daltonismo
_MACHADO = {
    "protanopia": np.array([[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216],
                            [-0.003882, -0.048116, 1.051998]]),
    "deuteranopia": np.array([[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413],
                              [-0.011820, 0.042940, 0.968881]]),
    "tritanopia": np.array([[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602],
                            [0.004733, 0.691367, 0.303900]]),
}


def _hex_lin(h: str) -> np.ndarray:
    c = np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)]) / 255
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _lin_lab(rgb: np.ndarray) -> np.ndarray:
    rgb = np.clip(rgb, 0, 1)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = m @ rgb / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.array([116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])])


def conferir_paleta(cores: list[str] | None = None) -> dict:
    """ΔE76 mínimo entre pares das cores categóricas, na visão normal e simulada."""
    cores = cores or CATEGORICAS
    out = {}
    for nome, m in [("normal", np.eye(3))] + list(_MACHADO.items()):
        labs = [_lin_lab(m @ _hex_lin(c)) for c in cores]
        pares = [(cores[i], cores[j], float(np.linalg.norm(labs[i] - labs[j])))
                 for i in range(len(cores)) for j in range(i + 1, len(cores))]
        out[nome] = min(pares, key=lambda p: p[2])
    return out


if __name__ == "__main__":
    for visao, (a, b, d) in conferir_paleta().items():
        print(f"{visao:13s} par mais próximo {a} × {b}: ΔE = {d:.1f}")
