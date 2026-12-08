"""Arma y ejecuta los cuadernos de Jupyter a partir de las celdas en nb_*.py (así quedan versionados como código)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import nbformat
from nbclient import NotebookClient

RAIZ = Path(__file__).resolve().parents[1]


def cargar(nombre: str):
    spec = importlib.util.spec_from_file_location(nombre, RAIZ / "scripts" / f"{nombre}.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo.CELDAS


def construir(modulo: str, destino: str) -> None:
    nb = nbformat.v4.new_notebook()
    nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
    for tipo, texto in cargar(modulo):
        nb.cells.append(nbformat.v4.new_markdown_cell(texto) if tipo == "md" else nbformat.v4.new_code_cell(texto))
    NotebookClient(nb, timeout=600, kernel_name="python3", resources={"metadata": {"path": str(RAIZ / "notebooks")}}).execute()
    nbformat.write(nb, RAIZ / "notebooks" / destino)
    print(f"notebooks/{destino} listo")


if __name__ == "__main__":
    objetivos = {"eda": ("nb_eda", "01_eda.ipynb"), "modelo": ("nb_modelo", "02_modelo.ipynb")}
    for clave in (sys.argv[1:] or list(objetivos)):
        construir(*objetivos[clave])
