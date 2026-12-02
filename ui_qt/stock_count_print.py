from __future__ import annotations

from html import escape
from pathlib import Path

from PySide6.QtCore import QMarginsF, QUrl
from PySide6.QtGui import QPageLayout, QPageSize, QTextDocument
from PySide6.QtPrintSupport import QPrintPreviewDialog, QPrinter
from PySide6.QtWidgets import QFileDialog, QMessageBox

from mini_erp.stock_count_service import OPEN

from .company_profile import contrast_text_color, is_hex_color
from .formatters import fmt_currency, fmt_qty

LOGO = "company_logo"
TYPE_LABELS = {"material": "Materiały", "produkt": "Produkty"}
TYPE_ORDER = {"material": 0, "produkt": 1}
EPS = 1e-9


def _nb_qty(value) -> str:
    """Ilość w raporcie: bez zbędnych zer po przecinku, twarde spacje (liczba nie łamie się w środku)."""
    text = f"{value:,.3f}".replace(",", "\u00a0").replace(".", ",")
    if "," in text:
        text = text.rstrip("0").rstrip(",")
    return text


def _nb_cur(value) -> str:
    return fmt_currency(value).replace(" ", "\u00a0")


def _date(text: str) -> str:
    return (text or "")[:10]


class StockCountPrinter:
    """Wydruki inwentaryzacji: arkusz spisu z natury (do wypełnienia długopisem) oraz protokół z wynikiem
    finansowym. Dokument HTML -> QTextDocument -> podgląd/drukarka/PDF, tak samo jak zestawienie sprzedaży."""

    def __init__(self, company_getter=None) -> None:
        self._company_getter = company_getter

    # ------------------------------------------------------------------ wspólne

    def _company(self):
        try:
            return self._company_getter() if self._company_getter else None
        except Exception:
            return None

    def _style(self) -> tuple[str, str, str]:
        company = self._company()
        accent = company.data.accent_color if company is not None and is_hex_color(company.data.accent_color) else "#4b5563"
        return accent, contrast_text_color(accent), "#9ca3af"

    def _header(self, with_logo: bool) -> str:
        company = self._company()
        accent = self._style()[0]
        rule = (f"<table width='100%' cellspacing='0' cellpadding='0'><tr><td bgcolor='{accent}' height='3' "
                f"style='font-size:2pt;'>&nbsp;</td></tr></table>")
        if company is None or not (company.data.has_text() or with_logo):
            return ""
        logo_cell = ""
        if with_logo:
            image = company.logo_image_for_documents()
            ratio = (image.width() / image.height()) if image is not None and image.height() else 1.0
            h = 56
            w = round(h * ratio)
            if w > 200:
                w, h = 200, round(200 / ratio)
            logo_cell = f"<td width='{w + 16}' valign='top'><img src='{LOGO}' width='{w}' height='{h}'></td>"
        seller = f"<td valign='top'>{company.header_html()}</td>"
        return (f"<table width='100%' cellspacing='0' cellpadding='0'><tr>{logo_cell}{seller}</tr></table>"
                f"<p style='font-size:4pt;'>&nbsp;</p>{rule}")

    def build_document(self, html_builder, *args, **kwargs) -> QTextDocument:
        document = QTextDocument()
        document.setDocumentMargin(0)
        company = self._company()
        logo = company.logo_image_for_documents() if company is not None else None
        if logo is not None:
            document.addResource(QTextDocument.ImageResource, QUrl(LOGO), logo)
        document.setHtml(html_builder(*args, with_logo=logo is not None, **kwargs))
        return document

    @staticmethod
    def new_printer(landscape: bool = False) -> QPrinter:
        printer = QPrinter(QPrinter.HighResolution)
        printer.setPageSize(QPageSize(QPageSize.A4))
        printer.setPageOrientation(QPageLayout.Landscape if landscape else QPageLayout.Portrait)
        printer.setPageMargins(QMarginsF(12, 12, 12, 12), QPageLayout.Millimeter)
        return printer

    def deliver(self, parent, document: QTextDocument, title: str, default_name: str) -> None:
        """Pyta: podgląd i druk albo zapis PDF."""
        box = QMessageBox(parent)
        box.setWindowTitle(title)
        box.setText(f"{title}\n\nCo zrobić z dokumentem?")
        preview = box.addButton("Podgląd i druk…", QMessageBox.AcceptRole)
        pdf = box.addButton("Zapisz PDF…", QMessageBox.ActionRole)
        box.addButton("Anuluj", QMessageBox.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is preview:
            printer = self.new_printer()
            dialog = QPrintPreviewDialog(printer, parent)
            dialog.setWindowTitle(title)
            dialog.resize(940, 780)
            dialog.paintRequested.connect(lambda p: document.print_(p))
            dialog.exec()        # printer i document żyją do zamknięcia okna
        elif clicked is pdf:
            path, _ = QFileDialog.getSaveFileName(parent, "Zapisz PDF", default_name, "PDF (*.pdf)")
            if not path:
                return
            if not path.lower().endswith(".pdf"):
                path += ".pdf"
            try:
                printer = self.new_printer()
                printer.setOutputFormat(QPrinter.PdfFormat)
                printer.setOutputFileName(path)
                document.print_(printer)
                if not Path(path).exists():
                    raise OSError("Plik nie został utworzony.")
            except OSError as exc:
                QMessageBox.warning(parent, "Błąd zapisu", str(exc))

    # ------------------------------------------------------------------ arkusz spisu

    def sheet_html(self, count, lines, show_system: bool = False, only_uncounted: bool = False,
                   with_logo: bool = False) -> str:
        accent, fg, _ = self._style()
        rows = [l for l in lines if not only_uncounted or l.counted_qty is None]
        rows.sort(key=lambda l: (TYPE_ORDER.get(l.item_type, 9), l.name.lower()))
        cols = 7 if show_system else 6
        th = f"background-color:{accent};color:{fg};"
        body, n, current = [], 0, None
        for l in rows:
            if l.item_type != current:
                current = l.item_type
                body.append(f"<tr bgcolor='#e5e7eb'><td colspan='{cols}'><b>{escape(TYPE_LABELS.get(current, current or 'Pozycje'))}</b></td></tr>")
            n += 1
            system = f"<td align='right' style='white-space:nowrap;'>{_nb_qty(l.system_qty)}</td>" if show_system else ""
            body.append(f"<tr><td align='right'>{n}</td><td style='white-space:nowrap;'>{escape(l.sku)}</td><td>{escape(l.name)}</td>"
                        f"<td align='center'>{escape(l.unit)}</td>{system}"
                        "<td height='26'>&nbsp;</td><td>&nbsp;</td></tr>")
        system_th = f"<th style='{th}' width='13%'>System</th>" if show_system else ""
        mode = "z podanym stanem systemowym" if show_system else "spis „w ciemno” (bez stanu systemowego)"
        return (
            "<html><body style='font-family:sans-serif;font-size:9.5pt;'>"
            f"{self._header(with_logo)}"
            f"<h2>Arkusz spisu z natury {escape(count.number)}</h2>"
            f"<p>Data utworzenia spisu: <b>{escape(_date(count.created_at))}</b> &nbsp;·&nbsp; {mode}"
            f"{'<br>Opis: ' + escape(count.note) if count.note else ''}</p>"
            "<p>Data liczenia: ........................ &nbsp;&nbsp; Osoby liczące: "
            "........................................................</p>"
            "<table width='100%' border='1' cellspacing='0' cellpadding='4'>"
            f"<thead><tr><th style='{th}' width='6%'>Lp.</th><th style='{th}' width='12%'>Kod</th>"
            f"<th style='{th}' align='left'>Nazwa</th><th style='{th}' width='7%'>J.m.</th>{system_th}"
            f"<th style='{th}' width='16%'>Policzono</th><th style='{th}' width='16%'>Uwagi</th></tr></thead>"
            f"{''.join(body)}</table>"
            f"<p>Liczba pozycji: <b>{n}</b></p>"
            "<p>&nbsp;</p><table width='100%'><tr>"
            "<td align='center'>.............................<br>Liczył(a)</td>"
            "<td align='center'>.............................<br>Sprawdził(a)</td>"
            "<td align='center'>.............................<br>Przewodniczący komisji</td></tr></table>"
            "</body></html>")

    # ------------------------------------------------------------------ protokół

    @staticmethod
    def totals(lines) -> dict:
        t = dict(total=len(lines), counted=0, equal=0, surplus_n=0, shortage_n=0, uncounted=0, unpriced=0,
                 surplus_value=0.0, shortage_value=0.0, system_value=0.0, counted_value=0.0)
        for l in lines:
            if l.counted_qty is None:
                t["uncounted"] += 1
                continue
            t["counted"] += 1
            t["system_value"] += l.system_qty * l.unit_value
            t["counted_value"] += l.counted_qty * l.unit_value
            diff = l.counted_qty - l.system_qty
            if abs(diff) <= EPS:
                t["equal"] += 1
                continue
            if l.unit_value <= 0:
                t["unpriced"] += 1
            if diff > 0:
                t["surplus_n"] += 1
                t["surplus_value"] += diff * l.unit_value
            else:
                t["shortage_n"] += 1
                t["shortage_value"] += -diff * l.unit_value
        t["result"] = t["surplus_value"] - t["shortage_value"]
        return t

    def report_html(self, count, lines, with_logo: bool = False) -> str:
        accent, fg, _ = self._style()
        t = self.totals(lines)
        th = f"background-color:{accent};color:{fg};"
        diffs = [l for l in lines if l.counted_qty is not None and abs(l.counted_qty - l.system_qty) > EPS]
        diffs.sort(key=lambda l: -abs(l.diff_value or 0))
        rows = []
        for n, l in enumerate(diffs, 1):
            value = l.diff_value or 0.0
            color = "#15803d" if value > 0 else ("#b91c1c" if value < 0 else "#111827")
            sign = "+" if l.diff > 0 else ""
            price = _nb_cur(l.unit_value) if l.unit_value > 0 else "brak"
            rows.append(
                f"<tr><td align='right' style='white-space:nowrap;'>{n}</td><td style='white-space:nowrap;'>{escape(l.sku)}</td><td>{escape(l.name)}</td>"
                f"<td align='center'>{escape(l.unit)}</td><td align='right' style='white-space:nowrap;'>{_nb_qty(l.system_qty)}</td>"
                f"<td align='right' style='white-space:nowrap;'>{_nb_qty(l.counted_qty)}</td>"
                f"<td align='right' style='white-space:nowrap;color:{color};'><b>{sign}{_nb_qty(l.diff)}</b></td>"
                f"<td align='right' style='white-space:nowrap;'>{price}</td>"
                f"<td align='right' style='white-space:nowrap;color:{color};'><b>{'+' if value > 0 else ''}{_nb_cur(value)}</b></td></tr>")
        table = ("<table width='100%' border='1' cellspacing='0' cellpadding='3' style='font-size:8pt;'>"
                 f"<thead><tr><th style='{th}' width='5%'>Lp.</th><th style='{th}' width='10%'>Kod</th>"
                 f"<th style='{th}' align='left'>Nazwa</th><th style='{th}' width='6%'>J.m.</th>"
                 f"<th style='{th}' width='10%'>System</th><th style='{th}' width='10%'>Spis</th>"
                 f"<th style='{th}' width='10%'>Różnica</th><th style='{th}' width='13%'>Cena jedn.</th>"
                 f"<th style='{th}' width='16%'>Wartość różnicy</th></tr></thead>{''.join(rows)}</table>"
                 ) if rows else "<p><i>Brak różnic — stany w systemie zgadzają się ze spisem.</i></p>"
        color = "#15803d" if t["result"] > 0 else ("#b91c1c" if t["result"] < 0 else "#111827")
        verdict = ("nadwyżka (zysk)" if t["result"] > 0 else "niedobór (strata)" if t["result"] < 0 else "bez różnic")
        status = "zatwierdzony" if count.status != OPEN else "<span style='color:#b91c1c;'>PROJEKT — spis niezatwierdzony</span>"
        approved = f" &nbsp;·&nbsp; Zatwierdzono: <b>{escape(_date(count.approved_at))}</b>" if count.approved_at else ""
        notes = []
        if t["uncounted"]:
            notes.append(f"{t['uncounted']} pozycji nie zostało policzonych — zatwierdzenie ich nie zmienia i nie ujęto ich w wyniku.")
        if t["unpriced"]:
            notes.append(f"{t['unpriced']} pozycji z różnicą nie ma historii zakupów — wyceniono je na 0 zł, więc wynik finansowy jest zaniżony.")
        notes.append("Wycena: średnia cena zakupu z chwili utworzenia spisu (netto). Zakupy bez ceny nie wchodzą do wyceny.")
        summary = (
            "<table width='75%' border='1' cellspacing='0' cellpadding='5'>"
            f"<tr><td>Pozycje w spisie / policzone</td><td align='right' style='white-space:nowrap;'><b>{t['total']} / {t['counted']}</b></td></tr>"
            f"<tr><td>Zgodne ze stanem</td><td align='right' style='white-space:nowrap;'>{t['equal']}</td></tr>"
            f"<tr><td>Nadwyżki (pozycji / wartość)</td><td align='right' style='white-space:nowrap;color:#15803d;'>{t['surplus_n']} / +{_nb_cur(t['surplus_value'])}</td></tr>"
            f"<tr><td>Niedobory (pozycji / wartość)</td><td align='right' style='white-space:nowrap;color:#b91c1c;'>{t['shortage_n']} / −{_nb_cur(t['shortage_value'])}</td></tr>"
            f"<tr><td>Wartość zapasu wg systemu (policzone)</td><td align='right' style='white-space:nowrap;'>{_nb_cur(t['system_value'])}</td></tr>"
            f"<tr><td>Wartość zapasu wg spisu</td><td align='right' style='white-space:nowrap;'>{_nb_cur(t['counted_value'])}</td></tr>"
            f"<tr bgcolor='#f3f4f6'><td><b>Wynik finansowy inwentaryzacji</b><br>{verdict}</td>"
            f"<td align='right' style='white-space:nowrap;font-size:12pt;color:{color};'><b>{'+' if t['result'] > 0 else ''}{_nb_cur(t['result'])}</b></td></tr>"
            "</table>")
        return (
            "<html><body style='font-family:sans-serif;font-size:8.5pt;'>"
            f"{self._header(with_logo)}"
            f"<h2>Protokół z inwentaryzacji {escape(count.number)}</h2>"
            f"<p>Data spisu: <b>{escape(_date(count.created_at))}</b>{approved} &nbsp;·&nbsp; Status: <b>{status}</b>"
            f"{'<br>Opis: ' + escape(count.note) if count.note else ''}</p>"
            f"<h3>Podsumowanie</h3>{summary}"
            f"<p style='color:#4b5563;'>{'<br>'.join(escape(n) for n in notes)}</p>"
            f"<h3>Różnice inwentaryzacyjne (od największej wartości)</h3>{table}"
            "<p>&nbsp;</p><table width='100%'><tr>"
            "<td align='center'>.............................<br>Komisja spisowa</td>"
            "<td align='center'>.............................<br>Sprawdził(a)</td>"
            "<td align='center'>.............................<br>Zatwierdził(a)</td></tr></table>"
            "</body></html>")
