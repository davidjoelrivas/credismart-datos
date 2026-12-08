"""Orquestador: corre todo el proceso en orden, registra cada paso y reintenta el que falle.

    python -m credismart_datos.pipeline            # todo, desde generar los datos
    python -m credismart_datos.pipeline --desde etl

Es idempotente: con la misma semilla y la misma configuración, dos corridas dejan exactamente los mismos resultados.
"""
from __future__ import annotations

import argparse
import logging
import time

from . import etl, features, generador, modelo, puntuar, valor
from .config import SALIDAS, asegurar_carpetas

PASOS = [
    ("generar", generador.main),
    ("etl", etl.ejecutar),
    ("features", features.ejecutar),
    ("modelo", modelo.ejecutar),
    ("valor", valor.ejecutar),
    ("puntuar", puntuar.ejecutar),
]


def correr(desde: str = "generar", reintentos: int = 2) -> None:
    asegurar_carpetas()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)s  %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(SALIDAS / "pipeline.log", encoding="utf-8")])
    nombres = [n for n, _ in PASOS]
    for nombre, paso in PASOS[nombres.index(desde):]:
        for intento in range(1, reintentos + 2):
            inicio = time.time()
            try:
                logging.info("Paso %s: inicia (intento %d)", nombre, intento)
                paso()
                logging.info("Paso %s: listo en %.1f s", nombre, time.time() - inicio)
                break
            except Exception:  # noqa: BLE001
                logging.exception("Paso %s: falló", nombre)
                if intento > reintentos:
                    raise
                time.sleep(2 * intento)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--desde", default="generar", choices=[n for n, _ in PASOS])
    correr(parser.parse_args().desde)
