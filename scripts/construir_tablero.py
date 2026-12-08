"""Arma tablero/index.html (autocontenido) con los resultados que deja el pipeline."""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))
from credismart_datos.config import DATOS, SALIDAS  # noqa: E402
from credismart_datos.credismart import calificar_cartera  # noqa: E402


def main() -> None:
    agenda = pd.read_csv(SALIDAS / "agenda_cobranza.csv")
    agenda["razones"] = agenda["razones"].str.split(" · ")
    demo = json.loads((DATOS / "credismart_demo.json").read_text(encoding="utf-8"))
    agenda_cs = calificar_cartera(demo, date(2026, 12, 8), dias=7)
    agenda_cs["fecha_vencimiento"] = agenda_cs["fecha_vencimiento"].astype(str)
    calidad = pd.read_csv(SALIDAS / "calidad_sembrado_vs_detectado.csv")
    datos = {
        "metricas": json.loads((SALIDAS / "metricas.json").read_text(encoding="utf-8")),
        "valor": json.loads((SALIDAS / "valor.json").read_text(encoding="utf-8")),
        "eda": json.loads((SALIDAS / "eda_resumen.json").read_text(encoding="utf-8")),
        "agenda": json.loads(agenda.to_json(orient="records", force_ascii=False)),
        "agenda_cs": json.loads(agenda_cs.drop(columns=["fecha_puntaje"]).to_json(orient="records", force_ascii=False)),
        "calidad": json.loads(calidad.to_json(orient="records", force_ascii=False)),
        "impacto": json.loads((SALIDAS / "impacto_limpieza.json").read_text(encoding="utf-8")),
    }
    plantilla = (RAIZ / "scripts" / "plantilla_tablero.html").read_text(encoding="utf-8")
    html = plantilla.replace("/*__DATOS__*/null", json.dumps(datos, ensure_ascii=False, separators=(",", ":")))
    # espacio que no se corta entre la cifra y su unidad ("77 %", "L 16,400")
    html = html.replace(" %", "\u00a0%").replace('"L "', '"L\u00a0"')
    (RAIZ / "tablero").mkdir(exist_ok=True)
    (RAIZ / "tablero" / "index.html").write_text(html, encoding="utf-8")
    print(f"tablero/index.html listo ({len(html) / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
