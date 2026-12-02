"""Årsrapport per leverantör (förslag 66, beskod 52) — Qt-fri modul.

Tabellen i Historik: antal fakturor + totalbelopp per leverantör och
år. Byggs helt lokalt ur arkivposterna (data/betalda/). Året =
betalningsdatumets år, fallback fakturadatumets år. Krediter räknas
negativt (samma konvention som paid_total). Ingen grafik-motor —
bara summering; dialogen i history_view ritar tabellen och en rad
som klickas filtrerar Historik på leverantör + år.
"""

from __future__ import annotations


def record_year(rec: dict) -> str:
    """År (YYYY) för en post: betalningsdatum först, sedan
    fakturadatum. Ogiltigt/utom intervall → "". Qt-fri ren funktion."""
    for key in ("payment_date", "date"):
        raw = str((rec or {}).get(key, "") or "").strip()
        if len(raw) >= 4 and raw[:4].isdigit():
            year = int(raw[:4])
            if 1900 <= year <= 9999:
                return raw[:4]
    return ""


def build_yearly_report(records: list) -> dict:
    """{leverantör, år} → {antal, belopp} + totalsumma.

    Returnerar {"rows": [{supplier, year, count, amount}…],
    "grand": {count, amount}} — rader sorterade på leverantör
    (skiftlägesokänsligt) och därefter år. Saknad leverantör
    rapporteras som "—"; post utan year hamnar under "—".
    """
    groups: dict[tuple[str, str], dict] = {}
    for rec in records or []:
        if not isinstance(rec, dict):
            continue
        supplier = str(rec.get("supplier", "") or "").strip() or "—"
        year = record_year(rec) or "—"
        try:
            amount = float(rec.get("total_amount", 0) or 0)
        except (TypeError, ValueError):
            amount = 0.0
        cell = groups.setdefault(
            (supplier, year), {"count": 0, "amount": 0.0}
        )
        cell["count"] += 1
        cell["amount"] += amount
    rows = [
        {
            "supplier": supplier,
            "year": year,
            "count": cell["count"],
            "amount": round(cell["amount"], 2),
        }
        for (supplier, year), cell in sorted(
            groups.items(),
            key=lambda item: (
                item[0][0].casefold(),
                item[0][1],
            ),
        )
    ]
    return {
        "rows": rows,
        "grand": {
            "count": sum(row["count"] for row in rows),
            "amount": round(
                sum(row["amount"] for row in rows), 2
            ),
        },
    }
