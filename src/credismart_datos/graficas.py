"""Estilo común de las gráficas (paleta validada para daltonismo, marcas finas, ejes discretos)."""
from __future__ import annotations

import matplotlib.pyplot as plt

from .config import FIGURAS

AZUL, NARANJA, AQUA, AMARILLO, MAGENTA, VERDE, VIOLETA, ROJO = "#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"
GRIS, GRIS_CLARO = "#9c9c9c", "#e7e7e7"
TINTA, TINTA_2 = "#191919", "#666666"
NIVEL = {"ALTO": "#dc3c3d", "MEDIO": "#fbb315", "BAJO": "#0aac23"}
SERIES = [AZUL, NARANJA, AQUA, AMARILLO, MAGENTA, VERDE, VIOLETA, ROJO]


def estilo() -> None:
    plt.rcParams.update({
        "figure.dpi": 110, "savefig.dpi": 160, "figure.facecolor": "white", "axes.facecolor": "white",
        "axes.edgecolor": "#c2c2c2", "axes.labelcolor": TINTA_2, "axes.titlecolor": TINTA, "axes.titlesize": 12, "axes.titleweight": "bold",
        "axes.labelsize": 10, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.color": GRIS_CLARO,
        "grid.linewidth": 0.6, "xtick.color": TINTA_2, "ytick.color": TINTA_2, "xtick.labelsize": 9, "ytick.labelsize": 9,
        "legend.frameon": False, "axes.axisbelow": True, "legend.fontsize": 9, "font.family": "DejaVu Sans", "lines.linewidth": 2,
    })


def guardar(fig, nombre: str) -> None:
    FIGURAS.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(FIGURAS / f"{nombre}.png", bbox_inches="tight")


def barras_tasa(ax, etiquetas, tasas, color=AZUL, base=None, formato="{:.1f} %"):
    """Barras horizontales de tasa de atraso con la tasa global como referencia."""
    posiciones = range(len(etiquetas))
    ax.barh(list(posiciones), [100 * t for t in tasas], color=color, height=0.6)
    for y, t in zip(posiciones, tasas):
        ax.text(100 * t + 0.4, y, formato.format(100 * t), va="center", fontsize=9, color=TINTA)
    ax.set_yticks(list(posiciones), etiquetas)
    ax.invert_yaxis()
    ax.grid(axis="y", visible=False)
    if base is not None:
        ax.axvline(100 * base, color=TINTA_2, linewidth=1, linestyle="--")
        ax.text(100 * base, len(etiquetas) - 0.45, f" global {100 * base:.1f} %", fontsize=8, color=TINTA_2, ha="left", va="center")
    ax.set_xlabel("% de cuotas con más de 7 días de atraso")
