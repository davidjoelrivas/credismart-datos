"""Pruebas del componente de datos: reproducibilidad, reparto de pagos, ausencia de fuga, Guía de riesgo y limpieza.

    python -m pytest -q          (desde la raíz, con PYTHONPATH=src)
"""
from __future__ import annotations

import json
from datetime import date, timedelta

import pandas as pd
import pytest

from credismart_datos.config import DATOS, RAW, Config, cargar_config
from credismart_datos.etl import extraer, limpiar, liquidar
from credismart_datos.features import construir, guia_riesgo
from credismart_datos.generador import generar


@pytest.fixture(scope="module")
def config() -> Config:
    return cargar_config()


def test_generador_reproducible(config):
    """Misma semilla, mismos datos: requisito para que cualquiera repita el proyecto."""
    a, b = generar(config), generar(config)
    for tabla in ("clientes", "prestamos", "cuotas", "pagos"):
        pd.testing.assert_frame_equal(a[tabla], b[tabla])


def test_pago_se_aplica_a_la_cuota_mas_vieja():
    """Como CrediSmart: un pago completa primero la cuota más vieja; un abono parcial no la salda."""
    cuotas = pd.DataFrame({"id_cuota": [1, 2], "id_prestamo": [7, 7], "numero_cuota": [1, 2], "monto_cuota": [100.0, 100.0]})
    pagos = pd.DataFrame({"id_pago": [1, 2], "id_prestamo": [7, 7], "fecha_pago": [date(2026, 1, 5), date(2026, 1, 20)],
                          "monto": [60.0, 140.0], "estado_pago": ["REGISTRADO", "REGISTRADO"]})
    resultado, _ = liquidar(cuotas, pagos)
    assert list(resultado["fecha_pago_completo"]) == [date(2026, 1, 20), date(2026, 1, 20)]


def _cartera_minima(pago_cuota_1: date | None, pago_cuota_2: date | None) -> dict[str, pd.DataFrame]:
    """Un cliente, un préstamo semanal de 3 cuotas (vencen 7, 14 y 21 de septiembre de 2026)."""
    vences = [date(2026, 9, 7), date(2026, 9, 14), date(2026, 9, 21)]
    fechas = pd.DataFrame({"id_fecha": [int(d.strftime("%Y%m%d")) for d in vences], "fecha": vences})
    return {
        "dim_fecha": fechas,
        "dim_cliente": pd.DataFrame([{"id_cliente": 1, "perfil_laboral": "COMERCIANTE", "ciclo_ingreso": "VARIABLE", "rango_ingreso": "MEDIO",
                                      "zona": "SAN_NICOLAS", "fecha_alta": date(2026, 8, 31)}]),
        "dim_prestamo": pd.DataFrame([{"id_prestamo": 1, "id_cliente": 1, "fecha_desembolso": date(2026, 8, 31), "monto_capital": 3000.0,
                                       "tasa_mensual_pct": 5.0, "frecuencia_pago": "WEEKLY", "num_cuotas": 3, "tiene_fiador": False,
                                       "numero_prestamo_cliente": 1, "estado": "ACTIVE", "fecha_cierre": None}]),
        "fact_cuota": pd.DataFrame({"id_cuota": [1, 2, 3], "id_prestamo": [1, 1, 1], "id_cliente": [1, 1, 1], "numero_cuota": [1, 2, 3],
                                    "id_fecha_vencimiento": fechas["id_fecha"], "monto_cuota": [1037.5] * 3,
                                    "fecha_pago_completo": [pago_cuota_1, pago_cuota_2, None], "dias_atraso": [None] * 3, "atraso_7d": [None] * 3}),
    }


def test_variables_sin_fuga_de_informacion(config):
    """La cuota 3 se califica el 18 de septiembre (3 días antes). La cuota 2 venció el 14 y se pagó el 30:
    ese día solo llevaba 4 días de atraso y todavía no se sabía que pasaría de 7. El pago del 30 no puede verse."""
    tablas = _cartera_minima(date(2026, 9, 7), date(2026, 9, 30))
    f = construir(tablas, config).set_index("id_cuota")
    cuota3 = f.loc[3]
    assert cuota3["fecha_corte"] == date(2026, 9, 18)
    assert cuota3["dias_atraso_ultima_cuota"] == 4          # medido hasta el corte, no hasta el pago
    assert bool(cuota3["cuota_anterior_pendiente"]) is True   # al corte seguía sin pagar
    assert cuota3["atrasos_7d_previos"] == 0                  # aún no observable: no cuenta como atraso de más de 7 días
    assert cuota3["cuotas_previas_total"] == 2


def test_guia_de_riesgo_replica_crediSmart():
    """Réplica de packages/domain/src/risk-assessment.ts: sin historial con menos de 3 cuotas vencidas;
    con 2 de 4 cuotas vencidas sin pagar (50 % ≥ 40 %), riesgo alto."""
    prestamos = pd.DataFrame([{"id_prestamo": 1, "fecha_desembolso": date(2026, 10, 28), "estado": "ACTIVE", "fecha_cierre": None}])
    vences = [date(2026, 11, 4) + timedelta(days=7 * i) for i in range(6)]
    pagadas = [date(2026, 11, 4), date(2026, 11, 11), None, None, None, None]
    cuotas = pd.DataFrame({"id_prestamo": [1] * 6, "fecha_vencimiento": vences, "fecha_pago_completo": pagadas})
    assert guia_riesgo(prestamos, cuotas, date(2026, 11, 12)) == "NO_HISTORY"
    assert guia_riesgo(prestamos, cuotas, date(2026, 12, 1)) == "HIGH"


def test_limpieza_detecta_lo_sembrado(config, tmp_path, monkeypatch):
    """Cada error que el generador sembró lo encuentra la limpieza (los pagos dobles admiten falsos positivos)."""
    monkeypatch.setattr("credismart_datos.etl.DATOS", tmp_path)  # la copia de la corrida va a una carpeta temporal
    sembrado = json.loads((DATOS / "sembrado.json").read_text(encoding="utf-8"))
    raw = extraer("prueba")
    _, rechazos, hallazgos = limpiar(raw, config)
    conteo = rechazos.tabla().groupby(["tabla", "motivo"]).size()
    for tabla, n in sembrado["duplicados"].items():
        assert conteo.get((tabla, "DUPLICADO"), 0) == n
    assert hallazgos["categorias_corregidas"] == sembrado["categorias_inconsistentes"]
    for columna, n in sembrado["nulos"].items():
        assert hallazgos["nulos"][columna] == n
    assert conteo.get(("prestamos", "MONTO_NEGATIVO"), 0) == len(sembrado["prestamos_monto_negativo"])
    assert conteo.get(("pagos", "FECHA_INCOHERENTE"), 0) == sembrado["pagos_antes_desembolso"]
    assert conteo.get(("pagos", "INTEGRIDAD"), 0) == sembrado["pagos_huerfanos"]
    assert conteo.get(("pagos", "PAGO_DOBLE"), 0) >= sembrado["pagos_dobles"]
