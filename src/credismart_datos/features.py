"""Variables por cuota calculadas con lo que se sabía el día del corte (3 días antes del vencimiento).

Regla anti-fuga: el historial de un cliente se mira "como se veía" el día del corte.
- Una cuota anterior solo cuenta como "atrasada más de 7 días" si al corte ya se pagó con más de 7 días de atraso,
  o si ya pasaron más de 7 días sin pago. Si venció hace 4 días y sigue sin pagarse, todavía no se sabe.
- El atraso de una cuota anterior se mide hasta el corte: min(fecha de pago, corte) − vencimiento.
- Nada posterior al corte (si la cuota finalmente se pagó, el estado final del préstamo) entra como variable.

También calcula, para cada cuota, la Guía de riesgo que CrediSmart ya muestra hoy (réplica fiel de
packages/domain/src/risk-assessment.ts), para compararla con el modelo.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta

import numpy as np
import pandas as pd

from .config import SALIDAS, Config, cargar_config
from .generador import posicion_frente_al_cobro

INGRESO_MEDIO = {"BAJO": 8000.0, "MEDIO": 15000.0, "ALTO": 30000.0, "NO_REPORTADO": 15000.0}
CUOTAS_POR_MES = {"WEEKLY": 52 / 12, "BIWEEKLY": 2.0, "MONTHLY": 1.0}
NIVEL_GUIA = {"LOW": 0, "NO_HISTORY": 1, "MEDIUM": 2, "HIGH": 3}

# Reglas de la Guía de riesgo de CrediSmart (RISK_RULES)
GUIA = {"min_historial": 3, "tolerancia": 3, "atraso_medio": 4, "atraso_grave": 30, "pct_medio": 20, "pct_alto": 40, "muchos_prestamos": 3}


def periodo_de(vence: date, config: Config) -> str:
    corte = config.corte
    if vence > corte:
        return "POR_VENCER"
    if vence > corte - timedelta(days=config["modelo"]["umbral_atraso"] + 1):
        return "EN_OBSERVACION"
    return "ENTRENAMIENTO" if vence < config.inicio_prueba else "PRUEBA"


def guia_riesgo(prestamos_cli: pd.DataFrame, cuotas_cli: pd.DataFrame, hoy: date) -> str:
    """Nivel de la Guía de riesgo de CrediSmart para un cliente en la fecha `hoy`."""
    entregados = prestamos_cli[prestamos_cli["fecha_desembolso"] <= hoy]
    due = on_time = late = unpaid = 0
    atraso_hoy = peor = activos = castigados = 0
    for _, prestamo in entregados.iterrows():
        plan = cuotas_cli[cuotas_cli["id_prestamo"] == prestamo["id_prestamo"]]
        liquidado_al_corte = plan["fecha_pago_completo"].map(lambda f: f is not None and f <= hoy)
        if prestamo["estado"] == "WRITTEN_OFF" and prestamo["fecha_cierre"] is not None and prestamo["fecha_cierre"] <= hoy:
            castigados += 1
            estado = "WRITTEN_OFF"
        elif liquidado_al_corte.all():
            estado = "PAID_OFF"
        else:
            estado = "ACTIVE"
            activos += 1
        for _, cuota in plan.iterrows():
            vence = cuota["fecha_vencimiento"]
            if vence > hoy:
                continue
            pagada = cuota["fecha_pago_completo"] if (cuota["fecha_pago_completo"] is not None and cuota["fecha_pago_completo"] <= hoy) else None
            dias = max(0, ((pagada or hoy) - vence).days)
            if estado == "ACTIVE" and pagada is None:
                atraso_hoy = max(atraso_hoy, dias)
            if pagada is None and dias <= GUIA["tolerancia"]:
                continue
            due += 1
            peor = max(peor, dias)
            if pagada is None:
                unpaid += 1
            elif dias <= GUIA["tolerancia"]:
                on_time += 1
            else:
                late += 1
    pct = 0 if due == 0 else round((late + unpaid) * 100 / due)
    historial = due >= GUIA["min_historial"]
    alto = castigados > 0 or atraso_hoy > GUIA["atraso_grave"] or (historial and pct >= GUIA["pct_alto"])
    medio = (GUIA["atraso_medio"] <= atraso_hoy <= GUIA["atraso_grave"]) or (historial and pct >= GUIA["pct_medio"]) \
        or (peor > GUIA["atraso_grave"] and atraso_hoy <= GUIA["atraso_grave"]) or activos >= GUIA["muchos_prestamos"]
    if alto:
        return "HIGH"
    if medio:
        return "MEDIUM"
    return "LOW" if historial else "NO_HISTORY"


def construir(tablas: dict[str, pd.DataFrame], config: Config, dias_agenda: int = 7) -> pd.DataFrame:
    c = tablas["dim_cliente"].set_index("id_cliente")
    p = tablas["dim_prestamo"].copy()
    q = tablas["fact_cuota"].copy()
    fechas = tablas["dim_fecha"].set_index("id_fecha")
    q["fecha_vencimiento"] = q["id_fecha_vencimiento"].map(fechas["fecha"])
    for col in ("fecha_vencimiento", "fecha_pago_completo"):
        q[col] = q[col].map(lambda v: None if v is None or (isinstance(v, float) and np.isnan(v)) or v is pd.NaT else (v if isinstance(v, date) else pd.Timestamp(v).date()))
    for col in ("fecha_desembolso", "fecha_cierre"):
        p[col] = p[col].map(lambda v: None if v is None or pd.isna(v) else (v if isinstance(v, date) else pd.Timestamp(v).date()))
    q = q.merge(p[["id_prestamo", "monto_capital", "tasa_mensual_pct", "frecuencia_pago", "num_cuotas", "tiene_fiador", "numero_prestamo_cliente"]], on="id_prestamo")
    horizonte = config["modelo"]["horizonte_dias"]
    umbral = config["modelo"]["umbral_atraso"]
    corte_datos = config.corte

    filas = []
    for id_cliente, cuotas_cli in q.groupby("id_cliente"):
        cuotas_cli = cuotas_cli.sort_values(["fecha_vencimiento", "id_prestamo", "numero_cuota"])
        prestamos_cli = p[p["id_cliente"] == id_cliente]
        cliente = c.loc[id_cliente]
        vences = cuotas_cli["fecha_vencimiento"].tolist()
        pagos = cuotas_cli["fecha_pago_completo"].tolist()
        for pos, cuota in enumerate(cuotas_cli.itertuples(index=False)):
            periodo = periodo_de(cuota.fecha_vencimiento, config)
            if periodo == "POR_VENCER" and cuota.fecha_vencimiento > corte_datos + timedelta(days=dias_agenda):
                continue
            corte = min(cuota.fecha_vencimiento - timedelta(days=horizonte), corte_datos)
            previas = [i for i in range(len(vences)) if vences[i] < corte and i != pos]
            atrasos_obs, tarde7, a_tiempo = [], 0, 0
            for i in previas:
                pagada = pagos[i] is not None and pagos[i] <= corte
                dias = ((pagos[i] if pagada else corte) - vences[i]).days
                atrasos_obs.append(max(0, dias))
                if (pagada and dias > umbral) or (not pagada and dias > umbral):
                    tarde7 += 1
                if pagada and dias <= 0:
                    a_tiempo += 1
            ultima = previas[-1] if previas else None
            tras, antes = posicion_frente_al_cobro(cliente["ciclo_ingreso"], cuota.fecha_vencimiento) if cliente["ciclo_ingreso"] != "NO_REPORTADO" else (False, False)
            alta = cliente["fecha_alta"] if isinstance(cliente["fecha_alta"], date) else pd.Timestamp(cliente["fecha_alta"]).date()
            vence = cuota.fecha_vencimiento
            prestamos_previos = prestamos_cli[(prestamos_cli["fecha_desembolso"] < corte)]
            pagados_previos = 0
            for _, pr in prestamos_previos.iterrows():
                plan = cuotas_cli[cuotas_cli["id_prestamo"] == pr["id_prestamo"]]
                if plan["fecha_pago_completo"].map(lambda f: f is not None and f <= corte).all():
                    pagados_previos += 1
            filas.append({
                "id_cuota": cuota.id_cuota, "id_cliente": id_cliente, "id_prestamo": cuota.id_prestamo, "numero_cuota": cuota.numero_cuota,
                "fecha_vencimiento": vence, "fecha_corte": corte, "periodo": periodo,
                "atraso_7d": None if pd.isna(cuota.atraso_7d) else bool(cuota.atraso_7d),
                "dias_atraso_real": None if pd.isna(cuota.dias_atraso) else int(cuota.dias_atraso),
                # Condiciones del préstamo y de la cuota
                "monto_cuota": float(cuota.monto_cuota), "monto_capital": float(cuota.monto_capital), "tasa_mensual_pct": float(cuota.tasa_mensual_pct),
                "frecuencia_pago": cuota.frecuencia_pago, "num_cuotas": int(cuota.num_cuotas),
                "proporcion_avance": round(cuota.numero_cuota / cuota.num_cuotas, 4), "tiene_fiador": bool(cuota.tiene_fiador),
                # Cliente
                "perfil_laboral": cliente["perfil_laboral"], "ciclo_ingreso": cliente["ciclo_ingreso"], "rango_ingreso": cliente["rango_ingreso"], "zona": cliente["zona"],
                # Momento del mes
                "dia_vencimiento": vence.day, "quincena": 1 if vence.day <= 15 else 2, "semana_del_mes": min((vence.day - 1) // 7 + 1, 5),
                "es_fin_de_mes": (vence + timedelta(days=3)).month != vence.month, "vence_dic_ene": vence.month in (12, 1),
                "cuota_en_semana_de_pago": tras, "vence_antes_de_cobro": antes,
                "carga_relativa": round(float(cuota.monto_cuota) * CUOTAS_POR_MES[cuota.frecuencia_pago] / INGRESO_MEDIO[cliente["rango_ingreso"]], 4),
                # Historial al corte
                "antiguedad_cliente_meses": max(0, int((corte - alta).days / 30.44)),
                "numero_prestamo_cliente": int(cuota.numero_prestamo_cliente), "prestamos_pagados_previos": pagados_previos,
                "cuotas_previas_total": len(previas),
                "prop_cuotas_a_tiempo": (a_tiempo / len(previas)) if previas else np.nan,
                "atrasos_7d_previos": tarde7,
                "dias_atraso_promedio_previo": float(np.mean(atrasos_obs)) if previas else 0.0,
                "dias_atraso_ultima_cuota": atrasos_obs[-1] if previas else 0,
                "cuota_anterior_pendiente": bool(ultima is not None and not (pagos[ultima] is not None and pagos[ultima] <= corte)),
                "sin_historial": len(previas) == 0,
                # Lo que CrediSmart muestra hoy (línea base)
                "guia_riesgo": guia_riesgo(prestamos_cli, cuotas_cli, corte),
            })
    df = pd.DataFrame(filas).sort_values("id_cuota").reset_index(drop=True)
    df["guia_riesgo_puntaje"] = df["guia_riesgo"].map(NIVEL_GUIA)
    return df


def cargar_tablas_dwh() -> dict[str, pd.DataFrame]:
    """Lee el modelo dimensional (de PostgreSQL si está disponible; si no, de los CSV que deja el ETL)."""
    nombres = ["dim_fecha", "dim_cliente", "dim_prestamo", "fact_cuota"]
    try:
        import psycopg
        from .etl import url_base
        with psycopg.connect(url_base(), connect_timeout=5) as conexion:
            return {n: pd.read_sql(f"SELECT * FROM dwh.{n}", conexion) for n in nombres}
    except Exception:  # noqa: BLE001
        base = SALIDAS / "dwh"
        tablas = {n: pd.read_csv(base / f"{n}.csv") for n in nombres}
        tablas["dim_fecha"]["fecha"] = pd.to_datetime(tablas["dim_fecha"]["fecha"]).dt.date
        tablas["dim_cliente"]["fecha_alta"] = pd.to_datetime(tablas["dim_cliente"]["fecha_alta"]).dt.date
        tablas["fact_cuota"]["fecha_pago_completo"] = pd.to_datetime(tablas["fact_cuota"]["fecha_pago_completo"]).dt.date
        tablas["fact_cuota"]["fecha_pago_completo"] = tablas["fact_cuota"]["fecha_pago_completo"].astype(object).where(tablas["fact_cuota"]["fecha_pago_completo"].notna(), None)
        return tablas


def ejecutar(config: Config | None = None) -> pd.DataFrame:
    config = config or cargar_config()
    tablas = cargar_tablas_dwh()
    df = construir(tablas, config)
    df.to_csv(SALIDAS / "features_cuota.csv", index=False)
    guardar_postgres(df)
    return df


def guardar_postgres(df: pd.DataFrame) -> None:
    try:
        import json
        import psycopg
        from .etl import url_base
        with psycopg.connect(url_base(), connect_timeout=5) as conexion, conexion.cursor() as cur:
            cur.execute("TRUNCATE dwh.features_cuota CASCADE")
            datos = df.drop(columns=["id_cuota", "fecha_corte", "periodo", "atraso_7d"])
            with cur.copy("COPY dwh.features_cuota (id_cuota, fecha_corte, periodo, atraso_7d, datos) FROM STDIN") as copia:
                for fila, extra in zip(df.itertuples(index=False), datos.to_dict("records")):
                    limpio = {k: (None if (not isinstance(v, str) and pd.isna(v)) else (v.isoformat() if isinstance(v, date) else (v.item() if hasattr(v, "item") else v))) for k, v in extra.items()}
                    copia.write_row([fila.id_cuota, fila.fecha_corte, fila.periodo, fila.atraso_7d, json.dumps(limpio)])
    except Exception as error:  # noqa: BLE001
        print(f"features_cuota no se guardó en PostgreSQL ({error.__class__.__name__}); queda en salidas/features_cuota.csv")


if __name__ == "__main__":
    tabla = ejecutar()
    print(tabla.groupby("periodo").agg(cuotas=("id_cuota", "size"), tasa=("atraso_7d", lambda s: s.dropna().astype(float).mean())))
