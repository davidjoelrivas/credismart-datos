"""Crea data/credismart_demo.json: la cartera de ejemplo de CrediSmart (escenario de db:reiniciar, corte 1 de diciembre de 2026)
con la misma forma que devuelve la API de integración (/api/v1/integration/loans/:id y /borrowers).

Sirve para probar el adaptador y para la demo sin internet. Con conexión, el adaptador lee la cartera real.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

SALIDA = Path(__file__).resolve().parents[1] / "data" / "credismart_demo.json"


def plan_fijo(capital: float, tasa_mensual: float, n: int, periodos_mes: int, inicio: date, paso, frecuencia: str):
    interes = round(capital * tasa_mensual / periodos_mes, 2)
    cap = round(capital / n, 2)
    return [(i, paso(inicio, i), cap, interes) for i in range(1, n + 1)], frecuencia


def semanal(inicio: date, i: int) -> date:
    return inicio + timedelta(days=7 * i)


def quincenal(inicio: date, i: int) -> date:
    return inicio + timedelta(days=15 * i)


def mensual(inicio: date, i: int) -> date:
    mes = inicio.month - 1 + i
    return date(inicio.year + mes // 12, mes % 12 + 1, inicio.day)


def sobre_saldo(capital: float, tasa: float, n: int, inicio: date, paso):
    cuota = round(capital * tasa / (1 - (1 + tasa) ** -n), 2)
    saldo, filas = capital, []
    for i in range(1, n + 1):
        interes = round(saldo * tasa, 2)
        cap = round(cuota - interes, 2) if i < n else round(saldo, 2)
        saldo = round(saldo - cap, 2)
        filas.append((i, paso(inicio, i), cap, interes))
    return filas


def prestamo(pid, codigo, deudor, nombre, capital, tasa_bp, frecuencia, metodo, inicio, plan, pagos, estado="ACTIVE"):
    return {
        "id": pid, "code": codigo, "borrowerId": deudor, "borrowerName": nombre, "status": estado, "principalCents": int(capital * 100),
        "installments": len(plan), "disbursedOn": inicio.isoformat(), "approvedOn": inicio.isoformat(),
        "terms": {"rateBp": tasa_bp, "ratePeriod": "MONTHLY", "paymentFrequency": frecuencia, "interestMethod": metodo, "startDate": inicio.isoformat()},
        "installmentsDetail": [{"number": n, "dueDate": d.isoformat(), "principalDueCents": round(c * 100), "interestDueCents": round(i * 100)} for n, d, c, i in plan],
        "payments": [{"id": f"{pid}-p{k}", "amountCents": round(m * 100), "method": metodo_pago, "receivedOn": f.isoformat(), "isReversal": False, "reversesPaymentId": None}
                     for k, (f, m, metodo_pago) in enumerate(pagos, start=1)],
    }


def main() -> None:
    nombres = ["Luis Enrique Ordóñez", "Pedro Antonio Zelaya", "Gloria Isabel Sandoval", "Carlos Alberto Reyes", "Ana Patricia Mejía",
               "José Ramón Aguilar", "Marvin Josué Villalta", "Rosa Elena Castellanos", "Daniela Suyapa Cruz", "Wilmer Antonio Ponce"]
    deudores = [{"id": f"b{i}", "fullName": n, "nationalIdMasked": "****-****-*****", "status": "ACTIVE", "createdOn": f"2026-10-{1 + i:02d}T12:00:00Z"} for i, n in enumerate(nombres, start=1)]

    luis, _ = plan_fijo(2500, 0.05, 4, 4, date(2026, 10, 12), semanal, "WEEKLY")
    pedro, _ = plan_fijo(6000, 0.05, 6, 4, date(2026, 10, 28), semanal, "WEEKLY")
    gloria = sobre_saldo(12000, 0.04, 4, date(2026, 10, 20), mensual)
    carlos = sobre_saldo(5000, 0.01, 8, date(2026, 11, 4), semanal)
    ana = [(i, mensual(date(2026, 11, 2), i), 0.0 if i < 6 else 20000.0, 600.0) for i in range(1, 7)]
    jose, _ = plan_fijo(10000, 0.05, 4, 2, date(2026, 11, 7), quincenal, "BIWEEKLY")
    jose = [(n, d if n == 1 else d + timedelta(days=7), c, i) for n, d, c, i in jose]  # prórroga de 7 días desde la cuota 2
    marvin, _ = plan_fijo(4000, 0.05, 4, 4, date(2026, 11, 10), semanal, "WEEKLY")

    def pago(plan, numero, dias=0, metodo="CASH"):
        n, d, c, i = plan[numero - 1]
        return (d + timedelta(days=dias), c + i, metodo)

    loans = [
        prestamo("l1", "PR-0001", "b1", nombres[0], 2500, 500, "WEEKLY", "FLAT", date(2026, 10, 12), luis, [pago(luis, k) for k in range(1, 5)], "PAID_OFF"),
        prestamo("l2", "PR-0002", "b2", nombres[1], 6000, 500, "WEEKLY", "FLAT", date(2026, 10, 28), pedro, [pago(pedro, 1), pago(pedro, 2)]),
        prestamo("l3", "PR-0003", "b3", nombres[2], 12000, 400, "MONTHLY", "DECLINING", date(2026, 10, 20), gloria, []),
        prestamo("l4", "PR-0004", "b4", nombres[3], 5000, 400, "WEEKLY", "DECLINING", date(2026, 11, 4), carlos, [pago(carlos, k, metodo="TRANSFER") for k in range(1, 4)]),
        prestamo("l5", "PR-0005", "b5", nombres[4], 20000, 300, "MONTHLY", "INTEREST_ONLY", date(2026, 11, 2), ana, []),
        prestamo("l6", "PR-0006", "b6", nombres[5], 10000, 500, "BIWEEKLY", "FLAT", date(2026, 11, 7), jose, [pago(jose, 1)]),
        prestamo("l7", "PR-0007", "b7", nombres[6], 4000, 500, "WEEKLY", "FLAT", date(2026, 11, 10), marvin, [pago(marvin, 1), pago(marvin, 2, 2), pago(marvin, 3)]),
    ]
    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    SALIDA.write_text(json.dumps({"loans": loans, "borrowers": deudores, "nota": "Réplica de la cartera de ejemplo de CrediSmart (db:reiniciar, corte 1 dic 2026)."},
                                 ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Escrito {SALIDA}")


if __name__ == "__main__":
    main()
