"""Califica las cuotas que vencen en los próximos días y publica la agenda de cobranza priorizada.

Escribe `dwh.risk_scores` (probabilidad, nivel, tres razones y versión del modelo) y `salidas/agenda_cobranza.csv`.
"""
from __future__ import annotations

import json
from datetime import date

import joblib
import pandas as pd

from .config import SALIDAS, Config, cargar_config
from .modelo import VERSION, preparar, razones

ACCIONES = {
    "ALTO": "Llamar hoy; si no confirma, visita antes del vencimiento",
    "MEDIO": "Recordatorio por WhatsApp un día antes",
    "BAJO": "Recordatorio normal el día del vencimiento",
}


def nivel(p: float, cortes: dict) -> str:
    return "ALTO" if p >= cortes["corte_alto"] else ("MEDIO" if p >= cortes["corte_medio"] else "BAJO")


def calificar(features: pd.DataFrame, paquete: dict, hoy: date) -> pd.DataFrame:
    modelo, cortes = paquete["modelo"], paquete["cortes"]
    x = preparar(features)
    p = modelo.predict_proba(x)[:, 1]
    salida = features[["id_cuota", "id_cliente", "id_prestamo", "numero_cuota", "fecha_vencimiento", "monto_cuota", "frecuencia_pago", "guia_riesgo"]].copy()
    salida["probabilidad"] = p.round(4)
    salida["nivel"] = [nivel(v, cortes) for v in p]
    salida["razones"] = razones(modelo, x)
    salida["accion_recomendada"] = salida["nivel"].map(ACCIONES)
    salida["fecha_puntaje"] = hoy
    salida["version_modelo"] = VERSION
    return salida.sort_values(["probabilidad"], ascending=False).reset_index(drop=True)


def publicar_postgres(agenda: pd.DataFrame) -> bool:
    try:
        import psycopg
        from .etl import url_base
        with psycopg.connect(url_base(), connect_timeout=5) as conexion, conexion.cursor() as cur:
            for fila in agenda.itertuples(index=False):
                cur.execute(
                    """INSERT INTO dwh.risk_scores (id_cuota, fecha_puntaje, probabilidad, nivel, razones, version_modelo)
                       VALUES (%s, %s, %s, %s, %s, %s)
                       ON CONFLICT (id_cuota, fecha_puntaje, version_modelo)
                       DO UPDATE SET probabilidad = EXCLUDED.probabilidad, nivel = EXCLUDED.nivel, razones = EXCLUDED.razones""",
                    (int(fila.id_cuota), fila.fecha_puntaje, float(fila.probabilidad), fila.nivel, json.dumps(fila.razones, ensure_ascii=False), fila.version_modelo))
        return True
    except Exception as error:  # noqa: BLE001
        print(f"risk_scores no se publicó en PostgreSQL ({error.__class__.__name__}); queda en salidas/agenda_cobranza.csv")
        return False


def ejecutar(config: Config | None = None) -> pd.DataFrame:
    config = config or cargar_config()
    paquete = joblib.load(SALIDAS / "modelo_final.joblib")
    features = pd.read_csv(SALIDAS / "features_cuota.csv", parse_dates=["fecha_vencimiento", "fecha_corte"])
    por_vencer = features[features["periodo"] == "POR_VENCER"]
    agenda = calificar(por_vencer, paquete, config.corte)
    agenda["fecha_vencimiento"] = agenda["fecha_vencimiento"].dt.date
    publicar_postgres(agenda)
    exportar = agenda.copy()
    exportar["razones"] = exportar["razones"].map(lambda r: " · ".join(r))
    exportar.to_csv(SALIDAS / "agenda_cobranza.csv", index=False)
    return agenda


if __name__ == "__main__":
    a = ejecutar()
    print(a["nivel"].value_counts())
    print(a.head(10)[["id_cuota", "fecha_vencimiento", "monto_cuota", "probabilidad", "nivel", "razones"]].to_string())
