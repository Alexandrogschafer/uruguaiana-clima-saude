"""
Padrão visual único das figuras do livro.

- Tamanho: paisagem, 16 x 9 cm (padrão) ou 16 x 10 cm.
- Saída: PNG a 300 dpi e PDF vetorial com o mesmo nome.
- Paleta: derivada dos tokens de css/paineis.css (tema claro). A conferência
  para daltonismo está em conferir_paleta(): simulação de Machado et al.
  (2009), severidade 1, para protanopia, deuteranopia e tritanopia, com a
  distância ΔE76 em CIELAB entre os pares de cores categóricas.
- Regra: cor nunca é o único portador de informação. Toda série leva rótulo
  direto, marcador ou tracejado próprio (ver MARCADORES e TRACOS).
- Sem título dentro da imagem. A fonte do dado vai como nota curta no rodapé
  (rodape()). Eixos com unidade. Fundo branco e grade leve só no eixo y.

A fonte tipográfica é a Plus Jakarta Sans dos painéis (fonts/, OFL). O
arquivo é woff2 e o matplotlib não lê woff2, então ele é convertido para TTF
num diretório temporário fora do repositório. Se a conversão falhar, a figura
sai em DejaVu Sans e um aviso vai para o log.
"""

from __future__ import annotations

import logging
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
ALTURAS_CM = (9.0, 10.0)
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
}
# Ordem das séries categóricas (conferida em conferir_paleta()).
CATEGORICAS = [CORES["primaria"], CORES["laranja"], CORES["tinta"], CORES["amarelo"]]
MARCADORES = ["o", "s", "^", "D"]
TRACOS = ["-", "--", ":", "-."]

TAM_TEXTO = 7.5
TAM_RODAPE = 6.0

_FONTE_OK: bool | None = None


def _registrar_fonte() -> str:
    """Converte a Plus Jakarta Sans (woff2) para TTF e registra; devolve o nome da família."""
    global _FONTE_OK
    woff2 = RAIZ / "fonts" / "plus-jakarta-sans" / "plus-jakarta-sans_latin-ext.woff2"
    destino = Path(tempfile.gettempdir()) / "climapampa_fontes" / "PlusJakartaSans.ttf"
    try:
        if not destino.exists():
            from fontTools.ttLib import TTFont

            destino.parent.mkdir(parents=True, exist_ok=True)
            f = TTFont(str(woff2))
            f.flavor = None
            f.save(str(destino))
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


def nova_figura(altura_cm: float = 9.0, nrows: int = 1, ncols: int = 1, **kw):
    """Figura paisagem 16 x altura cm; reserva a faixa do rodapé."""
    if altura_cm not in ALTURAS_CM:
        raise ValueError(f"altura deve ser uma de {ALTURAS_CM} cm")
    aplicar_padrao()
    fig, ax = plt.subplots(nrows, ncols, figsize=(LARGURA_CM * CM, altura_cm * CM), **kw)
    # rodapé ocupa ~0,55 cm na base
    fig.set_layout_engine("constrained", rect=(0, 0.55 / altura_cm, 1, 1 - 0.55 / altura_cm), h_pad=0.04, w_pad=0.04)
    return fig, ax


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
    """Grava PNG (300 dpi) e PDF com o mesmo nome. Sem bbox 'tight' para manter 16 x 9/10 cm."""
    saida.mkdir(parents=True, exist_ok=True)
    arqs = [saida / f"{nome}.png", saida / f"{nome}.pdf"]
    fig.savefig(arqs[0], dpi=DPI)
    fig.savefig(arqs[1])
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
