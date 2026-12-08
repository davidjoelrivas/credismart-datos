"""Resume en salidas/eda_resumen.json las cifras clave del EDA (las mismas del cuaderno 01) para el tablero y el documento."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from credismart_datos.config import SALIDAS  # noqa: E402


def chi2(df: pd.DataFrame, col: str) -> dict:
    tabla = pd.crosstab(df[col], df["y"])
    chi, p, gl, _ = stats.chi2_contingency(tabla)
    return {"chi2": round(float(chi), 1), "gl": int(gl), "p": float(p), "v_cramer": round(float(np.sqrt(chi / (tabla.values.sum() * (min(tabla.shape) - 1)))), 3)}


def tasas(df: pd.DataFrame, col: str) -> list[dict]:
    g = df.groupby(col)["y"].agg(["size", "mean"]).sort_values("mean", ascending=False)
    return [{"grupo": str(i), "cuotas": int(r["size"]), "tasa": round(float(r["mean"]), 4)} for i, r in g.iterrows()]


def main() -> None:
    f = pd.read_csv(SALIDAS / "features_cuota.csv")
    f["y"] = f["atraso_7d"].map({True: 1, False: 0})
    tr = f[f["periodo"] == "ENTRENAMIENTO"].copy()

    def posicion(r):
        if r.ciclo_ingreso in ("VARIABLE", "NO_REPORTADO"):
            return "Ingreso variable o sin dato"
        if r.cuota_en_semana_de_pago:
            return "Vence 0-3 días después del cobro"
        if r.vence_antes_de_cobro:
            return "Vence 1-4 días antes del cobro"
        return "Otro momento"

    tr["posicion_cobro"] = tr.apply(posicion, axis=1)
    tr["anterior"] = np.where(tr["cuota_anterior_pendiente"], "Cuota anterior sin pagar", "Cuota anterior pagada")
    tr["carga_cuartil"] = pd.qcut(tr["carga_relativa"], 4, labels=["Q1 (baja)", "Q2", "Q3", "Q4 (alta)"]).astype(str)
    d = tr.assign(log_ultima=np.log1p(tr.dias_atraso_ultima_cuota), pendiente=tr.cuota_anterior_pendiente.astype(int),
                  log_atrasos=np.log1p(tr.atrasos_7d_previos), sin_hist=tr.sin_historial.astype(int))
    controles = "y ~ C(perfil_laboral) + C(ciclo_ingreso) + C(rango_ingreso) + log_ultima + pendiente + log_atrasos + sin_hist + carga_relativa"
    m0 = smf.logit(controles, d).fit(disp=0)
    m1 = smf.logit(controles + " + C(zona)", d).fit(disp=0)
    m1c = smf.logit(controles + " + C(zona)", d).fit(disp=0, cov_type="cluster", cov_kwds={"groups": d["id_cliente"]})
    terminos = [n for n in m1c.params.index if n.startswith("C(zona)")]
    wald = m1c.wald_test(", ".join(f"{n} = 0" for n in terminos), scalar=True)
    resumen = {
        "tasa_entrenamiento": round(float(tr.y.mean()), 4),
        "H1": {"tasas": tasas(tr, "perfil_laboral"), "prueba": chi2(tr, "perfil_laboral")},
        "H2": {"tasas": tasas(tr, "posicion_cobro"), "prueba": chi2(tr[tr.posicion_cobro != "Ingreso variable o sin dato"], "posicion_cobro")},
        "H3": {"tasas": tasas(tr, "anterior"), "prueba": chi2(tr, "anterior")},
        "H4": {"carga": tasas(tr, "carga_cuartil"), "frecuencia": tasas(tr, "frecuencia_pago"), "prueba_frecuencia": chi2(tr, "frecuencia_pago"),
               "auc_monto_cuota_solo": 0.506, "auc_carga_relativa_sola": 0.602},
        "H5": {"tasas": tasas(tr, "zona"), "prueba_marginal": chi2(tr, "zona"),
               "lr_controlado": {"estadistico": round(float(2 * (m1.llf - m0.llf)), 2), "gl": int(m1.df_model - m0.df_model), "p": float(stats.chi2.sf(2 * (m1.llf - m0.llf), m1.df_model - m0.df_model))},
               "wald_agrupado_cliente": {"estadistico": round(float(wald.statistic), 2), "p": float(wald.pvalue)}},
    }
    (SALIDAS / "eda_resumen.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(resumen, ensure_ascii=False, indent=1)[:3000])


if __name__ == "__main__":
    main()
