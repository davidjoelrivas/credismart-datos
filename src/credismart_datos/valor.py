"""Traduce el desempeño del modelo a lo que le importa al prestamista: atrasos que se anticipan, lempiras y horas.

La efectividad del contacto preventivo (qué parte de los atrasos se evita al llamar antes) NO está medida:
se presenta como supuesto con tres escenarios. Medirla es la primera recomendación (piloto con grupo de control).
"""
from __future__ import annotations

import json
import math

import numpy as np
import pandas as pd

from .config import SALIDAS, Config, cargar_config
from .modelo import ganancia

METODOS = {"Modelo (regresión logística)": "p_logistica", "Guía de riesgo actual (CrediSmart)": "guia_puntaje",
           "Intuición: cuota anterior": "intuicion", "Al azar": "azar"}


def fraccion_para_capturar(y: np.ndarray, s: np.ndarray, objetivo: float) -> float:
    for f in np.linspace(0.01, 1.0, 100):
        if ganancia(y, s, f) >= objetivo:
            return round(float(f), 2)
    return 1.0


def ejecutar(config: Config | None = None) -> dict:
    config = config or cargar_config()
    pred = pd.read_csv(SALIDAS / "predicciones_prueba.csv", parse_dates=["fecha_vencimiento"])
    pred["azar"] = np.random.default_rng(7).random(len(pred))
    y = pred["y"].to_numpy(int)
    meses = (pred["fecha_vencimiento"].max() - pred["fecha_vencimiento"].min()).days / 30.44
    capacidad = config["modelo"]["meta_ganancia"]["contacto"]
    minutos = config["valor"]["minutos_por_contacto"]
    k = int(math.ceil(capacidad * len(pred)))

    comparacion = []
    for nombre, col in METODOS.items():
        s = pred[col].to_numpy(float)
        orden = np.lexsort((np.random.default_rng(0).random(len(s)), -s))[:k]
        capturadas = pred.iloc[orden]
        atrasos = capturadas[capturadas["y"] == 1]
        comparacion.append({
            "metodo": nombre,
            "atrasos_capturados_mes": round(len(atrasos) / meses, 1),
            "porcentaje_capturado": round(100 * len(atrasos) / y.sum(), 1),
            "lempiras_en_cuotas_atrasadas_capturadas_mes": round(atrasos["monto_cuota"].sum() / meses, 2),
            "contactos_para_capturar_60": fraccion_para_capturar(y, s, 0.60),
        })
    tabla = pd.DataFrame(comparacion)
    modelo = tabla.iloc[0]
    guia = tabla.iloc[1]
    azar = tabla.iloc[3]

    escenarios = []
    for e in config["valor"]["efectividad_contacto"]:
        evitados = modelo["atrasos_capturados_mes"] * e
        escenarios.append({
            "efectividad_supuesta": e,
            "atrasos_evitados_mes": round(evitados, 1),
            "lempiras_que_llegan_a_tiempo_mes": round(modelo["lempiras_en_cuotas_atrasadas_capturadas_mes"] * e, 2),
            "tasa_atraso_7d_antes": round(100 * y.mean(), 1),
            "tasa_atraso_7d_despues": round(100 * (y.sum() / meses - evitados) / (len(pred) / meses), 1),
            "atrasos_evitados_extra_vs_guia_mes": round((modelo["atrasos_capturados_mes"] - guia["atrasos_capturados_mes"]) * e, 1),
        })

    cuotas_mes = len(pred) / meses
    horas = (azar["contactos_para_capturar_60"] - modelo["contactos_para_capturar_60"]) * cuotas_mes * minutos / 60
    resultado = {
        "periodo_prueba_meses": round(meses, 1),
        "cuotas_por_mes": round(cuotas_mes, 1),
        "atrasos_por_mes": round(y.sum() / meses, 1),
        "lempiras_en_cuotas_atrasadas_mes": round(pred.loc[pred["y"] == 1, "monto_cuota"].sum() / meses, 2),
        "capacidad_de_contacto": capacidad,
        "comparacion": comparacion,
        "escenarios": escenarios,
        "horas_ahorradas_mes_vs_azar_para_capturar_60": round(horas, 1),
        "supuestos": {"minutos_por_contacto": minutos, "efectividad_contacto": config["valor"]["efectividad_contacto"]},
    }
    (SALIDAS / "valor.json").write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
    return resultado


if __name__ == "__main__":
    r = ejecutar()
    print(json.dumps(r, ensure_ascii=False, indent=1))
