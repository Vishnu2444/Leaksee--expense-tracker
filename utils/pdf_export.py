"""
Leaksee — Pure-Python PDF Financial Audit Report Generator.

Generates valid PDF 1.4 documents without external native dependencies so it
works reliably on Android (Flet/serious_python), Windows, macOS, and Linux.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Iterable, Optional

from database.models import Transaction, TransactionType


_CURRENCY_PDF_LABELS = {
    "INR": "Rs.",
    "USD": "$",
    "EUR": "EUR ",
    "GBP": "GBP ",
    "JPY": "JPY ",
    "CAD": "CAD ",
    "AUD": "AUD ",
}


def _pdf_safe_text(text: str) -> str:
    """Sanitize text for standard Type1 WinAnsi/Latin-1 PDF strings."""
    replaced = (
        str(text or "")
        .replace("₹", "Rs.")
        .replace("€", "EUR ")
        .replace("£", "GBP ")
        .replace("¥", "JPY ")
        .replace("−", "-")
        .replace("–", "-")
        .replace("—", "-")
        .replace("•", "|")
    )
    ascii_clean = replaced.encode("latin-1", "replace").decode("latin-1")
    return ascii_clean.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _fmt_amt(paise: int, currency: str) -> str:
    prefix = _CURRENCY_PDF_LABELS.get(currency, f"{currency} ")
    sign = "-" if paise < 0 else ""
    return f"{sign}{prefix}{abs(paise) / 100:,.2f}"


def generate_audit_pdf_bytes(
    *,
    user_name: str,
    profession: str,
    currency: str,
    start_date: Optional[date],
    end_date: Optional[date],
    opening_balance_paise: int,
    total_credits_paise: int,
    total_debits_paise: int,
    closing_balance_paise: int,
    entries: Iterable[tuple[Transaction, int]],
) -> bytes:
    """
    Build a multi-page A4 PDF financial audit report and return raw PDF bytes.

    Each item in ``entries`` is ``(transaction, running_balance_paise)``.
    """
    entry_list = list(entries)
    period_str = (
        f"{start_date.strftime('%d %b %Y')} to {end_date.strftime('%d %b %Y')}"
        if (start_date and end_date)
        else "All-Time Records"
    )
    generated_str = datetime.now().strftime("%d %b %Y %I:%M %p")

    # Build lines per page: (font_tag, size, text, y_step)
    # Page size: A4 (595 x 842 pt), margins 42 pt left/right, top y=795, bottom y=50
    all_rows: list[tuple[str, int, str, int]] = [
        ("F2", 16, "LEAKSEE FINANCIAL AUDIT REPORT", 22),
        ("F1", 10, f"Account: {user_name or 'User'} ({profession or 'Individual'})   |   Currency: {currency}", 15),
        ("F1", 10, f"Audit Period: {period_str}   |   Generated: {generated_str}", 18),
        ("F1", 9, "-" * 96, 14),
        ("F2", 11, "LEDGER BALANCE SUMMARY", 16),
        ("F1", 10, f"Opening Balance : {_fmt_amt(opening_balance_paise, currency)}", 14),
        ("F1", 10, f"Total Credits   : +{_fmt_amt(total_credits_paise, currency)}", 14),
        ("F1", 10, f"Total Debits    : -{_fmt_amt(total_debits_paise, currency)}", 14),
        ("F2", 10, f"Closing Balance : {_fmt_amt(closing_balance_paise, currency)}   (Entries: {len(entry_list)})", 18),
        ("F1", 9, "-" * 96, 14),
        ("F2", 10, f"{'DATE':<12} {'TYPE':<8} {'CATEGORY':<15} {'DESCRIPTION':<26} {'AMOUNT':>14} {'BALANCE':>14}", 14),
        ("F1", 9, "-" * 96, 13),
    ]

    if not entry_list:
        all_rows.append(("F1", 10, "No transactions recorded in the selected audit window.", 16))
    else:
        for txn, run_bal in entry_list:
            is_inc = txn.transaction_type == TransactionType.INCOME
            t_date = txn.transaction_date.strftime("%Y-%m-%d") if hasattr(txn.transaction_date, "strftime") else str(txn.transaction_date)
            t_type = "CREDIT" if is_inc else "DEBIT"
            cat_name = txn.category.name if getattr(txn, "category", None) else ("Income" if is_inc else "Expense")
            if getattr(txn, "subcategory", None):
                cat_name = f"{cat_name}/{txn.subcategory.name}"
            cat_col = cat_name[:14]
            desc_col = (txn.description or cat_name)[:25]
            amt_str = ("+" if is_inc else "-") + _fmt_amt(txn.amount_paise, currency)
            bal_str = _fmt_amt(run_bal, currency)
            line = f"{t_date:<12} {t_type:<8} {cat_col:<15} {desc_col:<26} {amt_str:>14} {bal_str:>14}"
            all_rows.append(("F1", 8, line, 12))

    all_rows.append(("F1", 9, "-" * 96, 16))
    all_rows.append(("F1", 9, "Verified by Leaksee Offline Ledger Engine", 12))

    # Paginate rows onto A4 pages
    pages_cmds: list[str] = []
    cur_cmds: list[str] = []
    y = 795

    def _flush_page(page_num: int):
        footer = _pdf_safe_text(f"Page {page_num}  |  Leaksee Audit")
        cur_cmds.append(f"BT /F1 8 Tf 42 28 Td ({footer}) Tj ET")
        pages_cmds.append("\n".join(cur_cmds))

    page_idx = 1
    for font_tag, size, raw_text, step in all_rows:
        if y - step < 50:
            _flush_page(page_idx)
            page_idx += 1
            cur_cmds = []
            y = 795
            hdr = _pdf_safe_text(f"{'DATE':<12} {'TYPE':<8} {'CATEGORY':<15} {'DESCRIPTION':<26} {'AMOUNT':>14} {'BALANCE':>14}")
            cur_cmds.append(f"BT /F2 10 Tf 42 {y} Td ({hdr}) Tj ET")
            y -= 14
            sep = _pdf_safe_text("-" * 96)
            cur_cmds.append(f"BT /F1 9 Tf 42 {y} Td ({sep}) Tj ET")
            y -= 13

        safe = _pdf_safe_text(raw_text)
        cur_cmds.append(f"BT /{font_tag} {size} Tf 42 {y} Td ({safe}) Tj ET")
        y -= step

    _flush_page(page_idx)

    # Assemble PDF objects
    # Object 1: Catalog, Object 2: Pages, Object 3: Courier/F1 (monospace aligns columns!), Object 4: Courier-Bold/F2
    # Wait: Courier keeps tabular columns perfectly aligned!
    objects: list[bytes] = []
    num_pages = len(pages_cmds)
    # Page objects start at obj_id = 5, content objects follow each page
    page_obj_ids = [5 + i * 2 for i in range(num_pages)]
    kids_str = " ".join(f"{pid} 0 R" for pid in page_obj_ids)

    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objects.append(f"2 0 obj\n<< /Type /Pages /Kids [{kids_str}] /Count {num_pages} >>\nendobj\n".encode("latin-1"))
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>\nendobj\n")
    objects.append(b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Courier-Bold /Encoding /WinAnsiEncoding >>\nendobj\n")

    for i, stream_str in enumerate(pages_cmds):
        p_id = 5 + i * 2
        c_id = p_id + 1
        stream_bytes = stream_str.encode("latin-1")
        page_obj = (
            f"{p_id} 0 obj\n"
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
            f"/Contents {c_id} 0 R >>\nendobj\n"
        ).encode("latin-1")
        content_obj = (
            f"{c_id} 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("latin-1")
            + stream_bytes
            + b"\nendstream\nendobj\n"
        )
        objects.append(page_obj)
        objects.append(content_obj)

    header = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"
    buf = bytearray(header)
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(len(buf))
        buf.extend(obj)

    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n".encode("latin-1"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    buf.extend(
        (
            f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("latin-1")
    )
    return bytes(buf)
