"""Celdas del cuaderno 01_eda.ipynb (análisis exploratorio). Lo arma y ejecuta scripts/construir_notebooks.py."""

CELDAS = [
("md", """# 01 · Análisis exploratorio (EDA) — Alerta temprana de atraso en CrediSmart

**Pregunta:** de las cuotas próximas a vencer, ¿cuáles tienen mayor probabilidad de pagarse con **más de 7 días de atraso**?
La predicción se hace **3 días antes del vencimiento**, con la información disponible ese día.

Este cuaderno trabaja sobre el modelo dimensional ya limpio (`dwh`). Para no sesgar el modelo, **las relaciones con la variable
objetivo se exploran solo con el periodo de entrenamiento** (mayo 2025 – abril 2026); el periodo de prueba queda intacto.

> Datos generados con reglas de negocio (ver `config.yaml`). El análisis demuestra el método; no describe clientes reales."""),
("code", """import sys, json
from pathlib import Path
sys.path.insert(0, str(Path.cwd().parent / "src"))
import numpy as np, pandas as pd, matplotlib.pyplot as plt
from scipy import stats
from credismart_datos.config import cargar_config, SALIDAS, DATOS, RAW
from credismart_datos.graficas import *
from credismart_datos import etl
estilo()
pd.set_option("display.width", 160); pd.set_option("display.max_columns", 30)
config = cargar_config()
f = pd.read_csv(SALIDAS / "features_cuota.csv", parse_dates=["fecha_vencimiento", "fecha_corte"])
f["y"] = f["atraso_7d"].map({True: 1, False: 0})
tr = f[f["periodo"] == "ENTRENAMIENTO"].copy()
te = f[f["periodo"] == "PRUEBA"].copy()
print(f"Cuotas con variables: {len(f):,} | entrenamiento: {len(tr):,} | prueba: {len(te):,} | en observación: {(f.periodo=='EN_OBSERVACION').sum()} | por vencer (agenda): {(f.periodo=='POR_VENCER').sum()}")"""),
("md", "## 1. Calidad de los datos: lo sembrado contra lo detectado"),
("code", """resumen = json.loads((SALIDAS / "resumen_etl.json").read_text(encoding="utf-8"))
filas = pd.DataFrame({"origen": resumen["filas_origen"], "tras limpiar": resumen["filas_limpias"]})
filas["descartadas"] = filas["origen"] - filas["tras limpiar"]
display(filas)
sv = pd.read_csv(SALIDAS / "calidad_sembrado_vs_detectado.csv")
sv["diferencia"] = sv["detectado"] - sv["sembrado"]
display(sv)
rech = pd.read_csv(SALIDAS / "dwh" / "rechazos.csv")
display(rech.groupby(["tabla", "motivo"]).size().rename("filas").reset_index())
calidad = pd.read_csv(SALIDAS / "dwh" / "calidad.csv")
display(calidad)"""),
("code", """# ¿Qué pasa con la etiqueta si NO se limpia? Se compara contra la verdad del generador.
raw = {n: pd.read_csv(RAW / f"{n}_raw.csv") for n in ("prestamos", "cuotas", "pagos")}
verdad = pd.read_csv(DATOS / "verdad_liquidacion.csv", parse_dates=["liquidada_real"])
corte = pd.Timestamp(config.corte)
verdad["liq"] = verdad["liquidada_real"].where(verdad["liquidada_real"] <= corte)

def etiquetas(cuotas, pagos):
    cuotas = cuotas.copy(); pagos = pagos.copy()
    cuotas["fecha_vencimiento"] = pd.to_datetime(cuotas["fecha_vencimiento"]).dt.date
    cuotas["monto_cuota"] = (cuotas["capital"] + cuotas["interes"]).round(2)
    cuotas["id_cuota"] = np.arange(1, len(cuotas) + 1)
    pagos["fecha_pago"] = pd.to_datetime(pagos["fecha_pago"]).dt.date
    cuotas, _ = etl.liquidar(cuotas, pagos)
    cuotas = cuotas.drop_duplicates(["id_prestamo", "numero_cuota"])
    venc = pd.to_datetime(cuotas["fecha_vencimiento"]); fpc = pd.to_datetime(cuotas["fecha_pago_completo"])
    cuotas["etiqueta"] = (fpc.isna() | ((fpc - venc).dt.days > 7)).astype(int)
    return cuotas[venc <= corte - pd.Timedelta(days=8)][["id_prestamo", "numero_cuota", "etiqueta"]]

# Sin limpiar: se toman todas las filas tal como llegan (duplicados, pagos dobles, pagos con fecha imposible, reversos sin interpretar)
sucio = etiquetas(raw["cuotas"], raw["pagos"][raw["pagos"]["monto"] > 0].assign(estado_pago="REGISTRADO"))
# Limpio: lo que dejó el ETL
fc = pd.read_csv(SALIDAS / "dwh" / "fact_cuota.csv")
limpio = fc[fc["atraso_7d"].notna()][["id_prestamo", "numero_cuota", "atraso_7d"]].rename(columns={"atraso_7d": "etiqueta"})
limpio["etiqueta"] = limpio["etiqueta"].astype(int)
v = verdad.copy()
venc = raw["cuotas"].drop_duplicates(["id_prestamo", "numero_cuota"]).set_index(["id_prestamo", "numero_cuota"])["fecha_vencimiento"]
v = v.join(venc, on=["id_prestamo", "numero_cuota"])
v["real"] = (v["liq"].isna() | ((v["liq"] - pd.to_datetime(v["fecha_vencimiento"])).dt.days > 7)).astype(int)
comp = limpio.merge(v[["id_prestamo", "numero_cuota", "real"]], on=["id_prestamo", "numero_cuota"]).merge(
    sucio.rename(columns={"etiqueta": "sucia"}), on=["id_prestamo", "numero_cuota"])
errores_limpio = int((comp["etiqueta"] != comp["real"]).sum())
errores_sucio = int((comp["sucia"] != comp["real"]).sum())
atrasos_ocultos = int(((comp["sucia"] == 0) & (comp["real"] == 1)).sum())
print(f"Cuotas comparadas: {len(comp):,}")
print(f"Etiquetas equivocadas SIN limpiar: {errores_sucio} ({100*errores_sucio/len(comp):.2f} %) — de ellas {atrasos_ocultos} atrasos reales que parecían pagados a tiempo")
print(f"Etiquetas equivocadas CON limpieza: {errores_limpio} ({100*errores_limpio/len(comp):.2f} %)")
(SALIDAS / "impacto_limpieza.json").write_text(json.dumps({"comparadas": len(comp), "sucio": f"{errores_sucio} ({100*errores_sucio/len(comp):.1f} %)",
    "limpio": f"{errores_limpio} ({100*errores_limpio/len(comp):.1f} %)", "atrasos_ocultos_sin_limpiar": atrasos_ocultos}, ensure_ascii=False), encoding="utf-8")"""),
("md", "## 2. Forma de los datos (análisis univariado)"),
("code", """p = pd.read_csv(SALIDAS / "dwh" / "dim_prestamo.csv")
c = pd.read_csv(SALIDAS / "dwh" / "dim_cliente.csv")
display(p[["monto_capital", "tasa_mensual_pct", "num_cuotas", "total_a_pagar"]].describe().round(1).T)
fig, ejes = plt.subplots(1, 2, figsize=(11, 3.6))
nombres = {"WEEKLY": "Semanal", "BIWEEKLY": "Quincenal", "MONTHLY": "Mensual"}
for color, (frec, g) in zip([AZUL, NARANJA, AQUA], p.groupby("frecuencia_pago")):
    ejes[0].hist(g["monto_capital"], bins=np.arange(2000, 42000, 2000), alpha=0.55, color=color, label=f"{nombres[frec]} (n={len(g)})")
ejes[0].set_title("Monto prestado por frecuencia de pago"); ejes[0].set_xlabel("Lempiras"); ejes[0].set_ylabel("Préstamos"); ejes[0].legend()
ejes[1].hist(p["num_cuotas"], bins=np.arange(2.5, 25.5, 1), color=AZUL, rwidth=0.85)
ejes[1].set_title("Número de cuotas del plan"); ejes[1].set_xlabel("Cuotas"); ejes[1].set_ylabel("Préstamos")
guardar(fig, "eda_univariado_prestamos")
print("Atípicos marcados (1.5×IQR por frecuencia, se conservan):", int(p["es_atipico"].sum()))"""),
("code", """fig, ejes = plt.subplots(1, 3, figsize=(13, 3.4))
for ax, col, titulo in zip(ejes, ["perfil_laboral", "ciclo_ingreso", "zona"], ["Perfil laboral", "Ciclo de ingreso", "Zona"]):
    conteo = c[col].value_counts()
    ax.barh(conteo.index, conteo.values, color=[GRIS if i == "NO_REPORTADO" else AZUL for i in conteo.index], height=0.6)
    ax.invert_yaxis(); ax.set_title(titulo); ax.grid(axis="y", visible=False); ax.set_xlabel("Clientes")
guardar(fig, "eda_univariado_clientes")"""),
("md", "## 3. La variable objetivo: `atraso_7d`"),
("code", """obs = f[f["periodo"].isin(["ENTRENAMIENTO", "PRUEBA"])]
print(f"Tasa global de atraso > 7 días: {100*obs.y.mean():.1f} % | entrenamiento {100*tr.y.mean():.1f} % | prueba {100*te.y.mean():.1f} %")
mensual = obs.groupby(obs["fecha_vencimiento"].dt.to_period("M")).agg(cuotas=("y", "size"), tasa=("y", "mean"))
fig, ejes = plt.subplots(1, 2, figsize=(12, 3.6), gridspec_kw={"width_ratios": [1.4, 1]})
x = mensual.index.to_timestamp()
ejes[0].plot(x, 100 * mensual["tasa"], color=AZUL, marker="o", markersize=4)
ejes[0].axvline(pd.Timestamp(config.inicio_prueba), color=TINTA_2, linestyle="--", linewidth=1)
ejes[0].text(pd.Timestamp(config.inicio_prueba), ejes[0].get_ylim()[1] * 0.97, " prueba →", color=TINTA_2, fontsize=8, va="top")
ejes[0].set_title("Tasa mensual de atraso > 7 días"); ejes[0].set_ylabel("% de cuotas")
dias = pd.read_csv(SALIDAS / "dwh" / "fact_cuota.csv")["dias_atraso"].dropna().clip(-3, 60)
ejes[1].hist(dias, bins=np.arange(-3.5, 61.5, 1), color=AZUL)
ejes[1].axvline(7.5, color=ROJO, linewidth=1.5); ejes[1].text(8.5, ejes[1].get_ylim()[1] * 0.9, "> 7 días = atraso_7d", color=TINTA, fontsize=8)
ejes[1].set_yscale("log"); ejes[1].set_title("Días de atraso al quedar pagada (cuotas pagadas)"); ejes[1].set_xlabel("Días (recortado a 60)")
guardar(fig, "eda_objetivo")
display(mensual.assign(tasa=lambda d: (100 * d.tasa).round(1)).T)
display(tr.groupby(["quincena", "es_fin_de_mes", "vence_dic_ene"])["y"].agg(["size", "mean"]).round(3))"""),
("md", """## 4. Hipótesis (solo periodo de entrenamiento)

Pruebas: **chi-cuadrado de independencia con V de Cramér** para categóricas y **U de Mann-Whitney** para numéricas (no supone normalidad).
Con miles de cuotas casi todo sale "significativo", así que lo que importa es el **tamaño del efecto**."""),
("code", """def chi2(df, col):
    tabla = pd.crosstab(df[col], df["y"])
    chi, pval, gl, _ = stats.chi2_contingency(tabla)
    v = np.sqrt(chi / (tabla.values.sum() * (min(tabla.shape) - 1)))
    return {"variable": col, "chi2": round(chi, 1), "gl": gl, "p": f"{pval:.2e}", "V_Cramer": round(v, 3)}

base = tr.y.mean()
fig, ax = plt.subplots(figsize=(7, 3.4))
t1 = tr.groupby("perfil_laboral")["y"].mean().sort_values(ascending=False)
barras_tasa(ax, t1.index.str.replace("_", " ").str.title(), t1.values, base=base)
ax.set_title("H1 · Atraso por perfil laboral")
guardar(fig, "h1_perfil")
display(tr.groupby("perfil_laboral")["y"].agg(["size", "mean"]).sort_values("mean").round(3))
display(pd.DataFrame([chi2(tr, "perfil_laboral"), chi2(tr, "ciclo_ingreso")]))"""),
("code", """def posicion(r):
    if r.ciclo_ingreso in ("VARIABLE", "NO_REPORTADO"): return "Ingreso variable o sin dato"
    if r.cuota_en_semana_de_pago: return "Vence 0-3 días DESPUÉS del cobro"
    if r.vence_antes_de_cobro: return "Vence 1-4 días ANTES del cobro"
    return "Otro momento"
tr["posicion_cobro"] = tr.apply(posicion, axis=1)
t2 = tr.groupby("posicion_cobro")["y"].agg(["size", "mean"]).sort_values("mean", ascending=False)
fig, ax = plt.subplots(figsize=(7, 2.8))
barras_tasa(ax, t2.index, t2["mean"].values, base=base)
ax.set_title("H2 · Atraso según cuándo vence frente al día de cobro")
guardar(fig, "h2_dia_de_cobro")
fijo = tr[~tr["posicion_cobro"].eq("Ingreso variable o sin dato")]
display(t2.round(3)); display(pd.DataFrame([chi2(fijo, "posicion_cobro")]))"""),
("code", """tr["historial"] = np.select([tr.sin_historial, tr.atrasos_7d_previos == 0, tr.atrasos_7d_previos == 1, tr.atrasos_7d_previos == 2],
                            ["Sin historial", "0 atrasos previos", "1 atraso previo", "2 atrasos previos"], "3 o más")
orden = ["Sin historial", "0 atrasos previos", "1 atraso previo", "2 atrasos previos", "3 o más"]
t3 = tr.groupby("historial")["y"].agg(["size", "mean"]).reindex(orden)
t3b = tr.groupby("cuota_anterior_pendiente")["y"].agg(["size", "mean"])
fig, ejes = plt.subplots(1, 2, figsize=(12, 3.2), gridspec_kw={"width_ratios": [1.3, 1]})
barras_tasa(ejes[0], t3.index, t3["mean"].values, base=base); ejes[0].set_title("H3 · Atraso según atrasos previos (> 7 días) del cliente")
barras_tasa(ejes[1], ["Cuota anterior pagada", "Cuota anterior SIN pagar"], t3b["mean"].values, color=NARANJA, base=base)
ejes[1].set_title("H3 · ¿La cuota anterior seguía sin pagar al corte?")
guardar(fig, "h3_historial")
display(t3.round(3)); display(t3b.round(3))

# Poder de separación de cada variable por sí sola (AUC univariado; 0.5 = no separa)
from sklearn.metrics import roc_auc_score
numericas = ["dias_atraso_ultima_cuota", "cuota_anterior_pendiente", "atrasos_7d_previos", "dias_atraso_promedio_previo", "prop_cuotas_a_tiempo",
             "carga_relativa", "monto_cuota", "tasa_mensual_pct", "num_cuotas", "proporcion_avance", "antiguedad_cliente_meses", "numero_prestamo_cliente"]
filas = []
for col in numericas:
    x = tr[col].astype(float).fillna(tr[col].astype(float).median())
    u, pval = stats.mannwhitneyu(x[tr.y == 1], x[tr.y == 0])
    auc = roc_auc_score(tr.y, x)
    filas.append({"variable": col, "mediana_atrasadas": round(x[tr.y == 1].median(), 3), "mediana_al_dia": round(x[tr.y == 0].median(), 3),
                  "U_p": f"{pval:.1e}", "AUC_sola": round(max(auc, 1 - auc), 3), "efecto (r biserial)": round(2 * auc - 1, 3)})
mw = pd.DataFrame(filas).sort_values("AUC_sola", ascending=False)
mw"""),
("code", """tr["carga_cuartil"] = pd.qcut(tr["carga_relativa"], 4, labels=["Q1 (baja)", "Q2", "Q3", "Q4 (alta)"])
t4 = tr.pivot_table(index="rango_ingreso", columns="carga_cuartil", values="y", aggfunc="mean", observed=False).reindex(["BAJO", "MEDIO", "ALTO", "NO_REPORTADO"])
fig, ejes = plt.subplots(1, 2, figsize=(12, 3.3))
for color, (rango, fila) in zip([AZUL, NARANJA, AQUA, GRIS], t4.iterrows()):
    ejes[0].plot(range(4), 100 * fila.values, marker="o", color=color, label=rango.title().replace("_", " "))
ejes[0].set_xticks(range(4), t4.columns); ejes[0].set_ylabel("% atraso > 7 días"); ejes[0].legend(title="Rango de ingreso", ncol=2)
ejes[0].set_title("H4 · Atraso según el peso de la cuota, dentro de cada rango")
t4b = tr.groupby("frecuencia_pago")["y"].mean().reindex(["WEEKLY", "BIWEEKLY", "MONTHLY"])
barras_tasa(ejes[1], ["Semanal", "Quincenal", "Mensual"], t4b.values, base=base); ejes[1].set_title("H4 · Atraso por frecuencia de pago")
guardar(fig, "h4_carga_y_frecuencia")
display((100 * t4).round(1)); display(t4b.round(3)); display(pd.DataFrame([chi2(tr, "frecuencia_pago")]))"""),
("code", """import statsmodels.formula.api as smf
t5 = tr.groupby("zona")["y"].agg(["size", "mean"]).sort_values("mean", ascending=False)
fig, ax = plt.subplots(figsize=(7, 3))
barras_tasa(ax, t5.index.str.replace("_", " ").str.title(), t5["mean"].values, base=base); ax.set_title("H5 · Atraso por zona (sin controlar)")
guardar(fig, "h5_zona")
display(t5.round(3)); display(pd.DataFrame([chi2(tr, "zona")]))
# ¿Aporta la zona cuando ya se controla por perfil laboral e historial? Prueba de razón de verosimilitudes entre dos logísticas.
d = tr.assign(log_ultima=np.log1p(tr.dias_atraso_ultima_cuota), pendiente=tr.cuota_anterior_pendiente.astype(int),
              log_atrasos=np.log1p(tr.atrasos_7d_previos), sin_hist=tr.sin_historial.astype(int))
controles = "y ~ C(perfil_laboral) + C(ciclo_ingreso) + C(rango_ingreso) + log_ultima + pendiente + log_atrasos + sin_hist + carga_relativa"
m0 = smf.logit(controles, d).fit(disp=0)
m1 = smf.logit(controles + " + C(zona)", d).fit(disp=0)
lr = 2 * (m1.llf - m0.llf); gl = m1.df_model - m0.df_model
print(f"Razón de verosimilitudes por agregar zona: {lr:.2f} con {gl:.0f} gl → p = {stats.chi2.sf(lr, gl):.3f}")
m2 = smf.logit("y ~ C(ciclo_ingreso) + C(rango_ingreso) + log_ultima + pendiente + log_atrasos + sin_hist + carga_relativa", d).fit(disp=0)
lr2 = 2 * (m0.llf - m2.llf); gl2 = m0.df_model - m2.df_model
print(f"Razón de verosimilitudes por agregar perfil laboral (con historial y ciclo ya en el modelo): {lr2:.2f} con {gl2:.0f} gl → p = {stats.chi2.sf(lr2, gl2):.3f}")
# Las cuotas de un mismo cliente no son independientes: se repite la prueba con errores estándar agrupados por cliente.
m1c = smf.logit(controles + " + C(zona)", d).fit(disp=0, cov_type="cluster", cov_kwds={"groups": d["id_cliente"]})
for grupo in ("C(zona)", "C(perfil_laboral)"):
    terminos = [n for n in m1c.params.index if n.startswith(grupo)]
    w = m1c.wald_test(", ".join(f"{n} = 0" for n in terminos), scalar=True)
    print(f"Wald con errores agrupados por cliente, {grupo}: chi2 = {float(w.statistic):.2f}, p = {float(w.pvalue):.3f}")"""),
("md", "## 5. Correlaciones y multicolinealidad (VIF)"),
("code", """from statsmodels.stats.outliers_influence import variance_inflation_factor
cols = ["dias_atraso_ultima_cuota", "atrasos_7d_previos", "dias_atraso_promedio_previo", "prop_cuotas_a_tiempo", "cuotas_previas_total",
        "carga_relativa", "monto_cuota", "tasa_mensual_pct", "num_cuotas", "proporcion_avance", "antiguedad_cliente_meses", "numero_prestamo_cliente", "prestamos_pagados_previos"]
corr = tr[cols].astype(float).corr(method="spearman")
fig, ax = plt.subplots(figsize=(8.5, 7))
im = ax.imshow(corr, cmap="RdBu_r", vmin=-1, vmax=1)
ax.set_xticks(range(len(cols)), cols, rotation=60, ha="right", fontsize=8); ax.set_yticks(range(len(cols)), cols, fontsize=8); ax.grid(False)
for i in range(len(cols)):
    for j in range(len(cols)):
        ax.text(j, i, f"{corr.iloc[i, j]:.1f}", ha="center", va="center", fontsize=6.5, color="white" if abs(corr.iloc[i, j]) > 0.6 else TINTA)
fig.colorbar(im, shrink=0.7, label="Spearman"); ax.set_title("Correlaciones entre variables numéricas")
guardar(fig, "eda_correlaciones")
def vif_tabla(columnas):
    X = tr[columnas].astype(float).fillna(tr[columnas].astype(float).median())
    X = (X - X.mean()) / X.std(); X.insert(0, "constante", 1.0)
    return pd.Series([variance_inflation_factor(X.values, i + 1) for i in range(len(columnas))], index=columnas).round(2)
# Eliminación iterativa: se quita la variable con mayor VIF mientras alguna supere 10
restantes, quitadas = list(cols), []
while (v := vif_tabla(restantes)).max() >= 10:
    quitadas.append((v.idxmax(), v.max())); restantes.remove(v.idxmax())
print("Quitadas por multicolinealidad (VIF ≥ 10):", quitadas)
pd.DataFrame({"VIF inicial": vif_tabla(cols), "VIF final": v}).sort_values("VIF inicial", ascending=False)"""),
]
