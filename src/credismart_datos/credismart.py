"""Conexión con CrediSmart: lee la cartera real con una clave de API de SOLO LECTURA y califica las cuotas por vencer.

Uso (PowerShell en Windows):
    $env:CREDISMART_API_KEY = "cs_live_..."      # se crea en CrediSmart > Configuración > Claves de API
    python -m credismart_datos.credismart --url https://credismart-98y5.onrender.com

Sin conexión (para probar o para la demo) usa la cartera de ejemplo de CrediSmart guardada en un archivo:
    python -m credismart_datos.credismart --fixture data/credismart_demo.json --hoy 2026-12-08

Es el mismo proceso del modelo: el adaptador convierte las respuestas de la API a los cuatro CSV de origen
(clientes, préstamos, cuotas, pagos), luego se aplican la misma limpieza, las mismas variables y el mismo modelo.
La API no expone perfil laboral, ciclo de ingreso, zona ni fiador: esos campos quedan como NO_REPORTADO / sin fiador.
"""
from __future__ import annotations

import argparse
import json
import os
import time
import urllib.request
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import joblib
import pandas as pd

from .config import DATOS, SALIDAS, Config, cargar_config
from .etl import dim_fecha, id_fecha, limpiar
from .features import construir
from .puntuar import calificar

ESTADOS_ENTREGADOS = ("ACTIVE", "PAID_OFF", "WRITTEN_OFF")


# ---------------------------------------------------------------- Lectura de la API
def pedir(url: str, clave: str) -> dict:
    solicitud = urllib.request.Request(url, headers={"Authorization": f"Bearer {clave}", "Accept": "application/json"})
    with urllib.request.urlopen(solicitud, timeout=90) as respuesta:  # Render gratis puede tardar ~1 min en despertar
        return json.loads(respuesta.read().decode("utf-8"))


def descargar(base: str, clave: str) -> dict:
    base = base.rstrip("/")
    prestamos, deudores = [], []
    offset = 0
    while True:
        pagina = pedir(f"{base}/api/v1/integration/loans?limit=100&offset={offset}", clave)
        prestamos += pagina["loans"]
        offset += 100
        if offset >= pagina["page"]["total"]:
            break
    detalles = []
    for prestamo in prestamos:
        if prestamo["status"] in ESTADOS_ENTREGADOS:
            detalles.append(pedir(f"{base}/api/v1/integration/loans/{prestamo['id']}", clave)["loan"])
            time.sleep(1.1)  # respeta el límite de 60 peticiones por minuto de la clave
    offset = 0
    while True:
        pagina = pedir(f"{base}/api/v1/integration/borrowers?limit=100&offset={offset}", clave)
        deudores += pagina["borrowers"]
        offset += 100
        if offset >= pagina["page"]["total"]:
            break
    return {"loans": detalles, "borrowers": deudores}


# ---------------------------------------------------------------- Adaptador: API → CSV de origen
def a_tablas_origen(respuesta: dict) -> tuple[dict[str, pd.DataFrame], dict]:
    ids_cliente = {b["id"]: i for i, b in enumerate(sorted(respuesta["borrowers"], key=lambda b: b["createdOn"]), start=1)}
    ids_prestamo, ids_pago = {}, {}
    clientes = [{"id_cliente": ids_cliente[b["id"]], "perfil_laboral": None, "ciclo_ingreso": None, "rango_ingreso": None, "zona": None,
                 "fecha_registro": b["createdOn"][:10]} for b in respuesta["borrowers"]]
    prestamos, cuotas, pagos = [], [], []
    for n, loan in enumerate(sorted(respuesta["loans"], key=lambda l: l["code"]), start=1):
        ids_prestamo[loan["id"]] = n
        tasa = loan["terms"]["rateBp"] / 100 if loan["terms"]["ratePeriod"] == "MONTHLY" else loan["terms"]["rateBp"] / 100 / 12
        prestamos.append({"id_prestamo": n, "codigo": loan["code"], "id_cliente": ids_cliente[loan["borrowerId"]], "fecha_desembolso": loan["disbursedOn"],
                          "monto_capital": loan["principalCents"] / 100, "tasa_mensual_pct": round(tasa, 2), "frecuencia_pago": loan["terms"]["paymentFrequency"],
                          "num_cuotas": loan["installments"], "metodo_interes": loan["terms"]["interestMethod"], "tiene_fiador": False,
                          "estado": loan["status"], "fecha_cierre": None})
        for cuota in loan["installmentsDetail"]:
            cuotas.append({"id_prestamo": n, "numero_cuota": cuota["number"], "fecha_vencimiento": cuota["dueDate"],
                           "capital": cuota["principalDueCents"] / 100, "interes": cuota["interestDueCents"] / 100})
        for pago in loan["payments"]:
            ids_pago[pago["id"]] = len(ids_pago) + 1
        for pago in loan["payments"]:
            pagos.append({"id_pago": ids_pago[pago["id"]], "id_prestamo": n, "fecha_pago": pago["receivedOn"], "monto": pago["amountCents"] / 100,
                          "metodo": pago["method"], "id_pago_revertido": ids_pago.get(pago["reversesPaymentId"]) if pago.get("reversesPaymentId") else None})
    def texto(filas: list[dict], columnas: list[str]) -> pd.DataFrame:
        return pd.DataFrame(filas, columns=columnas).astype(object).where(lambda d: d.notna(), None).astype(str).replace({"None": None, "nan": None})
    tablas = {
        "clientes": texto(clientes, ["id_cliente", "perfil_laboral", "ciclo_ingreso", "rango_ingreso", "zona", "fecha_registro"]),
        "prestamos": texto(prestamos, ["id_prestamo", "codigo", "id_cliente", "fecha_desembolso", "monto_capital", "tasa_mensual_pct", "frecuencia_pago",
                                       "num_cuotas", "metodo_interes", "tiene_fiador", "estado", "fecha_cierre"]),
        "cuotas": texto(cuotas, ["id_prestamo", "numero_cuota", "fecha_vencimiento", "capital", "interes"]),
        "pagos": texto(pagos, ["id_pago", "id_prestamo", "fecha_pago", "monto", "metodo", "id_pago_revertido"]),
    }
    nombres = {"clientes": {ids_cliente[b["id"]]: b["fullName"] for b in respuesta["borrowers"]},
               "prestamos": {ids_prestamo[l["id"]]: l["code"] for l in respuesta["loans"]}}
    return tablas, nombres


def calificar_cartera(respuesta: dict, hoy: date, dias: int = 7) -> pd.DataFrame:
    base = cargar_config()
    config = Config({**base.crudo, "ventana": {**base.crudo["ventana"], "corte_datos": hoy.isoformat(), "inicio_prueba": hoy.isoformat()}})
    raw, nombres = a_tablas_origen(respuesta)
    limpio, rechazos, _ = limpiar(raw, config)
    c, p, q = limpio["clientes"], limpio["prestamos"], limpio["cuotas"]
    tablas = {
        "dim_fecha": dim_fecha(min(p["fecha_desembolso"]) - timedelta(days=30), hoy + timedelta(days=400)),
        "dim_cliente": c[["id_cliente", "perfil_laboral", "ciclo_ingreso", "rango_ingreso", "zona", "fecha_alta"]],
        "dim_prestamo": p,
        "fact_cuota": q.assign(id_fecha_vencimiento=id_fecha(q["fecha_vencimiento"])),
    }
    features = construir(tablas, config, dias_agenda=dias)
    por_vencer = features[features["periodo"] == "POR_VENCER"]
    if por_vencer.empty:
        return pd.DataFrame()
    paquete = joblib.load(SALIDAS / "modelo_historial.joblib")  # CrediSmart no guarda perfil ni zona: se usa la variante de solo historial
    agenda = calificar(por_vencer, paquete, hoy)
    # La API no expone el fiador: no se muestra como razón algo que no sabemos.
    agenda["razones"] = agenda["razones"].map(lambda r: [x for x in r if x != "Préstamo sin fiador"] or ["Sin señales de riesgo destacadas"])
    agenda.insert(1, "cliente", agenda["id_cliente"].map(nombres["clientes"]))
    agenda.insert(2, "prestamo", agenda["id_prestamo"].map(nombres["prestamos"]))
    agenda["fecha_vencimiento"] = pd.to_datetime(agenda["fecha_vencimiento"]).dt.date
    return agenda


def main() -> None:
    parser = argparse.ArgumentParser(description="Califica las cuotas por vencer de una cartera de CrediSmart.")
    parser.add_argument("--url", help="Dirección de CrediSmart, por ejemplo https://credismart-98y5.onrender.com")
    parser.add_argument("--fixture", help="Archivo JSON con respuestas de la API (para trabajar sin conexión)")
    parser.add_argument("--hoy", default=date.today().isoformat(), help="Fecha de hoy (AAAA-MM-DD)")
    parser.add_argument("--dias", type=int, default=7, help="Cuántos días hacia adelante mirar")
    args = parser.parse_args()
    if args.fixture:
        respuesta = json.loads(Path(args.fixture).read_text(encoding="utf-8"))
    else:
        clave = os.environ.get("CREDISMART_API_KEY")
        if not (args.url and clave):
            raise SystemExit("Falta --url o la variable de entorno CREDISMART_API_KEY (clave de solo lectura cs_live_...).")
        respuesta = descargar(args.url, clave)
        (DATOS / "credismart").mkdir(parents=True, exist_ok=True)
    agenda = calificar_cartera(respuesta, date.fromisoformat(args.hoy), args.dias)
    if agenda.empty:
        print("No hay cuotas por vencer en ese rango.")
        return
    salida = agenda.copy()
    salida["razones"] = salida["razones"].map(lambda r: " · ".join(r))
    salida.to_csv(SALIDAS / "agenda_credismart.csv", index=False)
    pd.set_option("display.width", 220)
    print(salida[["cliente", "prestamo", "numero_cuota", "fecha_vencimiento", "monto_cuota", "probabilidad", "nivel", "guia_riesgo", "razones"]].to_string(index=False))


if __name__ == "__main__":
    main()
