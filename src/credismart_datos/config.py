"""Carga de la configuración y rutas del proyecto."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[2]
DATOS = RAIZ / "data"
RAW = DATOS / "raw"
SALIDAS = RAIZ / "salidas"
FIGURAS = SALIDAS / "figuras"
SQL = Path(__file__).resolve().parent / "sql"


@dataclass(frozen=True)
class Config:
    crudo: dict

    @property
    def semilla(self) -> int:
        return int(self.crudo["semilla"])

    @property
    def inicio(self) -> date:
        return date.fromisoformat(self.crudo["ventana"]["inicio"])

    @property
    def corte(self) -> date:
        return date.fromisoformat(self.crudo["ventana"]["corte_datos"])

    @property
    def inicio_prueba(self) -> date:
        return date.fromisoformat(self.crudo["ventana"]["inicio_prueba"])

    def __getitem__(self, clave: str):
        return self.crudo[clave]


def cargar_config(ruta: Path | None = None) -> Config:
    ruta = ruta or (RAIZ / "config.yaml")
    with open(ruta, encoding="utf-8") as archivo:
        return Config(yaml.safe_load(archivo))


def asegurar_carpetas() -> None:
    for carpeta in (RAW, SALIDAS, FIGURAS):
        carpeta.mkdir(parents=True, exist_ok=True)
