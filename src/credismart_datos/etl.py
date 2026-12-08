"""ETL: origen → staging → limpieza (con tabla de rechazos) → modelo dimensional en PostgreSQL.

- La extracción es un adaptador: hoy lee los CSV del generador; `extraer_credismart.py` produce los mismos CSV desde la API de
  solo lectura de CrediSmart, así que el resto del proceso no cambia.
- Nada se elimina en silencio: cada fila descartada va a `dwh.rechazos` con su motivo.
- La carga es completa e idempotente dentro de una transacción: correrla dos veces deja el mismo resultado.
"""
from __future__ import annotations

import json
import os
import shutil
import unicodedata
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from .config import DATOS, RAW, SALIDAS, SQL, Config, asegurar_carpetas, cargar_config

CATALOGO = {
    "zona": {"SAN_NICOLAS": "SAN_NICOLAS", "SANTA_ROSA": "SANTA_ROSA", "STA_ROSA": "SANTA_ROSA", "SANTA_RITA": "SANTA_RITA",
             "STA_RITA": "SANTA_RITA", "COPAN_RUINAS": "COPAN_RUINAS", "OTRA_ZONA": "OTRA_ZONA", "OTRA": "OTRA_ZONA"},
    "perfil_laboral": {"EMPLEADO_PLANILLA": "EMPLEADO_PLANILLA", "EMP_PLANILLA": "EMPLEADO_PLANILLA", "EMPLEADO_PUBLICO": "EMPLEADO_PUBLICO",
                       "EMP_PUBLICO": "EMPLEADO_PUBLICO", "COMERCIANTE": "COMERCIANTE", "COMERC": "COMERCIANTE",
                       "AGRICULTOR_JORNALERO": "AGRICULTOR_JORNALERO", "AGRICULTOR": "AGRICULTOR_JORNALERO", "JORNALERO": "AGRICULTOR_JORNALERO",
                       "TRANSPORTE_SERVICIOS": "TRANSPORTE_SERVICIOS", "TRANSPORTE": "TRANSPORTE_SERVICIOS", "TRANSPORTE_Y_SERVICIOS": "TRANSPORTE_SERVICIOS"},
    "ciclo_ingreso": {"SEMANAL": "SEMANAL", "QUINCENAL": "QUINCENAL", "QUINC": "QUINCENAL", "MENSUAL": "MENSUAL", "VARIABLE": "VARIABLE", "VAR": "VARIABLE"},
    "rango_ingreso": {"BAJO": "BAJO", "MEDIO": "MEDIO", "ALTO": "ALTO"},
}
NO_REPORTADO = "NO_REPORTADO"


def normalizar_texto(valor) -> str | None:
    if valor is None or (isinstance(valor, float) and np.isnan(valor)) or str(valor).strip() == "":
        return None
    texto = unicodedata.normalize("NFKD", str(valor)).encode("ascii", "ignore").decode()
    for signo in "./-":
        texto = texto.replace(signo, " ")
    return "_".join(texto.upper().split())


# ---------------------------------------------------------------- Extracción
def extraer(corrida: str) -> dict[str, pd.DataFrame]:
    """Lee los CSV de origen como texto y guarda una copia intacta con la fecha de la corrida."""
    destino = DATOS / "corridas" / corrida
    destino.mkdir(parents=True, exist_ok=True)
    tablas = {}
    for nombre in ("clientes", "prestamos", "cuotas", "pagos"):
        origen = RAW / f"{nombre}_raw.csv"
        shutil.copy(origen, destino / origen.name)
        tablas[nombre] = pd.read_csv(origen, dtype=str, keep_default_na=False).replace({"": None})
    return tablas


# ---------------------------------------------------------------- Limpieza
class Rechazos:
    def __init__(self) -> None:
        self.filas: list[dict] = []

    def agregar(self, tabla: str, df: pd.DataFrame, llave: list[str], motivo: str, detalle: str | None = None) -> None:
        for _, fila in df.iterrows():
            self.filas.append({"tabla": tabla, "llave": "|".join(str(fila[c]) for c in llave), "motivo": motivo, "detalle": detalle})

    def tabla(self) -> pd.DataFrame:
        return pd.DataFrame(self.filas, columns=["tabla", "llave", "motivo", "detalle"])


def quitar_duplicados(df: pd.DataFrame, llave: list[str], tabla: str, rechazos: Rechazos) -> pd.DataFrame:
    repetidos = df.duplicated(subset=llave, keep="first")
    rechazos.agregar(tabla, df[repetidos], llave, "DUPLICADO", "Misma llave natural; se conserva el primer registro")
    return df[~repetidos].copy()


def limpiar(raw: dict[str, pd.DataFrame], config: Config) -> tuple[dict[str, pd.DataFrame], Rechazos, dict]:
    rechazos = Rechazos()
    hallazgos: dict = {"nulos": {}, "categorias_corregidas": 0}
    corte = config.corte

    # ---------- Clientes ----------
    c = quitar_duplicados(raw["clientes"], ["id_cliente"], "clientes", rechazos)
    for col, catalogo in CATALOGO.items():
        normal = c[col].map(normalizar_texto)
        nulos = normal.isna()
        hallazgos["nulos"][col] = int(nulos.sum())
        mapeado = normal.map(catalogo)
        hallazgos["categorias_corregidas"] += int(((c[col] != mapeado) & mapeado.notna() & ~nulos).sum())
        desconocido = mapeado.isna() & ~nulos
        if desconocido.any():
            rechazos.agregar("clientes", c[desconocido], ["id_cliente"], "CATEGORIA_DESCONOCIDA", col)
        c[col] = mapeado.fillna(NO_REPORTADO)  # no se imputa por la moda: no se inventa información
    c["id_cliente"] = c["id_cliente"].astype(int)

    # ---------- Préstamos ----------
    p = quitar_duplicados(raw["prestamos"], ["id_prestamo"], "prestamos", rechazos)
    for col in ("id_prestamo", "id_cliente", "num_cuotas"):
        p[col] = p[col].astype(int)
    p["monto_capital"] = p["monto_capital"].astype(float)
    p["tasa_mensual_pct"] = p["tasa_mensual_pct"].astype(float)
    p["fecha_desembolso"] = pd.to_datetime(p["fecha_desembolso"]).dt.date
    p["fecha_cierre"] = pd.to_datetime(p["fecha_cierre"]).dt.date
    p["tiene_fiador"] = p["tiene_fiador"].map({"True": True, "False": False, "true": True, "false": False})
    malos = p["monto_capital"] <= 0
    rechazos.agregar("prestamos", p[malos], ["id_prestamo"], "MONTO_NEGATIVO", "Monto de capital cero o negativo")
    p = p[~malos]
    huerfano = ~p["id_cliente"].isin(c["id_cliente"])
    rechazos.agregar("prestamos", p[huerfano], ["id_prestamo"], "INTEGRIDAD", "Cliente inexistente")
    p = p[~huerfano].copy()
    # Atípicos válidos: se conservan y se marcan (1.5 × IQR por frecuencia de pago)
    p["es_atipico"] = False
    for _, grupo in p.groupby("frecuencia_pago"):
        q1, q3 = grupo["monto_capital"].quantile([0.25, 0.75])
        limite = q3 + 1.5 * (q3 - q1)
        p.loc[grupo.index, "es_atipico"] = grupo["monto_capital"] > limite
    p = p.sort_values(["id_cliente", "fecha_desembolso", "id_prestamo"])
    p["numero_prestamo_cliente"] = p.groupby("id_cliente").cumcount() + 1

    # ---------- Cuotas ----------
    q = quitar_duplicados(raw["cuotas"], ["id_prestamo", "numero_cuota"], "cuotas", rechazos)
    q["id_prestamo"] = q["id_prestamo"].astype(int)
    q["numero_cuota"] = q["numero_cuota"].astype(int)
    q["fecha_vencimiento"] = pd.to_datetime(q["fecha_vencimiento"]).dt.date
    q["monto_cuota"] = (q["capital"].astype(float) + q["interes"].astype(float)).round(2)
    sin_prestamo = ~q["id_prestamo"].isin(p["id_prestamo"])
    rechazos.agregar("cuotas", q[sin_prestamo], ["id_prestamo", "numero_cuota"], "INTEGRIDAD", "Préstamo inexistente o rechazado")
    q = q[~sin_prestamo].sort_values(["id_prestamo", "numero_cuota"]).reset_index(drop=True)
    q["id_cuota"] = np.arange(1, len(q) + 1)
    q = q.merge(p[["id_prestamo", "id_cliente"]], on="id_prestamo")
    totales = q.groupby("id_prestamo")["monto_cuota"].sum().round(2)
    p["total_a_pagar"] = p["id_prestamo"].map(totales)

    # ---------- Pagos ----------
    g = quitar_duplicados(raw["pagos"], ["id_pago"], "pagos", rechazos)
    g["id_pago"] = g["id_pago"].astype(int)
    g["id_prestamo"] = g["id_prestamo"].astype(int)
    g["monto"] = g["monto"].astype(float)
    g["fecha_pago"] = pd.to_datetime(g["fecha_pago"]).dt.date
    g["id_pago_revertido"] = pd.to_numeric(g["id_pago_revertido"]).astype("Int64")
    todos_los_prestamos = set(raw["prestamos"]["id_prestamo"].astype(int))
    huerfano = ~g["id_prestamo"].isin(todos_los_prestamos)
    rechazos.agregar("pagos", g[huerfano], ["id_pago"], "INTEGRIDAD", "Préstamo inexistente")
    g = g[~huerfano]
    de_rechazado = ~g["id_prestamo"].isin(p["id_prestamo"])
    rechazos.agregar("pagos", g[de_rechazado], ["id_pago"], "PRESTAMO_RECHAZADO", "Su préstamo se rechazó en la limpieza")
    g = g[~de_rechazado].copy()
    # Reversos: el original queda REVERSADO y el reverso como REVERSO; ninguno cuenta para el atraso.
    g["estado_pago"] = "REGISTRADO"
    es_reverso = g["id_pago_revertido"].notna()
    g.loc[es_reverso, "estado_pago"] = "REVERSO"
    g.loc[g["id_pago"].isin(g.loc[es_reverso, "id_pago_revertido"].astype(int)), "estado_pago"] = "REVERSADO"
    negativo = (g["monto"] <= 0) & ~es_reverso
    rechazos.agregar("pagos", g[negativo], ["id_pago"], "MONTO_NEGATIVO", "Pago con monto cero o negativo sin ser reverso")
    g = g[~negativo]
    desembolso = p.set_index("id_prestamo")["fecha_desembolso"]
    antes = g["fecha_pago"] < g["id_prestamo"].map(desembolso)
    rechazos.agregar("pagos", g[antes], ["id_pago"], "FECHA_INCOHERENTE", "Pago anterior al desembolso")
    g = g[~antes]
    registrados = g[g["estado_pago"] == "REGISTRADO"].sort_values("id_pago")
    doble = registrados.duplicated(subset=["id_prestamo", "fecha_pago", "monto"], keep="first")
    rechazos.agregar("pagos", registrados[doble], ["id_pago"], "PAGO_DOBLE", "Mismo préstamo, monto y fecha que otro pago")
    g = g[~g["id_pago"].isin(registrados.loc[doble, "id_pago"])].copy()
    posteriores = g["fecha_pago"] > corte
    rechazos.agregar("pagos", g[posteriores], ["id_pago"], "FECHA_FUTURA", "Pago posterior al corte de datos")
    g = g[~posteriores].copy()

    # ---------- Liquidación de cuotas (orden de CrediSmart: la cuota más vieja primero) ----------
    q, g = liquidar(q, g)
    q["dias_atraso"] = [(f - v).days if f is not None else None for f, v in zip(q["fecha_pago_completo"], q["fecha_vencimiento"])]
    q["dias_atraso"] = q["dias_atraso"].astype("Int64")
    observable = q["fecha_vencimiento"] <= corte - timedelta(days=config["modelo"]["umbral_atraso"] + 1)
    etiqueta = q["fecha_pago_completo"].isna() | (q["dias_atraso"].fillna(0) > config["modelo"]["umbral_atraso"])
    q["atraso_7d"] = pd.array(np.where(observable, etiqueta, None), dtype="boolean")

    fecha_alta = p.groupby("id_cliente")["fecha_desembolso"].min()
    c["fecha_alta"] = c["id_cliente"].map(fecha_alta)
    sin_prestamos = c["fecha_alta"].isna()
    rechazos.agregar("clientes", c[sin_prestamos], ["id_cliente"], "SIN_PRESTAMOS", "Cliente sin préstamos válidos")
    c = c[~sin_prestamos].copy()
    return {"clientes": c, "prestamos": p, "cuotas": q, "pagos": g}, rechazos, hallazgos


def liquidar(cuotas: pd.DataFrame, pagos: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Reparte los pagos válidos cuota por cuota (la más vieja primero) y devuelve la fecha en que cada una quedó saldada."""
    validos = pagos[pagos["estado_pago"] == "REGISTRADO"].sort_values(["id_prestamo", "fecha_pago", "id_pago"])
    por_prestamo = {k: v for k, v in validos.groupby("id_prestamo")}
    fechas: dict[int, date | None] = {}
    cuota_principal: dict[int, int] = {}
    for id_prestamo, plan in cuotas.groupby("id_prestamo"):
        plan = plan.sort_values("numero_cuota")
        pendientes = list(zip(plan["id_cuota"], plan["monto_cuota"]))
        i, saldo = 0, pendientes[0][1] if pendientes else 0.0
        for _, pago in por_prestamo.get(id_prestamo, pd.DataFrame()).iterrows():
            resto = pago["monto"]
            aplicado: dict[int, float] = {}
            while resto > 0.005 and i < len(pendientes):
                usar = min(resto, saldo)
                aplicado[pendientes[i][0]] = aplicado.get(pendientes[i][0], 0.0) + usar
                resto -= usar
                saldo -= usar
                if saldo <= 0.005:
                    fechas[pendientes[i][0]] = pago["fecha_pago"]
                    i += 1
                    saldo = pendientes[i][1] if i < len(pendientes) else 0.0
            if aplicado:
                cuota_principal[pago["id_pago"]] = max(aplicado, key=aplicado.get)
    cuotas = cuotas.copy()
    cuotas["fecha_pago_completo"] = cuotas["id_cuota"].map(fechas)
    cuotas["fecha_pago_completo"] = cuotas["fecha_pago_completo"].astype(object).where(cuotas["fecha_pago_completo"].notna(), None)
    pagos = pagos.copy()
    pagos["id_cuota"] = pagos["id_pago"].map(cuota_principal).astype("Int64")
    return cuotas, pagos


# ---------------------------------------------------------------- Dimensión de fechas
def dim_fecha(desde: date, hasta: date) -> pd.DataFrame:
    dias = pd.date_range(desde, hasta, freq="D")
    df = pd.DataFrame({"fecha": dias.date})
    df["id_fecha"] = dias.strftime("%Y%m%d").astype(int)
    df["anio"], df["mes"], df["dia"] = dias.year, dias.month, dias.day
    df["dia_semana"] = dias.dayofweek + 1
    df["quincena"] = np.where(dias.day <= 15, 1, 2)
    df["semana_del_mes"] = np.minimum((dias.day - 1) // 7 + 1, 5)
    df["es_fin_de_mes"] = (dias + pd.Timedelta(days=3)).month != dias.month
    return df[["id_fecha", "fecha", "anio", "mes", "dia", "dia_semana", "quincena", "semana_del_mes", "es_fin_de_mes"]]


def id_fecha(serie: pd.Series) -> pd.Series:
    return pd.to_datetime(serie).dt.strftime("%Y%m%d").astype(int)


# ---------------------------------------------------------------- Calidad
def reporte_calidad(raw: dict, limpio: dict, rechazos: pd.DataFrame, hallazgos: dict, sembrado: dict | None) -> tuple[pd.DataFrame, pd.DataFrame]:
    medidas = []
    for col in ("zona", "perfil_laboral", "ciclo_ingreso"):
        antes = raw["clientes"][col].notna().mean()
        despues = (limpio["clientes"][col] != NO_REPORTADO).mean()
        medidas.append({"medida": "completitud", "tabla": f"clientes.{col}", "valor": round(100 * antes, 2), "detalle": f"% no nulo en origen; {round(100 * despues, 2)} % con valor real tras limpiar (resto = NO_REPORTADO)"})
    llaves = {"clientes": ["id_cliente"], "prestamos": ["id_prestamo"], "cuotas": ["id_prestamo", "numero_cuota"], "pagos": ["id_pago"]}
    for tabla, llave in llaves.items():
        medidas.append({"medida": "unicidad", "tabla": tabla, "valor": int(raw[tabla].duplicated(subset=llave).sum()), "detalle": "duplicados en origen"})
        medidas.append({"medida": "unicidad", "tabla": tabla, "valor": int(limpio[tabla].duplicated(subset=llave).sum()), "detalle": "duplicados tras limpiar"})
        validos = len(limpio[tabla]) / max(1, len(raw[tabla]))
        medidas.append({"medida": "validez", "tabla": tabla, "valor": round(100 * validos, 2), "detalle": f"{len(limpio[tabla]):,} de {len(raw[tabla]):,} filas pasan las reglas"})
    fk = limpio["cuotas"]["id_prestamo"].isin(limpio["prestamos"]["id_prestamo"]).mean() * limpio["pagos"]["id_prestamo"].isin(limpio["prestamos"]["id_prestamo"]).mean()
    medidas.append({"medida": "consistencia", "tabla": "todas", "valor": round(100 * fk, 2), "detalle": "% de llaves foráneas con correspondencia tras limpiar"})

    conteo = rechazos.groupby(["tabla", "motivo"]).size()
    def detectado(tabla: str, motivo: str) -> int:
        return int(conteo.get((tabla, motivo), 0))
    s = sembrado or {}
    dup = s.get("duplicados", {})
    filas = [
        ("Clientes duplicados", dup.get("clientes"), detectado("clientes", "DUPLICADO")),
        ("Préstamos duplicados", dup.get("prestamos"), detectado("prestamos", "DUPLICADO")),
        ("Cuotas duplicadas", dup.get("cuotas"), detectado("cuotas", "DUPLICADO")),
        ("Pagos duplicados (misma fila)", dup.get("pagos"), detectado("pagos", "DUPLICADO")),
        ("Nulos en zona", s.get("nulos", {}).get("zona"), hallazgos["nulos"]["zona"]),
        ("Nulos en perfil laboral", s.get("nulos", {}).get("perfil_laboral"), hallazgos["nulos"]["perfil_laboral"]),
        ("Nulos en ciclo de ingreso", s.get("nulos", {}).get("ciclo_ingreso"), hallazgos["nulos"]["ciclo_ingreso"]),
        ("Categorías mal escritas", s.get("categorias_inconsistentes"), hallazgos["categorias_corregidas"]),
        ("Préstamos con monto negativo", len(s.get("prestamos_monto_negativo", [])) if s else None, detectado("prestamos", "MONTO_NEGATIVO")),
        ("Pagos anteriores al desembolso", s.get("pagos_antes_desembolso"), detectado("pagos", "FECHA_INCOHERENTE")),
        ("Pagos registrados dos veces", s.get("pagos_dobles"), detectado("pagos", "PAGO_DOBLE")),
        ("Pagos de préstamos inexistentes", s.get("pagos_huerfanos"), detectado("pagos", "INTEGRIDAD")),
    ]
    sembrado_vs = pd.DataFrame(filas, columns=["error", "sembrado", "detectado"])
    return pd.DataFrame(medidas), sembrado_vs


# ---------------------------------------------------------------- Carga en PostgreSQL
def url_base() -> str:
    return os.environ.get("DATABASE_URL", "postgresql://postgres@localhost:5432/credismart_analitica")


def cargar_postgres(raw: dict, tablas: dict[str, pd.DataFrame]) -> bool:
    try:
        import psycopg
    except ImportError:
        print("psycopg no está instalado: se omite la carga en PostgreSQL (los CSV del modelo dimensional sí se escriben).")
        return False
    try:
        conexion = psycopg.connect(url_base(), connect_timeout=5)
    except Exception as error:  # noqa: BLE001 - se informa y se continúa con los CSV
        print(f"No hay PostgreSQL disponible ({error.__class__.__name__}): se omite la carga. Define DATABASE_URL para cargar.")
        return False
    orden = ["dim_fecha", "dim_cliente", "dim_prestamo", "fact_cuota", "fact_pago", "rechazos", "calidad"]
    with conexion, conexion.cursor() as cur:  # una sola transacción: o se carga todo o nada
        cur.execute((SQL / "ddl.sql").read_text(encoding="utf-8"))
        for nombre, df in raw.items():
            copiar(cur, f"staging.{nombre}_raw", df)
        for nombre in orden:
            copiar(cur, f"dwh.{nombre}", tablas[nombre])
    conexion.close()
    return True


def copiar(cur, tabla: str, df: pd.DataFrame) -> None:
    columnas = ", ".join(df.columns)
    with cur.copy(f"COPY {tabla} ({columnas}) FROM STDIN") as copia:
        for fila in df.itertuples(index=False):
            copia.write_row([None if (not isinstance(v, (list, dict)) and pd.isna(v)) else (bool(v) if isinstance(v, np.bool_) else v) for v in fila])


# ---------------------------------------------------------------- Orquestación del ETL
def ejecutar(config: Config | None = None) -> dict:
    config = config or cargar_config()
    asegurar_carpetas()
    corrida = datetime.now().strftime("%Y%m%d-%H%M%S")
    raw = extraer(corrida)
    limpio, rechazos, hallazgos = limpiar(raw, config)
    sembrado = json.loads((DATOS / "sembrado.json").read_text(encoding="utf-8")) if (DATOS / "sembrado.json").exists() else None
    medidas, sembrado_vs = reporte_calidad(raw, limpio, rechazos.tabla(), hallazgos, sembrado)

    c, p, q, g = limpio["clientes"], limpio["prestamos"], limpio["cuotas"], limpio["pagos"]
    fechas = dim_fecha(config.inicio - timedelta(days=60), config.corte + timedelta(days=400))
    tablas = {
        "dim_fecha": fechas,
        "dim_cliente": c[["id_cliente", "perfil_laboral", "ciclo_ingreso", "rango_ingreso", "zona", "fecha_alta"]],
        "dim_prestamo": p[["id_prestamo", "codigo", "id_cliente", "fecha_desembolso", "monto_capital", "tasa_mensual_pct", "frecuencia_pago",
                           "num_cuotas", "metodo_interes", "total_a_pagar", "tiene_fiador", "numero_prestamo_cliente", "estado", "fecha_cierre", "es_atipico"]],
        "fact_cuota": q.assign(id_fecha_vencimiento=id_fecha(q["fecha_vencimiento"]))[
            ["id_cuota", "id_prestamo", "id_cliente", "numero_cuota", "id_fecha_vencimiento", "monto_cuota", "fecha_pago_completo", "dias_atraso", "atraso_7d"]],
        "fact_pago": g.assign(id_fecha_pago=id_fecha(g["fecha_pago"]), monto_pagado=g["monto"], medio_pago=g["metodo"])[
            ["id_pago", "id_prestamo", "id_cuota", "id_fecha_pago", "monto_pagado", "medio_pago", "estado_pago"]],
        "rechazos": rechazos.tabla(),
        "calidad": medidas,
    }
    salida = SALIDAS / "dwh"
    salida.mkdir(parents=True, exist_ok=True)
    for nombre, df in tablas.items():
        df.to_csv(salida / f"{nombre}.csv", index=False)
    sembrado_vs.to_csv(SALIDAS / "calidad_sembrado_vs_detectado.csv", index=False)
    en_postgres = cargar_postgres(raw, tablas)
    resumen = {
        "corrida": corrida,
        "filas_origen": {k: len(v) for k, v in raw.items()},
        "filas_limpias": {k: len(v) for k, v in limpio.items()},
        "rechazos_por_motivo": rechazos.tabla().groupby(["tabla", "motivo"]).size().rename("filas").reset_index().to_dict("records"),
        "cuotas_con_etiqueta": int(q["atraso_7d"].notna().sum()),
        "tasa_atraso_7d": round(float(q["atraso_7d"].dropna().astype(float).mean()), 4),
        "cargado_en_postgres": en_postgres,
    }
    (SALIDAS / "resumen_etl.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return {"tablas": tablas, "limpio": limpio, "raw": raw, "resumen": resumen, "sembrado_vs": sembrado_vs}


if __name__ == "__main__":
    r = ejecutar()
    print(json.dumps(r["resumen"], ensure_ascii=False, indent=2, default=str))
    print(r["sembrado_vs"].to_string(index=False))
