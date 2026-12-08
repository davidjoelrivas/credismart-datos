"""Generador de la cartera de ejemplo (clientes, préstamos, cuotas y pagos).

Produce los cuatro CSV de origen con la misma forma que entregaría CrediSmart y siembra errores controlados.
Todo sale de una semilla fija: misma semilla, mismos datos.

Reglas que sigue (las mismas del motor de CrediSmart):
- Interés plano. La tasa es mensual; una cuota semanal cobra la mensual / 4 y una quincenal la mensual / 2.
- Cuotas semanales cada 7 días, quincenales cada 15 y mensuales el mismo día de cada mes.
- Un pago se aplica primero a la cuota más vieja: una cuota no puede quedar saldada antes que la anterior.
- Montos en lempiras con dos decimales (CrediSmart los guarda en centavos; el adaptador los convierte).
"""
from __future__ import annotations

import calendar
import json
import math
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np
import pandas as pd

from .config import RAW, DATOS, Config, asegurar_carpetas, cargar_config

PERFILES = ["EMPLEADO_PLANILLA", "EMPLEADO_PUBLICO", "COMERCIANTE", "AGRICULTOR_JORNALERO", "TRANSPORTE_SERVICIOS"]
ZONAS = ["SAN_NICOLAS", "SANTA_ROSA", "SANTA_RITA", "COPAN_RUINAS", "OTRA_ZONA"]

# La zona se relaciona con la ocupación (en el campo hay más agricultores), pero no tiene efecto propio en el atraso.
ZONA_POR_PERFIL = {
    "EMPLEADO_PLANILLA": [0.30, 0.40, 0.08, 0.15, 0.07],
    "EMPLEADO_PUBLICO": [0.30, 0.45, 0.05, 0.15, 0.05],
    "COMERCIANTE": [0.40, 0.25, 0.08, 0.20, 0.07],
    "AGRICULTOR_JORNALERO": [0.30, 0.08, 0.30, 0.10, 0.22],
    "TRANSPORTE_SERVICIOS": [0.35, 0.30, 0.08, 0.20, 0.07],
}
CICLO_POR_PERFIL = {
    "EMPLEADO_PLANILLA": {"QUINCENAL": 0.70, "MENSUAL": 0.30},
    "EMPLEADO_PUBLICO": {"MENSUAL": 0.60, "QUINCENAL": 0.40},
    "COMERCIANTE": {"VARIABLE": 0.60, "SEMANAL": 0.40},
    "AGRICULTOR_JORNALERO": {"SEMANAL": 0.60, "VARIABLE": 0.40},
    "TRANSPORTE_SERVICIOS": {"SEMANAL": 0.50, "VARIABLE": 0.50},
}
RANGO_POR_PERFIL = {
    "EMPLEADO_PLANILLA": [0.30, 0.50, 0.20],
    "EMPLEADO_PUBLICO": [0.15, 0.55, 0.30],
    "COMERCIANTE": [0.40, 0.40, 0.20],
    "AGRICULTOR_JORNALERO": [0.65, 0.30, 0.05],
    "TRANSPORTE_SERVICIOS": [0.45, 0.45, 0.10],
}
INGRESO_POR_RANGO = {"BAJO": (6000, 10000), "MEDIO": (10000, 20000), "ALTO": (20000, 40000)}
FRECUENCIA_POR_CICLO = {
    "SEMANAL": [0.70, 0.20, 0.10],
    "QUINCENAL": [0.30, 0.55, 0.15],
    "MENSUAL": [0.25, 0.25, 0.50],
    "VARIABLE": [0.60, 0.25, 0.15],
}
FRECUENCIAS = ["WEEKLY", "BIWEEKLY", "MONTHLY"]
PERIODOS_POR_MES = {"WEEKLY": 4, "BIWEEKLY": 2, "MONTHLY": 1}          # convención de CrediSmart para el interés
CUOTAS_POR_MES_REAL = {"WEEKLY": 52 / 12, "BIWEEKLY": 2, "MONTHLY": 1}  # para medir la carga sobre el ingreso


def sigmoide(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def sumar_meses(dia: date, meses: int) -> date:
    mes = dia.month - 1 + meses
    anio = dia.year + mes // 12
    mes = mes % 12 + 1
    return date(anio, mes, min(dia.day, calendar.monthrange(anio, mes)[1]))


def vencimiento(inicio: date, frecuencia: str, numero: int) -> date:
    if frecuencia == "WEEKLY":
        return inicio + timedelta(days=7 * numero)
    if frecuencia == "BIWEEKLY":
        return inicio + timedelta(days=15 * numero)
    return sumar_meses(inicio, numero)


def dias_de_cobro(ciclo: str, alrededor: date) -> list[date]:
    """Días de cobro típicos del cliente cerca de una fecha (convención documentada en el README)."""
    if ciclo == "VARIABLE":
        return []
    dias: list[date] = []
    for delta in (-1, 0, 1):
        ref = sumar_meses(date(alrededor.year, alrededor.month, 1), delta)
        ultimo = date(ref.year, ref.month, calendar.monthrange(ref.year, ref.month)[1])
        if ciclo == "QUINCENAL":
            dias += [date(ref.year, ref.month, 15), ultimo]
        elif ciclo == "MENSUAL":
            dias.append(ultimo)
    if ciclo == "SEMANAL":  # sábado
        base = alrededor - timedelta(days=(alrededor.weekday() - 5) % 7)
        dias = [base + timedelta(days=7 * k) for k in (-1, 0, 1)]
    return sorted(dias)


def posicion_frente_al_cobro(ciclo: str, dia: date) -> tuple[bool, bool]:
    """(vence_tras_cobro, vence_antes_de_cobro): 0-3 días después del cobro / 1-4 días antes del siguiente."""
    dias = dias_de_cobro(ciclo, dia)
    if not dias:
        return False, False
    anteriores = [d for d in dias if d <= dia]
    siguientes = [d for d in dias if d > dia]
    tras = bool(anteriores) and (dia - anteriores[-1]).days <= 3
    antes = (not tras) and bool(siguientes) and 1 <= (siguientes[0] - dia).days <= 4
    return tras, antes


@dataclass
class Cliente:
    id: int
    perfil: str
    ciclo: str
    rango: str
    zona: str
    ingreso: float
    disciplina: float
    registro: date | None = None
    prestamos_bien_pagados: int = 0
    ultima_tarde: bool = False
    ultimo_pago: date | None = None


@dataclass
class Prestamo:
    id: int
    cliente: Cliente
    desembolso: date
    monto: float
    tasa: float
    frecuencia: str
    n_cuotas: int
    fiador: bool
    cuotas: list = field(default_factory=list)
    estado: str = "ACTIVE"
    cierre: date | None = None


def generar(config: Config) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(config.semilla)
    cc, cp, cb = config["clientes"], config["prestamos"], config["comportamiento"]
    inicio, corte = config.inicio, config.corte

    # ---------------- Clientes ----------------
    perfiles = list(cc["perfiles"].keys())
    pesos_perfil = np.array(list(cc["perfiles"].values()))
    clientes: list[Cliente] = []
    for i in range(1, cc["cantidad"] + 1):
        perfil = str(rng.choice(perfiles, p=pesos_perfil / pesos_perfil.sum()))
        ciclos = CICLO_POR_PERFIL[perfil]
        ciclo = str(rng.choice(list(ciclos), p=list(ciclos.values())))
        rango = str(rng.choice(["BAJO", "MEDIO", "ALTO"], p=RANGO_POR_PERFIL[perfil]))
        zona = str(rng.choice(ZONAS, p=ZONA_POR_PERFIL[perfil]))
        lo, hi = INGRESO_POR_RANGO[rango]
        clientes.append(Cliente(i, perfil, ciclo, rango, zona, float(rng.uniform(lo, hi)), float(rng.normal(0, cb["disciplina_sd"]))))

    # ---------------- Préstamos y comportamiento ----------------
    prestamos: list[Prestamo] = []
    pagos: list[dict] = []
    id_prestamo = 0
    id_pago = 0
    ventana = (corte - inicio).days
    tasas = np.array([3, 4, 5, 6, 7, 8], dtype=float)
    pesos_tasa = np.array([0.08, 0.17, 0.40, 0.17, 0.10, 0.08])

    def nuevo_pago(prestamo: Prestamo, dia: date, monto: float) -> dict:
        nonlocal id_pago
        id_pago += 1
        metodo = str(rng.choice(["CASH", "TRANSFER", "DEPOSIT"], p=[0.60, 0.35, 0.05]))
        return {"id_pago": id_pago, "id_prestamo": prestamo.id, "fecha_pago": dia, "monto": round(monto, 2), "metodo": metodo, "id_pago_revertido": None}

    for cliente in clientes:
        k = int(rng.choice([1, 2, 3, 4], p=cc["prestamos_por_cliente"]))
        siguiente = inicio + timedelta(days=int(rng.integers(0, int(ventana * 0.85))))
        cliente.registro = siguiente - timedelta(days=int(rng.integers(0, 10)))
        for orden in range(k):
            if siguiente > corte:
                break
            id_prestamo += 1
            pesos_frec = FRECUENCIA_POR_CICLO[cliente.ciclo]
            frecuencia = str(rng.choice(FRECUENCIAS, p=pesos_frec))
            lo, hi = cp["cuotas"][frecuencia]
            n_cuotas = int(round(rng.triangular(lo, lo + (hi - lo) * 0.25, hi)))
            factor = 1.0 + 0.2 * cliente.prestamos_bien_pagados
            monto = cliente.ingreso * rng.uniform(0.3, 1.4) * factor
            monto = float(min(cp["monto_max"], max(cp["monto_min"], round(monto / 500) * 500)))
            tasa = float(rng.choice(tasas, p=pesos_tasa))
            fiador = bool(rng.random() < cp["prob_fiador"] + (0.2 if monto > 20000 else 0.0))
            prestamo = Prestamo(id_prestamo, cliente, siguiente, monto, tasa, frecuencia, n_cuotas, fiador)

            capital = round(monto / n_cuotas, 2)
            interes = round(monto * tasa / 100 / PERIODOS_POR_MES[frecuencia], 2)
            en_impago = False
            fecha_castigo = None
            tardes_en_prestamo = 0
            for numero in range(1, n_cuotas + 1):
                cap = capital if numero < n_cuotas else round(monto - capital * (n_cuotas - 1), 2)
                vence = vencimiento(siguiente, frecuencia, numero)
                cuota = {"id_prestamo": prestamo.id, "numero_cuota": numero, "fecha_vencimiento": vence, "capital": cap, "interes": interes, "liquidada": None, "_tarde7": None}
                prestamo.cuotas.append(cuota)
                if en_impago:
                    continue
                tras, antes = posicion_frente_al_cobro(cliente.ciclo, vence)
                carga = (cap + interes) * CUOTAS_POR_MES_REAL[frecuencia] / cliente.ingreso
                logit = (cb["intercepto"] + cb["perfil"][cliente.perfil] + cb["zona"]
                         + (cb["vence_antes_de_cobro"] if antes else 0.0) + (cb["vence_tras_cobro"] if tras else 0.0)
                         + cb["carga"] * (carga - 0.25) + cb["frecuencia"][frecuencia]
                         + (cb["fiador"] if fiador else 0.0)
                         + cb["prestamo_previo_bien_pagado"] * min(cliente.prestamos_bien_pagados, 3)
                         + (cb["atraso_cuota_anterior"] if cliente.ultima_tarde else 0.0)
                         + (cb["diciembre_enero"] if vence.month in (12, 1) else 0.0)
                         + cliente.disciplina + rng.normal(0, 0.3))
                p = sigmoide(logit)
                u = rng.random()
                if u < p:
                    dias = 8 + int(rng.gamma(1.6, 9.0))
                    tarde7 = True
                    tardes_en_prestamo += 1
                    # Una parte de los muy indisciplinados deja de pagar: el préstamo termina castigado.
                    if cliente.disciplina < -0.9 and rng.random() < 0.25:
                        en_impago = True
                        fecha_castigo = vence + timedelta(days=90)
                        cliente.ultima_tarde = True
                        continue
                elif u < p + min(0.35, 1.5 * p):
                    dias = int(rng.integers(1, 8))
                    tarde7 = False
                else:
                    dias = -int(rng.choice([0, 0, 0, 1, 2]))
                    tarde7 = False
                liquidada = vence + timedelta(days=dias)
                piso = max(siguiente, cliente.ultimo_pago or siguiente)
                if liquidada < piso:
                    liquidada = piso
                cuota["liquidada"] = liquidada
                cuota["_tarde7"] = (liquidada - vence).days > 7
                cliente.ultimo_pago = liquidada
                cliente.ultima_tarde = cuota["_tarde7"]
                if liquidada > corte:
                    continue
                total = cap + interes
                if rng.random() < 0.15 and (liquidada - piso).days >= 2:  # pago en dos partes
                    parte = round(total * rng.uniform(0.4, 0.7), 2)
                    primero = piso + timedelta(days=int(rng.integers(0, (liquidada - piso).days)))
                    pagos.append(nuevo_pago(prestamo, primero, parte))
                    pagos.append(nuevo_pago(prestamo, liquidada, total - parte))
                else:
                    anterior = pagos[-1] if pagos else None
                    if (anterior and anterior["id_prestamo"] == prestamo.id and anterior["fecha_pago"] == liquidada
                            and anterior["id_pago_revertido"] is None and anterior["monto"] > 0):
                        anterior["monto"] = round(anterior["monto"] + total, 2)  # un solo pago que cubre varias cuotas
                    else:
                        pagos.append(nuevo_pago(prestamo, liquidada, total))
                    if rng.random() < 0.01:  # error real del cobrador, corregido con un reverso (no es suciedad)
                        malo = nuevo_pago(prestamo, liquidada, total)
                        pagos.append(malo)
                        reverso = nuevo_pago(prestamo, liquidada, -total)
                        reverso["id_pago_revertido"] = malo["id_pago"]
                        pagos.append(reverso)

            ultima = prestamo.cuotas[-1]
            if en_impago:
                if fecha_castigo and fecha_castigo <= corte:
                    prestamo.estado, prestamo.cierre = "WRITTEN_OFF", fecha_castigo
            elif ultima["liquidada"] and ultima["liquidada"] <= corte:
                prestamo.estado, prestamo.cierre = "PAID_OFF", ultima["liquidada"]
                if tardes_en_prestamo == 0:
                    cliente.prestamos_bien_pagados += 1
            prestamos.append(prestamo)
            fin = ultima["liquidada"] or ultima["fecha_vencimiento"]
            siguiente = fin + timedelta(days=int(rng.integers(3, 60)))
            if en_impago:
                break

    # ---------------- Tablas de origen ----------------
    usados = {p.cliente.id for p in prestamos}
    clientes_raw = pd.DataFrame([{
        "id_cliente": c.id, "perfil_laboral": c.perfil, "ciclo_ingreso": c.ciclo, "rango_ingreso": c.rango,
        "zona": c.zona, "fecha_registro": c.registro} for c in clientes if c.id in usados])
    prestamos_raw = pd.DataFrame([{
        "id_prestamo": p.id, "codigo": f"PR-{p.id:04d}", "id_cliente": p.cliente.id, "fecha_desembolso": p.desembolso,
        "monto_capital": p.monto, "tasa_mensual_pct": p.tasa, "frecuencia_pago": p.frecuencia, "num_cuotas": p.n_cuotas,
        "metodo_interes": "FLAT", "tiene_fiador": p.fiador, "estado": p.estado, "fecha_cierre": p.cierre} for p in prestamos])
    cuotas_raw = pd.DataFrame([{k: v for k, v in c.items() if k not in ("liquidada", "_tarde7")} for p in prestamos for c in p.cuotas])
    verdad = pd.DataFrame([{"id_prestamo": c["id_prestamo"], "numero_cuota": c["numero_cuota"], "liquidada_real": c["liquidada"]} for p in prestamos for c in p.cuotas])
    pagos_raw = pd.DataFrame(pagos).sort_values(["fecha_pago", "id_pago"]).reset_index(drop=True)
    pagos_raw["id_pago_revertido"] = pagos_raw["id_pago_revertido"].astype("Int64")

    tablas = {"clientes": clientes_raw, "prestamos": prestamos_raw, "cuotas": cuotas_raw, "pagos": pagos_raw}
    sembrado = ensuciar(tablas, config, rng)
    return {**tablas, "_verdad": verdad, "_sembrado": sembrado}


# ---------------- Suciedad controlada ----------------
VARIANTES = {
    "zona": {"SAN_NICOLAS": ["San Nicolás", "san nicolas", " SAN NICOLAS"], "SANTA_ROSA": ["Sta. Rosa", "Santa Rosa", "santa_rosa "],
             "SANTA_RITA": ["Santa Rita", "STA RITA"], "COPAN_RUINAS": ["Copán Ruinas", "copan ruinas", "COPAN RUINAS"], "OTRA_ZONA": ["Otra zona", "otra"]},
    "perfil_laboral": {"EMPLEADO_PLANILLA": ["Empleado planilla", "EMP. PLANILLA"], "EMPLEADO_PUBLICO": ["Empleado público", "emp publico"],
                       "COMERCIANTE": ["Comerciante", "COMERC.", " comerciante "], "AGRICULTOR_JORNALERO": ["Jornalero", "agricultor", "Agricultor/Jornalero"],
                       "TRANSPORTE_SERVICIOS": ["Transporte", "transporte y servicios"]},
    "ciclo_ingreso": {"SEMANAL": ["Semanal", "semanal "], "QUINCENAL": ["Quincenal", "QUINC."], "MENSUAL": ["Mensual", "mensual"], "VARIABLE": ["Variable", "var."]},
}


def ensuciar(t: dict[str, pd.DataFrame], config: Config, rng: np.random.Generator) -> dict:
    s = config["suciedad"]
    registro: dict = {}

    def elegir(df: pd.DataFrame, fraccion: float) -> np.ndarray:
        n = max(1, int(round(len(df) * fraccion)))
        return rng.choice(df.index.to_numpy(), size=n, replace=False)

    # Categorías mal escritas y nulos (clientes)
    c = t["clientes"]
    registro["categorias_inconsistentes"] = 0
    registro["nulos"] = {}
    for col in ("zona", "perfil_laboral", "ciclo_ingreso"):
        idx = elegir(c, s["categorias_inconsistentes"] / 3)
        for i in idx:
            c.at[i, col] = str(rng.choice(VARIANTES[col][c.at[i, col]]))
        registro["categorias_inconsistentes"] += len(idx)
        libres = c.index.difference(idx)
        nulos = rng.choice(libres.to_numpy(), size=int(round(len(c) * s["nulos_categorias"])), replace=False)
        c.loc[nulos, col] = None
        registro["nulos"][col] = len(nulos)

    # Montos negativos en préstamos
    p = t["prestamos"]
    idx = elegir(p, s["montos_negativos"])
    p.loc[idx, "monto_capital"] = -p.loc[idx, "monto_capital"]
    registro["prestamos_monto_negativo"] = sorted(int(x) for x in p.loc[idx, "id_prestamo"])

    # Pagos con fecha anterior al desembolso
    g = t["pagos"]
    normales = g[g["id_pago_revertido"].isna() & (g["monto"] > 0)]
    desembolso = p.set_index("id_prestamo")["fecha_desembolso"]
    idx = elegir(normales, s["pago_antes_desembolso"])
    for i in idx:
        g.at[i, "fecha_pago"] = desembolso[g.at[i, "id_prestamo"]] - timedelta(days=int(rng.integers(1, 40)))
    registro["pagos_antes_desembolso"] = len(idx)

    # Pagos registrados dos veces (mismo préstamo, monto y fecha; otro id)
    normales = g[g["id_pago_revertido"].isna() & (g["monto"] > 0)].drop(index=idx, errors="ignore")
    dobles = g.loc[elegir(normales, s["pagos_dobles"])].copy()
    dobles["id_pago"] = np.arange(g["id_pago"].max() + 1, g["id_pago"].max() + 1 + len(dobles))
    registro["pagos_dobles"] = len(dobles)

    # Pagos que apuntan a préstamos inexistentes
    huerfanos = g.loc[elegir(normales, s["pagos_huerfanos"])].copy()
    huerfanos["id_pago"] = np.arange(dobles["id_pago"].max() + 1, dobles["id_pago"].max() + 1 + len(huerfanos))
    huerfanos["id_prestamo"] = huerfanos["id_prestamo"] + 90000
    registro["pagos_huerfanos"] = len(huerfanos)
    g = pd.concat([g, dobles, huerfanos], ignore_index=True)

    # Filas duplicadas exactas en las cuatro tablas
    registro["duplicados"] = {}
    for nombre, df in (("clientes", c), ("prestamos", p), ("cuotas", t["cuotas"]), ("pagos", g)):
        copia = df.loc[elegir(df, s["duplicados"])]
        registro["duplicados"][nombre] = len(copia)
        df = pd.concat([df, copia], ignore_index=True).sample(frac=1.0, random_state=int(rng.integers(0, 1_000_000))).reset_index(drop=True)
        t[nombre] = df
    return registro


def main() -> None:
    config = cargar_config()
    asegurar_carpetas()
    datos = generar(config)
    for nombre in ("clientes", "prestamos", "cuotas", "pagos"):
        datos[nombre].to_csv(RAW / f"{nombre}_raw.csv", index=False)
    datos["_verdad"].to_csv(DATOS / "verdad_liquidacion.csv", index=False)
    with open(DATOS / "sembrado.json", "w", encoding="utf-8") as archivo:
        json.dump(datos["_sembrado"], archivo, ensure_ascii=False, indent=2, default=str)
    for nombre in ("clientes", "prestamos", "cuotas", "pagos"):
        print(f"{nombre}_raw.csv: {len(datos[nombre]):,} filas")


if __name__ == "__main__":
    main()
