from __future__ import annotations
from pathlib import Path
import matplotlib.pyplot as plt

PALETTE = {"none": "#8B93A3", "implicit": "#4FC3E8", "explicit": "#F5A623",
           "good": "#2E9E7B", "bad": "#E1635A"}


def apply_style() -> None:
    plt.rcParams.update({
        "figure.figsize": (8, 4.5), "figure.dpi": 120,
        "font.family": "monospace", "axes.spines.top": False,
        "axes.spines.right": False, "axes.grid": True,
        "grid.alpha": 0.25, "axes.titleweight": "bold",
    })


def save(fig, name: str) -> Path:
    out = Path(__file__).resolve().parent.parent / "outputs"
    out.mkdir(exist_ok=True)
    path = out / name
    fig.savefig(path, bbox_inches="tight")
    return path
