"""Entrenamiento y evaluación: regresión logística (modelo principal), bosque aleatorio (comparación) y tres líneas base.

Validación temporal: se entrena con los primeros 12 meses y se evalúa con los 6 siguientes (como en el uso real).
Dentro del entrenamiento, el hiperparámetro se elige con validación cruzada por bloques de tiempo.
"""
from __future__ import annotations

import json
import math
from datetime import date

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, roc_auc_score
from sklearn.model_selection import GridSearchCV, TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer, OneHotEncoder, StandardScaler

from .config import SALIDAS, Config, cargar_config

VERSION = "riesgo-cuota-v1"

NUMERICAS_LOG = ["monto_cuota", "cuotas_previas_total", "dias_atraso_promedio_previo", "dias_atraso_ultima_cuota", "atrasos_7d_previos"]
# numero_prestamo_cliente queda fuera: VIF de 22 en el EDA (lo explican la antigüedad y los préstamos pagados).
NUMERICAS = ["tasa_mensual_pct", "num_cuotas", "proporcion_avance", "carga_relativa", "antiguedad_cliente_meses",
             "prestamos_pagados_previos", "prop_cuotas_a_tiempo", "prop_atrasos_7d_previos"]
BINARIAS = ["tiene_fiador", "es_fin_de_mes", "vence_dic_ene", "cuota_en_semana_de_pago", "vence_antes_de_cobro", "cuota_anterior_pendiente", "sin_historial"]
CATEGORICAS = {"frecuencia_pago": "MONTHLY", "perfil_laboral": "EMPLEADO_PLANILLA", "ciclo_ingreso": "QUINCENAL",
               "rango_ingreso": "MEDIO", "zona": "SAN_NICOLAS", "quincena": "1"}
PERFIL_CLIENTE = ["perfil_laboral", "ciclo_ingreso", "rango_ingreso", "zona"]
DEPENDEN_DEL_PERFIL = ["cuota_en_semana_de_pago", "vence_antes_de_cobro", "carga_relativa"]


def preparar(df: pd.DataFrame) -> pd.DataFrame:
    x = df.copy()
    x["prop_atrasos_7d_previos"] = np.where(x["cuotas_previas_total"] > 0, x["atrasos_7d_previos"] / x["cuotas_previas_total"].clip(lower=1), np.nan)
    for col in BINARIAS:
        x[col] = x[col].astype(float)
    x["quincena"] = x["quincena"].astype(str)
    return x


def columnas(excluir: list[str] | None = None) -> tuple[list, list, list, dict]:
    excluir = excluir or []
    return ([c for c in NUMERICAS_LOG if c not in excluir], [c for c in NUMERICAS if c not in excluir],
            [c for c in BINARIAS if c not in excluir], {k: v for k, v in CATEGORICAS.items() if k not in excluir})


def preprocesador(excluir: list[str] | None = None, para_arbol: bool = False) -> ColumnTransformer:
    log_cols, num_cols, bin_cols, cat_cols = columnas(excluir)
    numerico = Pipeline([("imputar", SimpleImputer(strategy="median")), ("escalar", StandardScaler())])
    logaritmo = Pipeline([("log", FunctionTransformer(np.log1p, feature_names_out="one-to-one")), ("escalar", StandardScaler())])
    if para_arbol:
        cat = OneHotEncoder(handle_unknown="ignore", sparse_output=False)
    else:
        cat = OneHotEncoder(drop=list(cat_cols.values()), handle_unknown="ignore", sparse_output=False)
    transformadores = [("log", logaritmo, log_cols), ("num", numerico, num_cols), ("bin", StandardScaler(), bin_cols)]
    if cat_cols:
        transformadores.append(("cat", cat, list(cat_cols.keys())))
    return ColumnTransformer(transformadores, verbose_feature_names_out=False)


def logistica(excluir: list[str] | None = None, pesos: str | None = None) -> Pipeline:
    return Pipeline([("prep", preprocesador(excluir)), ("modelo", LogisticRegression(C=0.3, class_weight=pesos, max_iter=3000))])


def bosque() -> Pipeline:
    return Pipeline([("prep", preprocesador(para_arbol=True)),
                     ("modelo", RandomForestClassifier(n_estimators=500, min_samples_leaf=20, max_features="sqrt", n_jobs=-1, random_state=2026))])


# ---------------------------------------------------------------- Métricas
def ganancia(y: np.ndarray, puntaje: np.ndarray, fraccion: float) -> float:
    """Porcentaje de los atrasos que caen dentro del `fraccion` de cuotas con mayor puntaje (empates repartidos al azar)."""
    rng = np.random.default_rng(0)
    orden = np.lexsort((rng.random(len(puntaje)), -puntaje))
    k = int(math.ceil(fraccion * len(puntaje)))
    return float(y[orden[:k]].sum() / max(1, y.sum()))


def metricas(y: np.ndarray, p: np.ndarray, es_probabilidad: bool = True) -> dict:
    salida = {"auc_roc": roc_auc_score(y, p), "auc_pr": average_precision_score(y, p)}
    for f in (0.10, 0.20, 0.30, 0.50):
        salida[f"ganancia_{int(f * 100)}"] = ganancia(y, p, f)
    if es_probabilidad:
        salida["brier"] = brier_score_loss(y, p)
        salida["log_loss"] = log_loss(y, np.clip(p, 1e-6, 1 - 1e-6))
    return {k: round(float(v), 4) for k, v in salida.items()}


def bootstrap_por_cliente(prueba: pd.DataFrame, puntajes: dict[str, np.ndarray], repeticiones: int = 1000, semilla: int = 2026) -> dict:
    """Intervalos del 95 % remuestreando CLIENTES (sus cuotas no son independientes)."""
    rng = np.random.default_rng(semilla)
    clientes = prueba["id_cliente"].unique()
    indices = {cl: np.flatnonzero(prueba["id_cliente"].to_numpy() == cl) for cl in clientes}
    y = prueba["y"].to_numpy()
    acumulado = {n: {"auc_roc": [], "ganancia_30": []} for n in puntajes}
    diferencias = {n: [] for n in puntajes if n != "Regresión logística"}
    for _ in range(repeticiones):
        muestra = np.concatenate([indices[c] for c in rng.choice(clientes, size=len(clientes), replace=True)])
        if y[muestra].min() == y[muestra].max():
            continue
        aucs = {}
        for nombre, s in puntajes.items():
            aucs[nombre] = roc_auc_score(y[muestra], s[muestra])
            acumulado[nombre]["auc_roc"].append(aucs[nombre])
            acumulado[nombre]["ganancia_30"].append(ganancia(y[muestra], s[muestra], 0.30))
        for nombre in diferencias:
            diferencias[nombre].append(aucs["Regresión logística"] - aucs[nombre])
    ic = {n: {m: [round(float(np.percentile(v, 2.5)), 4), round(float(np.percentile(v, 97.5)), 4)] for m, v in d.items()} for n, d in acumulado.items()}
    dif = {n: {"diferencia_auc": round(float(np.mean(v)), 4), "ic95": [round(float(np.percentile(v, 2.5)), 4), round(float(np.percentile(v, 97.5)), 4)],
               "prob_logistica_mejor": round(float(np.mean(np.array(v) > 0)), 4)} for n, v in diferencias.items()}
    return {"ic95": ic, "logistica_vs": dif}


def curva_ganancia(y: np.ndarray, p: np.ndarray, puntos: int = 50) -> list[dict]:
    return [{"contactado": round(f, 3), "capturado": round(ganancia(y, p, f), 4)} for f in np.linspace(0.02, 1.0, puntos)]


def calibracion(y: np.ndarray, p: np.ndarray, grupos: int = 10) -> list[dict]:
    df = pd.DataFrame({"y": y, "p": p})
    df["grupo"] = pd.qcut(df["p"].rank(method="first"), grupos, labels=False)
    return df.groupby("grupo").agg(predicho=("p", "mean"), observado=("y", "mean"), cuotas=("y", "size")).round(4).reset_index(drop=True).to_dict("records")


# ---------------------------------------------------------------- Razones (explicabilidad)
def nombres_salida(modelo: Pipeline) -> list[str]:
    return list(modelo.named_steps["prep"].get_feature_names_out())


def frase(variable: str, fila: pd.Series) -> str:
    perfiles = {"COMERCIANTE": "comerciante", "AGRICULTOR_JORNALERO": "agricultor o jornalero", "TRANSPORTE_SERVICIOS": "transporte y servicios",
                "EMPLEADO_PUBLICO": "empleado público", "EMPLEADO_PLANILLA": "empleado de planilla", "NO_REPORTADO": "sin perfil reportado"}
    if variable == "dias_atraso_ultima_cuota":
        dias = int(fila["dias_atraso_ultima_cuota"])
        return f"Su cuota anterior lleva {dias} días de atraso" if fila["cuota_anterior_pendiente"] else f"Pagó su cuota anterior con {dias} días de atraso"
    if variable == "cuota_anterior_pendiente":
        return "Tiene la cuota anterior sin pagar"
    if variable in ("atrasos_7d_previos", "prop_atrasos_7d_previos"):
        return f"{int(fila['atrasos_7d_previos'])} de sus {int(fila['cuotas_previas_total'])} cuotas anteriores pasaron de 7 días de atraso"
    if variable == "dias_atraso_promedio_previo":
        return f"Atraso promedio de {fila['dias_atraso_promedio_previo']:.1f} días en sus cuotas anteriores"
    if variable == "prop_cuotas_a_tiempo":
        return f"Solo pagó a tiempo el {100 * fila['prop_cuotas_a_tiempo']:.0f} % de sus cuotas" if not pd.isna(fila["prop_cuotas_a_tiempo"]) else "Sin cuotas anteriores para medir"
    if variable == "vence_antes_de_cobro":
        return "Vence justo antes de su día de cobro"
    if variable == "cuota_en_semana_de_pago":
        return "No vence en los días siguientes a su cobro"
    if variable == "carga_relativa":
        return f"Cuota alta para su ingreso (≈{100 * fila['carga_relativa']:.0f} % del ingreso mensual estimado)"
    if variable.startswith("perfil_laboral_"):
        return f"Ingreso de {perfiles.get(fila['perfil_laboral'], fila['perfil_laboral'].lower())}"
    if variable.startswith("ciclo_ingreso_"):
        return "Ciclo de ingreso no reportado" if fila["ciclo_ingreso"] == "NO_REPORTADO" else f"Cobra su ingreso de forma {fila['ciclo_ingreso'].lower()}"
    if variable.startswith("frecuencia_pago_"):
        return {"WEEKLY": "Paga cada semana", "BIWEEKLY": "Paga cada quincena", "MONTHLY": "Paga cada mes"}[fila["frecuencia_pago"]]
    if variable == "tiene_fiador":
        return "Préstamo sin fiador"
    if variable == "sin_historial":
        return "Cliente sin historial de pagos"
    if variable in ("antiguedad_cliente_meses", "numero_prestamo_cliente"):
        meses = int(fila["antiguedad_cliente_meses"])
        return f"Cliente reciente ({meses} {'mes' if meses == 1 else 'meses'} con el negocio)"
    if variable == "vence_dic_ene":
        return "Vence en temporada de gastos (diciembre/enero)"
    if variable == "es_fin_de_mes":
        return "Vence a fin de mes"
    if variable == "monto_cuota":
        return f"Cuota alta (L {fila['monto_cuota']:,.2f})"
    if variable.startswith("rango_ingreso_"):
        return f"Rango de ingreso {fila['rango_ingreso'].lower()}"
    if variable.startswith("zona_"):
        return f"Zona {fila['zona'].replace('_', ' ').title()}"
    return variable.replace("_", " ")


# Solo se muestran como razones las variables que una persona puede entender y sobre las que puede actuar.
EXPLICABLES = ("cuota_anterior_pendiente", "dias_atraso_ultima_cuota", "atrasos_7d_previos", "prop_atrasos_7d_previos", "dias_atraso_promedio_previo",
               "prop_cuotas_a_tiempo", "carga_relativa", "cuota_en_semana_de_pago", "vence_antes_de_cobro", "vence_dic_ene", "es_fin_de_mes",
               "tiene_fiador", "sin_historial", "antiguedad_cliente_meses", "numero_prestamo_cliente", "ciclo_ingreso_", "frecuencia_pago_", "perfil_laboral_")


def razones(modelo: Pipeline, x: pd.DataFrame, cuantas: int = 3) -> list[list[str]]:
    prep = modelo.named_steps["prep"]
    coef = modelo.named_steps["modelo"].coef_[0]
    nombres = nombres_salida(modelo)
    z = prep.transform(x)
    aportes = z * coef
    base = {n: n for n in nombres}
    for col in CATEGORICAS:
        for n in nombres:
            if n.startswith(col + "_"):
                base[n] = n
    salida = []
    for i in range(len(x)):
        orden = np.argsort(-aportes[i])
        frases, vistas = [], set()
        for j in orden:
            if aportes[i, j] <= 0.05 or len(frases) == cuantas:
                break
            if not nombres[j].startswith(EXPLICABLES):
                continue
            texto = frase(nombres[j], x.iloc[i])
            if texto not in vistas:
                vistas.add(texto)
                frases.append(texto)
        salida.append(frases or ["Sin señales de riesgo destacadas"])
    return salida


# ---------------------------------------------------------------- Exportar el modelo (para aplicarlo dentro de CrediSmart): ver exportar_json al final


# ---------------------------------------------------------------- Ejecución
def ejecutar(config: Config | None = None) -> dict:
    config = config or cargar_config()
    df = preparar(pd.read_csv(SALIDAS / "features_cuota.csv", parse_dates=["fecha_vencimiento", "fecha_corte"]))
    df["y"] = df["atraso_7d"].map({True: 1, False: 0, "True": 1, "False": 0})
    entren = df[df["periodo"] == "ENTRENAMIENTO"].sort_values("fecha_vencimiento").reset_index(drop=True)
    prueba = df[df["periodo"] == "PRUEBA"].sort_values("fecha_vencimiento").reset_index(drop=True)
    y_tr, y_te = entren["y"].to_numpy(int), prueba["y"].to_numpy(int)

    # ---- Regresión logística: C con validación cruzada por bloques de tiempo ----
    cv = TimeSeriesSplit(n_splits=5)
    busqueda = GridSearchCV(logistica(), {"modelo__C": [0.01, 0.03, 0.1, 0.3, 1.0, 3.0]}, scoring="roc_auc", cv=cv, n_jobs=-1)
    busqueda.fit(entren, y_tr)
    mejor_c = busqueda.best_params_["modelo__C"]
    cv_resultados = [{"C": p["modelo__C"], "auc_cv": round(float(m), 4)} for p, m in zip(busqueda.cv_results_["params"], busqueda.cv_results_["mean_test_score"])]

    def entrenar_logistica(excluir=None, pesos=None) -> Pipeline:
        m = logistica(excluir, pesos)
        m.set_params(modelo__C=mejor_c)
        return m.fit(entren, y_tr)

    principal = entrenar_logistica()
    p_log = principal.predict_proba(prueba)[:, 1]

    rf_busqueda = GridSearchCV(bosque(), {"modelo__min_samples_leaf": [10, 20, 40]}, scoring="roc_auc", cv=cv, n_jobs=-1).fit(entren, y_tr)
    rf = rf_busqueda.best_estimator_
    p_rf = rf.predict_proba(prueba)[:, 1]
    p_pesos = entrenar_logistica(pesos="balanced").predict_proba(prueba)[:, 1]

    # ---- Líneas base ----
    tasa_perfil = entren.groupby("perfil_laboral")["y"].mean()
    p_perfil = prueba["perfil_laboral"].map(tasa_perfil).fillna(y_tr.mean()).to_numpy()
    p_guia = prueba["guia_riesgo_puntaje"].to_numpy(float)
    p_intuicion = (prueba["dias_atraso_ultima_cuota"] + 0.5 * prueba["cuota_anterior_pendiente"]).to_numpy(float)

    puntajes = {"Regresión logística": p_log, "Bosque aleatorio": p_rf, "Guía de riesgo actual (CrediSmart)": p_guia,
                "Intuición: atraso de la cuota anterior": p_intuicion, "Tasa por perfil laboral": p_perfil}
    tabla = {n: metricas(y_te, s, es_probabilidad=n in ("Regresión logística", "Bosque aleatorio", "Tasa por perfil laboral")) for n, s in puntajes.items()}
    tabla["Regresión logística con pesos de clase"] = metricas(y_te, p_pesos)

    # ---- Equidad: con y sin zona / perfil, y lo que CrediSmart puede calcular hoy (sin perfil del cliente) ----
    variantes = {
        "Completo": [],
        "Sin zona": ["zona"],
        "Sin zona ni perfil laboral": ["zona", "perfil_laboral"],
        "Solo historial y préstamo (lo que CrediSmart guarda hoy)": PERFIL_CLIENTE + DEPENDEN_DEL_PERFIL,
    }
    equidad = {}
    for nombre, excluir in variantes.items():
        m = principal if not excluir else entrenar_logistica(excluir)
        equidad[nombre] = metricas(y_te, m.predict_proba(prueba)[:, 1])
        if nombre.startswith("Solo historial"):
            p_hist = m.predict_proba(prueba)[:, 1]
    coef = pd.Series(principal.named_steps["modelo"].coef_[0], index=nombres_salida(principal))
    coef_zona = coef[[c for c in coef.index if c.startswith("zona_")]].round(4).to_dict()

    # Decisión de equidad (regla fijada en el avance): si quitarla cambia el AUC en menos de 0.005, se excluye.
    excluidas = []
    if equidad["Completo"]["auc_roc"] - equidad["Sin zona"]["auc_roc"] < 0.005:
        excluidas.append("zona")
    if equidad["Sin zona"]["auc_roc"] - equidad["Sin zona ni perfil laboral"]["auc_roc"] < 0.005:
        excluidas.append("perfil_laboral")
    final = entrenar_logistica(excluidas) if excluidas else principal
    p_final = final.predict_proba(prueba)[:, 1]
    tabla["Modelo final"] = metricas(y_te, p_final)
    puntajes_boot = {"Regresión logística": p_final, "Bosque aleatorio": p_rf, "Guía de riesgo actual (CrediSmart)": p_guia,
                     "Intuición: atraso de la cuota anterior": p_intuicion, "Tasa por perfil laboral": p_perfil}
    boot = bootstrap_por_cliente(prueba, puntajes_boot)

    # ---- Selección por grupos (¿a quién marca como alto riesgo?) ----
    corte_alto = float(np.quantile(p_final, 1 - config["modelo"]["niveles"]["alto"]))
    corte_medio = float(np.quantile(p_final, 1 - config["modelo"]["niveles"]["alto"] - config["modelo"]["niveles"]["medio"]))
    prueba = prueba.assign(p=p_final, alto=p_final >= corte_alto)
    por_grupo = {g: prueba.groupby(g).agg(cuotas=("y", "size"), tasa_real=("y", "mean"), prob_media=("p", "mean"), marcadas_alto=("alto", "mean")).round(4).reset_index().to_dict("records")
                 for g in ("zona", "perfil_laboral")}

    # ---- Punto de operación (alto = 20 % superior) ----
    marcadas = p_final >= corte_alto
    operacion = {
        "corte_alto": round(corte_alto, 4), "corte_medio": round(corte_medio, 4),
        "precision_alto": round(float(y_te[marcadas].mean()), 4), "sensibilidad_alto": round(float(y_te[marcadas].sum() / y_te.sum()), 4),
        "tasa_por_nivel": {n: round(float(y_te[m].mean()), 4) for n, m in
                           (("ALTO", p_final >= corte_alto), ("MEDIO", (p_final >= corte_medio) & (p_final < corte_alto)), ("BAJO", p_final < corte_medio))},
        "matriz_alto": {"vp": int((marcadas & (y_te == 1)).sum()), "fp": int((marcadas & (y_te == 0)).sum()),
                        "fn": int((~marcadas & (y_te == 1)).sum()), "vn": int((~marcadas & (y_te == 0)).sum())},
    }

    coeficientes = pd.DataFrame({"variable": nombres_salida(final), "coef": final.named_steps["modelo"].coef_[0]})
    coeficientes["odds_ratio"] = np.exp(coeficientes["coef"])
    coeficientes = coeficientes.reindex(coeficientes["coef"].abs().sort_values(ascending=False).index).round(4)

    importancias = pd.Series(rf.named_steps["modelo"].feature_importances_, index=nombres_salida(rf)).sort_values(ascending=False).round(4)

    resultado = {
        "version": VERSION,
        "datos": {"entrenamiento": {"cuotas": int(len(entren)), "tasa_atraso": round(float(y_tr.mean()), 4), "desde": str(entren["fecha_vencimiento"].min().date()), "hasta": str(entren["fecha_vencimiento"].max().date())},
                  "prueba": {"cuotas": int(len(prueba)), "tasa_atraso": round(float(y_te.mean()), 4), "desde": str(prueba["fecha_vencimiento"].min().date()), "hasta": str(prueba["fecha_vencimiento"].max().date())}},
        "c_elegido": mejor_c, "cv": cv_resultados, "rf_min_samples_leaf": rf_busqueda.best_params_["modelo__min_samples_leaf"],
        "metricas_prueba": tabla, "bootstrap": boot, "equidad": equidad, "coef_zona": coef_zona, "variables_excluidas": excluidas,
        "seleccion_por_grupo": por_grupo, "operacion": operacion,
        "metas": {"auc_minimo": config["modelo"]["meta_auc"], "auc_obtenido": tabla["Modelo final"]["auc_roc"],
                  "cumple_auc": tabla["Modelo final"]["auc_roc"] >= config["modelo"]["meta_auc"] and tabla["Modelo final"]["auc_roc"] > max(tabla["Guía de riesgo actual (CrediSmart)"]["auc_roc"], tabla["Tasa por perfil laboral"]["auc_roc"]),
                  "captura_30_obtenida": tabla["Modelo final"]["ganancia_30"], "cumple_ganancia": tabla["Modelo final"]["ganancia_30"] >= config["modelo"]["meta_ganancia"]["captura"]},
        "curvas_ganancia": {n: curva_ganancia(y_te, s) for n, s in {**puntajes_boot, "Al azar": np.random.default_rng(1).random(len(y_te))}.items()},
        "calibracion": {"Regresión logística": calibracion(y_te, p_final), "Con pesos de clase": calibracion(y_te, p_pesos), "Bosque aleatorio": calibracion(y_te, p_rf)},
    }
    (SALIDAS / "metricas.json").write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
    coeficientes.to_csv(SALIDAS / "coeficientes_logistica.csv", index=False)
    importancias.rename("importancia").to_csv(SALIDAS / "importancia_bosque.csv")
    predicciones = prueba[["id_cuota", "id_cliente", "fecha_vencimiento", "monto_cuota", "perfil_laboral", "zona", "frecuencia_pago", "guia_riesgo", "y"]].assign(
        p_logistica=p_final, p_bosque=p_rf, p_perfil=p_perfil, guia_puntaje=p_guia, intuicion=p_intuicion)
    predicciones.to_csv(SALIDAS / "predicciones_prueba.csv", index=False)

    # Modelo final reentrenado con los 18 meses observables para puntuar las cuotas por vencer (los cortes se conservan).
    todo = pd.concat([entren, prueba.drop(columns=["p", "alto"])], ignore_index=True)
    produccion = logistica(excluidas)
    produccion.set_params(modelo__C=mejor_c)
    produccion.fit(todo, todo["y"].to_numpy(int))
    joblib.dump({"modelo": produccion, "excluidas": excluidas, "cortes": operacion}, SALIDAS / "modelo_final.joblib")
    # Variante "solo historial": la que CrediSmart puede aplicar hoy (su base no guarda perfil, ciclo de ingreso ni zona).
    sin_perfil = PERFIL_CLIENTE + DEPENDEN_DEL_PERFIL
    cortes_hist = {"corte_alto": round(float(np.quantile(p_hist, 1 - config["modelo"]["niveles"]["alto"])), 4),
                   "corte_medio": round(float(np.quantile(p_hist, 1 - config["modelo"]["niveles"]["alto"] - config["modelo"]["niveles"]["medio"])), 4)}
    historial = logistica(sin_perfil)
    historial.set_params(modelo__C=mejor_c)
    historial.fit(todo, todo["y"].to_numpy(int))
    joblib.dump({"modelo": historial, "excluidas": sin_perfil, "cortes": cortes_hist}, SALIDAS / "modelo_historial.joblib")
    spec_hist = exportar_json(historial, sin_perfil, {"alto": cortes_hist["corte_alto"], "medio": cortes_hist["corte_medio"]},
                              equidad["Solo historial y préstamo (lo que CrediSmart guarda hoy)"], todo)
    (SALIDAS / f"{VERSION}-historial.json").write_text(json.dumps(spec_hist, ensure_ascii=False, indent=2), encoding="utf-8")
    spec = exportar_json(produccion, excluidas, {"alto": round(corte_alto, 4), "medio": round(corte_medio, 4)}, tabla["Modelo final"], todo)
    (SALIDAS / f"{VERSION}.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    return resultado


def exportar_json(modelo: Pipeline, excluidas: list[str], cortes: dict, metricas_prueba: dict, entrenamiento: pd.DataFrame) -> dict:
    prep = modelo.named_steps["prep"]
    reg = modelo.named_steps["modelo"]
    transf = dict((n, t) for n, t, _ in prep.transformers_)
    log_cols, num_cols, bin_cols, cat_cols = columnas(excluidas)
    coef = dict(zip(nombres_salida(modelo), reg.coef_[0]))
    spec = {
        "version": VERSION, "objetivo": "P(cuota pagada con más de 7 días de atraso), calculada 3 días antes del vencimiento",
        "variables_excluidas": excluidas, "intercepto": float(reg.intercept_[0]),
        "logaritmicas": [{"variable": c, "media": float(m), "escala": float(s), "coef": float(coef[c])} for c, m, s in zip(log_cols, transf["log"].named_steps["escalar"].mean_, transf["log"].named_steps["escalar"].scale_)],
        "numericas": [{"variable": c, "imputar": float(i), "media": float(m), "escala": float(s), "coef": float(coef[c])} for c, i, m, s in zip(num_cols, transf["num"].named_steps["imputar"].statistics_, transf["num"].named_steps["escalar"].mean_, transf["num"].named_steps["escalar"].scale_)],
        "binarias": [{"variable": c, "media": float(m), "escala": float(s), "coef": float(coef[c])} for c, m, s in zip(bin_cols, transf["bin"].mean_, transf["bin"].scale_)],
        "categoricas": [{"variable": col, "referencia": cat_cols[col], "coef": {str(c): float(coef.get(f"{col}_{c}", 0.0)) for c in cats}}
                        for col, cats in zip(cat_cols, transf["cat"].categories_)],
        "cortes_nivel": cortes, "metricas_prueba": metricas_prueba,
        "entrenado_con": {"cuotas": int(len(entrenamiento)), "desde": str(entrenamiento["fecha_vencimiento"].min().date()), "hasta": str(entrenamiento["fecha_vencimiento"].max().date())},
    }
    return spec


if __name__ == "__main__":
    r = ejecutar()
    print(json.dumps({k: r[k] for k in ("datos", "c_elegido", "metricas_prueba", "equidad", "variables_excluidas", "operacion", "metas", "coef_zona")}, ensure_ascii=False, indent=1))
    print(json.dumps(r["bootstrap"], ensure_ascii=False, indent=1))
