# CrediSmart · Alerta temprana de atraso (Ciencia de Datos II)

Componente de ciencia de datos para **[CrediSmart](https://github.com/davidjoelrivas/CrediSmart)**, el sistema de gestión de préstamos
para prestamistas de Honduras. Estima, **3 días antes de que venza una cuota**, la probabilidad de que se pague con **más de 7 días de
atraso**, y ordena la cobranza del día con las razones de cada puntaje. El puntaje **prioriza la cobranza; no aprueba ni niega préstamos**.

- **Curso:** Ciencia de Datos II · CEUTEC · Ing. Naomy Ríos
- **Autor:** David Joel Rivas Ortega (62311022)
- **Técnicas:** ETL automatizado + clasificación (regresión logística; comparación con bosque aleatorio y tres líneas base)

## Resultados (periodo de prueba: mayo – octubre 2026, 2,338 cuotas que el modelo nunca vio)

| Método | AUC-ROC | Atrasos capturados contactando al 30 % |
|---|---|---|
| **Regresión logística (modelo final)** | **0.847** (IC95 0.814–0.874) | **77.2 %** |
| Bosque aleatorio | 0.850 (diferencia no significativa) | 77.2 % |
| Intuición: "se atrasó en la cuota anterior" | 0.808 | 78.6 % |
| Guía de riesgo que CrediSmart muestra hoy | 0.748 | 63.7 % |
| Tasa por perfil laboral | 0.593 | 40.0 % |

- Metas del avance cumplidas: AUC ≥ 0.70 (0.847) y ≥ 60 % de los atrasos en el 30 % de mayor puntaje (77.2 %).
- Para llegar al 60 % de los atrasos, el modelo necesita contactar al **15 %** de las cuotas; la Guía actual, al 27 %; al azar, al 58 %.
- Probabilidades calibradas (Brier 0.084). Con pesos de clase se descalibran (Brier 0.122); por eso no se usan.
- Zona y perfil laboral **no** aportan una vez que se mira el historial: quedan fuera del modelo final (revisión de equidad).

Detalle, gráficas e interpretación: `notebooks/01_eda.ipynb` y `notebooks/02_modelo.ipynb`.

## Cómo correrlo (Windows, PowerShell)

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:PYTHONPATH = "src"
python -m credismart_datos.pipeline          # genera datos → ETL → variables → modelo → valor → agenda (≈1 min)
```

En macOS/Linux es igual con `python3 -m venv .venv`, `source .venv/bin/activate` y `export PYTHONPATH=src`.

**PostgreSQL (opcional pero recomendado).** El ETL carga el modelo dimensional en PostgreSQL si encuentra la base:

```powershell
$env:DATABASE_URL = "postgresql://postgres:TU_CLAVE@localhost:5432/credismart_analitica"
```

Sin base, todo el proceso corre igual y deja las tablas del modelo dimensional como CSV en `salidas/dwh/`.
La base analítica es **independiente** de la operativa de CrediSmart (nunca se escribe en las tablas de negocio del sistema).

**Pruebas:** `python -m pytest -q` (con `PYTHONPATH=src`). Comprueban que el generador es reproducible, que los pagos se aplican a la cuota
más vieja como en CrediSmart, que las variables no usan información posterior al corte, que la réplica de la Guía de riesgo coincide con
las reglas del sistema y que la limpieza encuentra cada error sembrado.

**Cuadernos:** `pip install jupyter` y abrir `notebooks/`. Para regenerarlos ejecutados: `python scripts/construir_notebooks.py`.

## Conexión con CrediSmart (cartera real, solo lectura)

1. En CrediSmart, como dueño: **Configuración → Claves de API → Crear** (clave `cs_live_…` de solo lectura; se muestra una vez).
2. Correr:

```powershell
$env:CREDISMART_API_KEY = "cs_live_..."
python -m credismart_datos.credismart --url https://credismart-98y5.onrender.com
```

El adaptador lee `/api/v1/integration/loans` y `/borrowers`, convierte la respuesta a los mismos cuatro CSV de origen y aplica la misma
limpieza, las mismas variables y el modelo. Deja `salidas/agenda_credismart.csv`. Sin internet: `--fixture data/credismart_demo.json --hoy 2026-12-08`
(réplica de la cartera de ejemplo de CrediSmart). Como CrediSmart todavía no guarda perfil laboral, ciclo de ingreso ni zona, se usa la
variante **solo historial** del modelo (AUC 0.840). El modelo también se exporta como JSON (`salidas/riesgo-cuota-v1-historial.json`:
coeficientes, escalas y cortes) para aplicarlo dentro de CrediSmart con una función pura en TypeScript.

## Estructura

```
config.yaml                     parámetros (semilla, ventana, supuestos del generador, suciedad, metas, supuestos de valor)
src/credismart_datos/
  generador.py                  cartera de ejemplo + errores sembrados (data/raw/*.csv, data/sembrado.json)
  etl.py                        extracción → staging → limpieza con rechazos → modelo dimensional (PostgreSQL) + reporte de calidad
  sql/ddl.sql                   esquemas staging y dwh (constelación: fact_cuota y fact_pago con dim_cliente, dim_prestamo, dim_fecha)
  features.py                   variables por cuota calculadas AL CORTE (sin fuga) + réplica de la Guía de riesgo de CrediSmart
  modelo.py                     entrenamiento, validación temporal, métricas, bootstrap por cliente, equidad, exportación JSON
  valor.py                      traducción a atrasos anticipados, lempiras y horas (con supuestos explícitos)
  puntuar.py                    agenda de cobranza priorizada → dwh.risk_scores y salidas/agenda_cobranza.csv
  credismart.py                 adaptador de la API de CrediSmart (solo lectura)
  pipeline.py                   orquestador: registra cada paso, reintenta y es idempotente
notebooks/                      01_eda.ipynb, 02_modelo.ipynb (ejecutados, con gráficas)
salidas/                        métricas, predicciones, coeficientes, figuras, modelo, agenda, tablas dwh en CSV
tablero/                        tablero web (index.html) con los resultados y la agenda por cuota
tests/                          pruebas automáticas del componente (pytest)
docs/                           documento final en PDF
```

## Decisiones clave

- **Datos generados** (lo permite el enunciado): el historial digital real es todavía pequeño y contiene datos personales. El generador sigue
  las reglas del motor de CrediSmart (interés plano; semanal = tasa mensual ÷ 4; quincenal ÷ 2; el pago se aplica a la cuota más vieja).
  Los patrones los sembramos nosotros: el modelo **recupera** esas relaciones; es una demostración del método, no evidencia sobre clientes reales.
- **Sin fuga de información:** el historial de cada cliente se mira como estaba el día del corte. Una cuota anterior que venció hace 4 días
  y sigue sin pagar todavía no cuenta como "atrasada más de 7 días".
- **Etiqueta observable:** solo se entrena con cuotas que vencieron al menos 8 días antes del corte de datos (31 oct 2026).
- **Niveles con cortes fijos de probabilidad** (ALTO ≥ 0.151, MEDIO ≥ 0.059), sacados del periodo de prueba, porque a la cartera de un
  prestamista le vencen pocas cuotas por día y un percentil diario no tendría sentido.
- **Supuesto de valor:** la efectividad del contacto preventivo no está medida (10 %, 25 % y 40 % como escenarios). Medirla con un piloto
  con grupo de control es la primera recomendación.

## Diccionario de convenciones

- `atraso_7d` = 1 si la cuota quedó saldada más de 7 días después del vencimiento, o sigue sin pagar pasados 7 días. Nulo si aún no se puede observar.
- Día de cobro típico según el ciclo de ingreso: quincenal = días 15 y último del mes; mensual = último día del mes; semanal = sábado; variable = sin día fijo.
- `cuota_en_semana_de_pago` = vence 0–3 días después del día de cobro; `vence_antes_de_cobro` = vence 1–4 días antes.
- `carga_relativa` = cuota mensualizada ÷ ingreso medio del rango (bajo L 8,000; medio L 15,000; alto L 30,000).
