from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from mini_erp.database import connect


@dataclass
class Suggestion:
    severity: str   # "error" | "warning" | "info" | "success"
    title: str
    body: str
    icon: str       # emoji — wyświetlane w UI bez dodatkowych ikon


class SuggestionService:
    """Generuje listę alertów i sugestii na podstawie bieżących danych w bazie.
    Wywoływany przy każdym odświeżeniu dashboardu."""

    def get_suggestions(self) -> list[Suggestion]:
        suggestions: list[Suggestion] = []
        suggestions.extend(self._check_stock())
        suggestions.extend(self._check_sales_activity())
        suggestions.extend(self._check_fleet())
        suggestions.extend(self._check_backup())
        suggestions.extend(self._positive_highlights())
        return suggestions

    # ------------------------------------------------------------------
    # Magazyn
    # ------------------------------------------------------------------

    def _check_stock(self) -> list[Suggestion]:
        result = []
        with connect() as conn:
            # Pozycje z zerowym stanem
            zeros = conn.execute(
                "SELECT name, item_type FROM items WHERE stock_quantity <= 0 ORDER BY name"
            ).fetchall()
            if zeros:
                names = ", ".join(r["name"] for r in zeros[:5])
                extra = f" (+{len(zeros)-5} więcej)" if len(zeros) > 5 else ""
                result.append(Suggestion(
                    severity="error",
                    icon="📦",
                    title=f"Zerowy stan magazynu ({len(zeros)} poz.)",
                    body=f"{names}{extra}",
                ))

            # Pozycje z bardzo niskim stanem (< 10% maks. zakupionej ilości)
            low = conn.execute("""
                SELECT i.name, i.stock_quantity, i.unit,
                       COALESCE(MAX(p.quantity),0) AS max_batch
                FROM items i
                LEFT JOIN purchases p ON p.item_id = i.id
                WHERE i.stock_quantity > 0
                GROUP BY i.id
                HAVING max_batch > 0 AND i.stock_quantity < max_batch * 0.1
                ORDER BY i.name
            """).fetchall()
            for r in low[:3]:
                result.append(Suggestion(
                    severity="warning",
                    icon="⚠️",
                    title=f"Niski stan: {r['name']}",
                    body=f"Pozostało {r['stock_quantity']:.2f} {r['unit']}",
                ))
        return result

    # ------------------------------------------------------------------
    # Aktywność sprzedażowa
    # ------------------------------------------------------------------

    def _check_sales_activity(self) -> list[Suggestion]:
        result = []
        cutoff_30 = (date.today() - timedelta(days=30)).strftime("%Y-%m-%d")
        cutoff_7  = (date.today() - timedelta(days=7)).strftime("%Y-%m-%d")

        with connect() as conn:
            # Brak sprzedaży od 30 dni
            last_sale = conn.execute(
                "SELECT MAX(created_at) AS last FROM sales"
            ).fetchone()["last"]
            if last_sale and last_sale[:10] < cutoff_30:
                result.append(Suggestion(
                    severity="warning",
                    icon="📉",
                    title="Brak sprzedaży od ponad 30 dni",
                    body=f"Ostatnia transakcja: {last_sale[:10]}",
                ))

            # Klienci bez sprzedaży od 30 dni (mający historię)
            inactive = conn.execute("""
                SELECT c.name, MAX(s.created_at) AS last
                FROM clients c
                JOIN sales s ON s.client_id = c.id
                GROUP BY c.id
                HAVING last < ?
                ORDER BY last
                LIMIT 3
            """, (cutoff_30,)).fetchall()
            for r in inactive:
                result.append(Suggestion(
                    severity="info",
                    icon="👤",
                    title=f"Nieaktywny klient: {r['name']}",
                    body=f"Brak zamówień od {r['last'][:10]}",
                ))

            # Duża sprzedaż w ostatnim tygodniu (pozytywny alert)
            week_total = conn.execute(
                "SELECT COALESCE(SUM(total),0) AS t FROM sales WHERE created_at >= ?",
                (cutoff_7,)
            ).fetchone()["t"]
            if week_total > 0:
                result.append(Suggestion(
                    severity="success",
                    icon="📈",
                    title="Sprzedaż w ostatnich 7 dniach",
                    body=f"{week_total:,.2f} zł".replace(",", " "),
                ))

        return result

    # ------------------------------------------------------------------
    # Flota
    # ------------------------------------------------------------------

    def _check_fleet(self) -> list[Suggestion]:
        result = []
        cutoff_30 = (date.today() - timedelta(days=30)).strftime("%Y-%m-%d")

        with connect() as conn:
            # Sprawdź czy tabele floty istnieją
            tables = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()]
            if "vehicles" not in tables:
                return result

            vehicles = conn.execute("SELECT id, name FROM vehicles").fetchall()
            for v in vehicles:
                # Ostatni serwis
                last_maint = conn.execute(
                    "SELECT MAX(date) AS d, MAX(next_service_km) AS km FROM maintenance_logs WHERE vehicle_id=?",
                    (v["id"],)
                ).fetchone()

                # Aktualne km
                last_fuel = conn.execute(
                    "SELECT MAX(km_total) AS km FROM fuel_logs WHERE vehicle_id=?",
                    (v["id"],)
                ).fetchone()

                current_km = float(last_fuel["km"] or 0)
                next_km    = float(last_maint["km"] or 0)

                if next_km > 0 and current_km >= next_km:
                    result.append(Suggestion(
                        severity="error",
                        icon="🔧",
                        title=f"Serwis wymagany: {v['name']}",
                        body=f"Przekroczono {current_km:.0f}/{next_km:.0f} km",
                    ))
                elif next_km > 0 and current_km >= next_km * 0.95:
                    result.append(Suggestion(
                        severity="warning",
                        icon="🔧",
                        title=f"Serwis wkrótce: {v['name']}",
                        body=f"Pozostało ok. {next_km - current_km:.0f} km",
                    ))

                # Brak tankowania od 30 dni
                last_f_date = conn.execute(
                    "SELECT MAX(date) AS d FROM fuel_logs WHERE vehicle_id=?",
                    (v["id"],)
                ).fetchone()["d"]
                if last_f_date and last_f_date < cutoff_30:
                    result.append(Suggestion(
                        severity="info",
                        icon="⛽",
                        title=f"Brak tankowania: {v['name']}",
                        body=f"Ostatnie: {last_f_date}",
                    ))

        return result

    # ------------------------------------------------------------------
    # Backup
    # ------------------------------------------------------------------

    def _check_backup(self) -> list[Suggestion]:
        from mini_erp.backup_service import BackupService
        svc = BackupService()
        backups = svc.list_backups()
        if not backups:
            return [Suggestion(
                severity="warning",
                icon="💾",
                title="Brak kopii zapasowej",
                body="Przejdź do Plik → Kopia zapasowa",
            )]
        last = backups[0]
        try:
            # Nazwa: mini_erp_backup_YYYY-MM-DD_HH-MM-SS.sqlite3
            date_str = last.stem.split("_backup_")[1][:10]
            last_date = date.fromisoformat(date_str)
            days_ago = (date.today() - last_date).days
            if days_ago > 7:
                return [Suggestion(
                    severity="warning",
                    icon="💾",
                    title=f"Stara kopia zapasowa ({days_ago} dni)",
                    body="Zalecana kopia co tydzień",
                )]
        except (IndexError, ValueError):
            pass
        return []

    # ------------------------------------------------------------------
    # Pozytywne wyróżnienia
    # ------------------------------------------------------------------

    def _positive_highlights(self) -> list[Suggestion]:
        result = []
        with connect() as conn:
            # Top klient w tym miesiącu
            month_start = date.today().replace(day=1).strftime("%Y-%m-%d")
            top = conn.execute("""
                SELECT c.name, SUM(s.total) AS total
                FROM sales s JOIN clients c ON c.id=s.client_id
                WHERE s.created_at >= ?
                GROUP BY s.client_id ORDER BY total DESC LIMIT 1
            """, (month_start,)).fetchone()
            if top and top["total"]:
                result.append(Suggestion(
                    severity="success",
                    icon="⭐",
                    title=f"Top klient miesiąca: {top['name']}",
                    body=f"{top['total']:,.2f} zł".replace(",", " "),
                ))

            # Top produkt w tym miesiącu
            top_p = conn.execute("""
                SELECT i.name, SUM(s.quantity) AS qty, i.unit
                FROM sales s JOIN items i ON i.id=s.product_id
                WHERE s.created_at >= ?
                GROUP BY s.product_id ORDER BY qty DESC LIMIT 1
            """, (month_start,)).fetchone()
            if top_p and top_p["qty"]:
                result.append(Suggestion(
                    severity="success",
                    icon="🏆",
                    title=f"Top produkt miesiąca: {top_p['name']}",
                    body=f"Sprzedano {top_p['qty']:.1f} {top_p['unit']}",
                ))
        return result
