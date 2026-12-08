"""Celdas del cuaderno 02_modelo.ipynb (modelo, resultados, valor y conexión con CrediSmart)."""

CELDAS = [
("md", """# 02 · Modelo, resultados y valor — Alerta temprana de atraso en CrediSmart

- **Modelo principal:** regresión logística con regularización L2 (explicable: cada coeficiente es un cociente de probabilidades).
- **Comparación:** bosque aleatorio (no lineal) y tres líneas base: la **Guía de riesgo que CrediSmart ya muestra hoy**, la
  **intuición del prestamista** ("si se atrasó en la cuota anterior, se va a atrasar") y la **tasa por perfil laboral** (regla base del avance).
- **Validación temporal:** entrenamiento mayo 2025 – abril 2026; prueba mayo – octubre 2026. El hiperparámetro C se eligió con
  validación cruzada por bloques de tiempo dentro del entrenamiento. Las métricas de abajo son del periodo de **prueba**, que el modelo nunca vio.

El proceso completo se corre con `python -m credismart_datos.pipeline` (ver README)."""),
("code", """import sys, json
from pathlib import Path
sys.path.insert(0, str(Path.cwd().parent / "src"))
import numpy as np, pandas as pd, matplotlib.pyplot as plt
from sklearn.metrics import roc_curve, precision_recall_curve
from credismart_datos.config import SALIDAS, DATOS
from credismart_datos.graficas import *
estilo(); pd.set_option("display.width", 170); pd.set_option("display.max_colwidth", 120)
r = json.loads((SALIDAS / "metricas.json").read_text(encoding="utf-8"))
valor = json.loads((SALIDAS / "valor.json").read_text(encoding="utf-8"))
pred = pd.read_csv(SALIDAS / "predicciones_prueba.csv")
print(json.dumps(r["datos"], ensure_ascii=False, indent=1))
print("C elegido por validación cruzada temporal:", r["c_elegido"], "| AUC por C:", r["cv"])"""),
("md", "## 1. Desempeño frente a las líneas base (periodo de prueba)"),
("code", """orden = ["Modelo final", "Bosque aleatorio", "Intuición: atraso de la cuota anterior", "Guía de riesgo actual (CrediSmart)", "Tasa por perfil laboral", "Regresión logística con pesos de clase"]
tabla = pd.DataFrame(r["metricas_prueba"]).T.loc[orden, ["auc_roc", "auc_pr", "ganancia_10", "ganancia_20", "ganancia_30", "brier"]]
tabla.columns = ["AUC-ROC", "AUC-PR", "Captura 10 %", "Captura 20 %", "Captura 30 %", "Brier"]
display(tabla)
ic = pd.DataFrame({k: {"IC95 AUC": v["auc_roc"], "IC95 captura 30 %": v["ganancia_30"]} for k, v in r["bootstrap"]["ic95"].items()}).T
display(ic)
display(pd.DataFrame(r["bootstrap"]["logistica_vs"]).T.rename(columns={"diferencia_auc": "AUC logística − otro", "ic95": "IC95 (bootstrap por cliente)", "prob_logistica_mejor": "P(logística mejor)"}))
print("Metas fijadas en el avance:", r["metas"])"""),
("code", """series = [("Regresión logística", "p_logistica", AZUL), ("Bosque aleatorio", "p_bosque", VIOLETA), ("Intuición: cuota anterior", "intuicion", AQUA),
          ("Guía de riesgo actual", "guia_puntaje", NARANJA), ("Tasa por perfil laboral", "p_perfil", AMARILLO)]
fig, ejes = plt.subplots(1, 2, figsize=(12, 4.6))
for nombre, col, color in series:
    fpr, tpr, _ = roc_curve(pred["y"], pred[col]); ejes[0].plot(fpr, tpr, color=color, label=f"{nombre} ({r['metricas_prueba'][{'p_logistica':'Modelo final','p_bosque':'Bosque aleatorio','intuicion':'Intuición: atraso de la cuota anterior','guia_puntaje':'Guía de riesgo actual (CrediSmart)','p_perfil':'Tasa por perfil laboral'}[col]]['auc_roc']:.3f})")
    pr, rc, _ = precision_recall_curve(pred["y"], pred[col]); ejes[1].plot(rc, pr, color=color, label=nombre)
ejes[0].plot([0, 1], [0, 1], color=GRIS, linestyle="--", linewidth=1); ejes[0].set_title("Curva ROC (AUC en la leyenda)")
ejes[0].set_xlabel("Falsos positivos (cuotas al día marcadas)"); ejes[0].set_ylabel("Atrasos detectados"); ejes[0].legend(loc="lower right", fontsize=8)
ejes[1].axhline(pred["y"].mean(), color=GRIS, linestyle="--", linewidth=1); ejes[1].text(0.62, pred["y"].mean() + 0.02, f"tasa base {100*pred['y'].mean():.1f} %", color=TINTA_2, fontsize=8)
ejes[1].set_title("Curva precisión–recuperación"); ejes[1].set_xlabel("Recuperación (atrasos detectados)"); ejes[1].set_ylabel("Precisión")
guardar(fig, "modelo_roc_pr")"""),
("code", """fig, ax = plt.subplots(figsize=(8.5, 4.6))
curvas = r["curvas_ganancia"]
for nombre, color, estilo_linea in [("Regresión logística", AZUL, "-"), ("Intuición: atraso de la cuota anterior", AQUA, "-"),
                                    ("Guía de riesgo actual (CrediSmart)", NARANJA, "-"), ("Al azar", GRIS, "--")]:
    d = pd.DataFrame(curvas[nombre]); ax.plot(100 * d["contactado"], 100 * d["capturado"], color=color, linestyle=estilo_linea, label=nombre.replace(" (CrediSmart)", ""))
ax.axvline(30, color=TINTA_2, linewidth=1, linestyle=":"); ax.axhline(60, color=TINTA_2, linewidth=1, linestyle=":")
ax.annotate(f"Modelo: {100*r['metricas_prueba']['Modelo final']['ganancia_30']:.0f} % de los atrasos\\ncontactando al 30 %", xy=(30, 100*r['metricas_prueba']['Modelo final']['ganancia_30']), xytext=(42, 58), fontsize=9, arrowprops=dict(arrowstyle="->", color=TINTA_2))
ax.text(1, 61.5, "meta: 60 %", fontsize=8, color=TINTA_2)
ax.set_xlabel("% de cuotas contactadas (de mayor a menor riesgo)"); ax.set_ylabel("% de los atrasos capturados"); ax.set_title("Ganancia acumulada: a cuántos atrasos llega el prestamista")
ax.legend(loc="lower right"); ax.set_xlim(0, 100); ax.set_ylim(0, 102)
guardar(fig, "modelo_ganancia")"""),
("code", """fig, ax = plt.subplots(figsize=(6, 5))
for nombre, color in [("Regresión logística", AZUL), ("Con pesos de clase", NARANJA), ("Bosque aleatorio", VIOLETA)]:
    d = pd.DataFrame(r["calibracion"][nombre]); ax.plot(d["predicho"], d["observado"], marker="o", markersize=5, color=color, label=nombre)
ax.plot([0, 1], [0, 1], color=GRIS, linestyle="--", linewidth=1); ax.set_xlim(0, 1); ax.set_ylim(0, 1)
ax.set_xlabel("Probabilidad predicha (promedio por decil)"); ax.set_ylabel("Atraso observado"); ax.set_title("Calibración: ¿un 30 % predicho es 30 % real?"); ax.legend()
guardar(fig, "modelo_calibracion")
display(pd.DataFrame(r["calibracion"]["Regresión logística"]))"""),
("md", "## 2. Qué aprendió el modelo (explicabilidad)"),
("code", """coef = pd.read_csv(SALIDAS / "coeficientes_logistica.csv").head(14).iloc[::-1]
fig, ejes = plt.subplots(1, 2, figsize=(13, 4.8))
ejes[0].barh(coef["variable"], coef["odds_ratio"] - 1, left=1, color=[ROJO if v > 1 else AQUA for v in coef["odds_ratio"]], height=0.6)
ejes[0].axvline(1, color=TINTA_2, linewidth=1); ejes[0].set_title("Regresión logística: cociente de probabilidades\\n(por desviación estándar; >1 sube el riesgo)")
ejes[0].grid(axis="y", visible=False)
imp = pd.read_csv(SALIDAS / "importancia_bosque.csv", index_col=0).head(10).iloc[::-1]
ejes[1].barh(imp.index, imp["importancia"], color=VIOLETA, height=0.6); ejes[1].set_title("Bosque aleatorio: importancia de variables"); ejes[1].grid(axis="y", visible=False)
guardar(fig, "modelo_explicabilidad")
display(pd.read_csv(SALIDAS / "coeficientes_logistica.csv").head(12))"""),
("md", "## 3. Equidad: ¿qué pasa con y sin zona y perfil laboral?"),
("code", """eq = pd.DataFrame(r["equidad"]).T[["auc_roc", "auc_pr", "ganancia_30", "brier"]]
display(eq)
print("Coeficientes de zona en el modelo completo:", r["coef_zona"])
print("Variables excluidas del modelo final por la regla del avance (Δ AUC < 0.005):", r["variables_excluidas"])
for grupo, filas in r["seleccion_por_grupo"].items():
    print(f"\\nCuotas marcadas como ALTO riesgo por {grupo} (el modelo final NO usa esta variable):")
    display(pd.DataFrame(filas))"""),
("md", "## 4. Punto de operación: niveles ALTO / MEDIO / BAJO"),
("code", """op = r["operacion"]
print(f"Cortes de probabilidad (fijos, sacados del periodo de prueba): ALTO ≥ {op['corte_alto']:.3f} · MEDIO ≥ {op['corte_medio']:.3f}")
print(f"En ALTO (20 % superior): precisión {100*op['precision_alto']:.1f} % (vs {100*pred['y'].mean():.1f} % al azar) y sensibilidad {100*op['sensibilidad_alto']:.1f} %")
m = op["matriz_alto"]
display(pd.DataFrame([[m["vp"], m["fn"]], [m["fp"], m["vn"]]], index=["Se atrasó (> 7 días)", "Pagó a tiempo o < 7 días"], columns=["Marcada ALTO", "No marcada"]))
fig, ax = plt.subplots(figsize=(6, 2.6))
niveles = ["ALTO", "MEDIO", "BAJO"]
barras_tasa(ax, niveles, [op["tasa_por_nivel"][n] for n in niveles], color=AZUL, base=pred["y"].mean())
for barra, n in zip(ax.patches, niveles): barra.set_color(NIVEL[n])
ax.set_title("Atraso real por nivel asignado (prueba)")
guardar(fig, "modelo_niveles")"""),
("md", "## 5. Valor para el negocio"),
("code", """comp = pd.DataFrame(valor["comparacion"]).set_index("metodo")
display(comp)
display(pd.DataFrame(valor["escenarios"]))
print(f"Por mes: {valor['cuotas_por_mes']:.0f} cuotas, {valor['atrasos_por_mes']:.0f} terminan con más de 7 días de atraso (L {valor['lempiras_en_cuotas_atrasadas_mes']:,.0f} en esas cuotas).")
print(f"Horas al mes que se ahorran frente a contactar al azar para llegar al 60 % de los atrasos: {valor['horas_ahorradas_mes_vs_azar_para_capturar_60']}")
fig, ax = plt.subplots(figsize=(8, 2.8))
etiquetas = ["Modelo", "Intuición", "Guía actual", "Al azar"]
vals = comp["atrasos_capturados_mes"].reindex(["Modelo (regresión logística)", "Intuición: cuota anterior", "Guía de riesgo actual (CrediSmart)", "Al azar"]).values
ax.barh(etiquetas, vals, color=[AZUL, AQUA, NARANJA, GRIS], height=0.6); ax.invert_yaxis(); ax.grid(axis="y", visible=False)
for y, v in enumerate(vals): ax.text(v + 0.6, y, f"{v:.0f} de {valor['atrasos_por_mes']:.0f}", va="center", fontsize=9)
ax.set_xlabel("Atrasos anticipados por mes contactando al 30 % de las cuotas"); ax.set_title("Con la misma capacidad de contacto, ¿a cuántos atrasos se llega antes?")
guardar(fig, "valor_capturas")"""),
("md", "## 6. La agenda de cobranza priorizada (lo que ve el prestamista)"),
("code", """agenda = pd.read_csv(SALIDAS / "agenda_cobranza.csv")
print(agenda["nivel"].value_counts().to_dict(), "| cuotas que vencen del", agenda.fecha_vencimiento.min(), "al", agenda.fecha_vencimiento.max())
agenda[["id_cuota", "fecha_vencimiento", "monto_cuota", "probabilidad", "nivel", "guia_riesgo", "razones", "accion_recomendada"]].head(12)"""),
("md", """## 7. Conexión con CrediSmart (cartera real, API de solo lectura)

El adaptador `credismart.py` lee la cartera con una clave `cs_live_…` de solo lectura, la convierte a los mismos cuatro CSV de origen
y aplica la misma limpieza, las mismas variables y el modelo. Como CrediSmart todavía no guarda perfil laboral, ciclo de ingreso ni zona,
se usa la variante **solo historial** (AUC 0.840 en prueba, casi igual al modelo completo). Abajo, la cartera de ejemplo de CrediSmart
(escenario de `db:reiniciar`) calificada con fecha 8 de diciembre de 2026."""),
("code", """from credismart_datos.credismart import calificar_cartera
from datetime import date
demo = json.loads((DATOS / "credismart_demo.json").read_text(encoding="utf-8"))
agenda_cs = calificar_cartera(demo, date(2026, 12, 8), dias=7)
agenda_cs[["cliente", "prestamo", "numero_cuota", "fecha_vencimiento", "monto_cuota", "probabilidad", "nivel", "guia_riesgo", "razones"]]"""),
]
