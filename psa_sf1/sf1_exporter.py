"""Official DepEd SF1 (School Form 1 - School Register) Excel (.xlsx) exporter."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Iterable

from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Border, Font, Side
from openpyxl.utils import get_column_letter

from .models import PSADocumentRecord


def _get_logo_path() -> Path | None:
    """Locate bundled DepEd logo in source tree or PyInstaller bundle."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    for candidate in (
        base / "psa_sf1" / "assets" / "deped_logo.png",
        Path(__file__).resolve().parent / "assets" / "deped_logo.png",
    ):
        if candidate.is_file():
            return candidate
    return None


TOTAL_COLUMNS = 18  # Columns A..R matching the standard SF1 print/sheet layout

COLUMN_WIDTHS = {
    1: 15,   # A: LRN
    2: 34,   # B: NAME (Last Name, First Name, Middle Name)
    3: 8,    # C: Sex (M/F)
    4: 15,   # D: BIRTH DATE (mm/dd/yyyy)
    5: 12,   # E: AGE as of 1st Friday June
    6: 13,   # F: MOTHER TONGUE
    7: 13,   # G: IP (Ethnic Group)
    8: 13,   # H: RELIGION
    9: 18,   # I: ADDRESS - House #/ Street/ Sitio/ Purok
    10: 14,  # J: ADDRESS - Barangay
    11: 16,  # K: ADDRESS - Municipality/ City
    12: 14,  # L: ADDRESS - Province
    13: 28,  # M: PARENTS - Father's Name
    14: 28,  # N: PARENTS - Mother's Maiden Name
    15: 18,  # O: GUARDIAN - Name
    16: 13,  # P: GUARDIAN - Relationship
    17: 16,  # Q: Contact Number of Parent or Guardian
    18: 22,  # R: REMARKS
}


def _split_name_parts(full_name: str) -> tuple[str, str, str]:
    """Split 'LAST, FIRST MIDDLE' or 'FIRST MIDDLE LAST' into (last, first, middle)."""
    text = " ".join((full_name or "").split()).strip()
    if not text:
        return ("", "", "")
    if "," in text:
        last_part, rest = text.split(",", 1)
        tokens = rest.strip().split()
        if len(tokens) >= 2:
            return (last_part.strip(), " ".join(tokens[:-1]), tokens[-1])
        if len(tokens) == 1:
            return (last_part.strip(), tokens[0], "")
        return (last_part.strip(), "", "")

    tokens = text.split()
    if len(tokens) >= 3:
        return (tokens[-1], " ".join(tokens[:-2]), tokens[-2])
    if len(tokens) == 2:
        return (tokens[1], tokens[0], "")
    return (tokens[0], "", "")


def _format_sf1_last_first_middle(full_name: str) -> str:
    """Format name as 'LAST NAME, FIRST NAME MIDDLE NAME' for SF1 columns."""
    last, first, middle = _split_name_parts(full_name)
    if not last and not first and not middle:
        return ""
    rest = " ".join(part for part in (first, middle) if part).strip()
    if last and rest:
        return f"{last}, {rest}"
    return last or rest


def export_to_sf1_xlsx(records: Iterable[PSADocumentRecord], output_path: str | Path) -> Path:
    """Export extracted PSA records into the official DepEd SF1 .xlsx layout.

    Only Name (B), Sex (C), Birth Date (D), Father's Name (M), and
    Mother's Maiden Name (N) are populated; LRN and all other fields are left blank.
    """
    out = Path(output_path)
    record_list = list(records)
    wb = Workbook()
    ws = wb.active
    ws.title = "SF1"

    thin = Side(border_style="thin", color="000000")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    bold_font = Font(name="Calibri", size=10, bold=True)
    small_bold = Font(name="Calibri", size=9, bold=True)
    data_font = Font(name="Calibri", size=10)

    for col_idx, width in COLUMN_WIDTHS.items():
        ws.column_dimensions[get_column_letter(col_idx)].width = width

    # Rows 1-2: Title
    ws.row_dimensions[1].height = 22
    ws.row_dimensions[2].height = 16
    for r in (3, 4, 5, 6, 7):
        ws.row_dimensions[r].height = 16

    ws.merge_cells("A1:R1")
    ws["A1"] = "School Form 1 (SF 1) School Register"
    ws["A1"].font = Font(name="Calibri", size=13, bold=True)
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells("A2:R2")
    ws["A2"] = "(This replaces Form 1, Master List & STS Form 2-Family Background and Profile)"
    ws["A2"].font = Font(name="Calibri", size=8, italic=True)
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")

    logo_path = _get_logo_path()
    if logo_path is not None:
        logo = XLImage(str(logo_path))
        logo.width = 88
        logo.height = 88
        ws.add_image(logo, "A1")

    # Rows 4 & 6: School metadata labels
    ws["B4"] = "School ID"
    ws["F4"] = "Division"
    ws["K4"] = "District"
    ws["B6"] = "School Name"
    ws["G6"] = "School Year"
    ws["K6"] = "Grade Level"
    ws["N6"] = "Section"
    for cell_ref in ("B4", "F4", "K4", "B6", "G6", "K6", "N6"):
        ws[cell_ref].font = small_bold
        ws[cell_ref].alignment = Alignment(horizontal="right", vertical="center")

    # Rows 8-9: Table headers
    ws.row_dimensions[8].height = 22
    ws.row_dimensions[9].height = 36

    merges_with_text = [
        ("A8:A9", "A8", "LRN"),
        ("B8:B9", "B8", "NAME\n(Last Name, First Name, Middle Name)"),
        ("C8:C9", "C8", "Sex\n(M/F)"),
        ("D8:D9", "D8", "BIRTH DATE\n(mm/dd/yyyy)"),
        ("E8:E9", "E8", "AGE as of\n1st Friday June"),
        ("F8:F9", "F8", "MOTHER\nTONGUE"),
        ("G8:G9", "G8", "IP\n(Ethnic Group)"),
        ("H8:H9", "H8", "RELIGION"),
        ("I8:L8", "I8", "ADDRESS"),
        ("M8:N8", "M8", "PARENTS"),
        ("O8:P8", "O8", "GUARDIAN\n(If not Parent)"),
        ("Q8:Q9", "Q8", "Contact Number of\nParent or Guardian"),
    ]
    for merge_range, top_left, text in merges_with_text:
        ws.merge_cells(merge_range)
        ws[top_left] = text

    ws["I9"] = "House #/\nStreet/\nSitio/\nPurok"
    ws["J9"] = "Barangay"
    ws["K9"] = "Municipality/\nCity"
    ws["L9"] = "Province"
    ws["M9"] = "Father's Name (Last Name, First Name, Middle Name)"
    ws["N9"] = "Mother's Maiden Name (Last Name, First Name, Middle Name)"
    ws["O9"] = "Name"
    ws["P9"] = "Relation-\nship"
    ws["R8"] = "REMARKS"
    ws["R9"] = "(Please refer to the legend on last page)"

    for r in (8, 9):
        for c in range(1, TOTAL_COLUMNS + 1):
            cell = ws.cell(row=r, column=c)
            cell.font = small_bold
            cell.border = border
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    # Data rows starting at Row 10
    start_row = 10
    row_count = max(len(record_list), 1)
    for idx in range(row_count):
        r = start_row + idx
        ws.row_dimensions[r].height = 20

        if idx < len(record_list):
            rec = record_list[idx]
            ws.cell(row=r, column=2, value=_format_sf1_last_first_middle(rec.name))
            ws.cell(row=r, column=3, value=rec.sex)
            ws.cell(row=r, column=4, value=rec.birthdate)
            ws.cell(row=r, column=13, value=_format_sf1_last_first_middle(rec.father_name))
            ws.cell(row=r, column=14, value=_format_sf1_last_first_middle(rec.mother_maiden_name))

        for c in range(1, TOTAL_COLUMNS + 1):
            cell = ws.cell(row=r, column=c)
            cell.font = data_font
            cell.border = border
            align_h = "center" if c in (3, 4) else "left"
            cell.alignment = Alignment(horizontal=align_h, vertical="center")

    # Footer / Legend section
    footer_row = start_row + row_count + 1
    ws.merge_cells(start_row=footer_row, start_column=1, end_row=footer_row, end_column=10)
    ws.cell(row=footer_row, column=1, value="List and Code of Indicators under REMARKS column").font = bold_font
    ws.cell(row=footer_row, column=1, ).alignment = Alignment(horizontal="center")
    ws.cell(row=footer_row, column=14, value="Prepared by:").font = small_bold
    ws.cell(row=footer_row, column=17, value="Certified Correct:").font = small_bold

    legend_rows = [
        ("Indicator", "Code", "Required Information", "Code", "Required Information", "REGISTERED", "BoSY", "EoSY"),
        ("Transferred Out", "T/O", "Name of Public (P) Private (PR) School & Effectivity Date", "CCT", "CCT Control/reference number & Effectivity Date", "MALE", "", ""),
        ("Transferred IN", "T/I", "Name of Public (P) Private (PR) School & Effectivity Date", "B/A", "Name of school last attended & Year", "FEMALE", "", ""),
        ("Dropped", "DRP", "Reason and Effectivity Date", "LWD", "Specify", "TOTAL", "", ""),
        ("Late Enrollment", "LE", "Reason (Enrollment beyond 1st Friday of June)", "ACL", "Specify Level & Effectivity Data", "", "", ""),
    ]
    for offset, row_data in enumerate(legend_rows, start=1):
        rr = footer_row + offset
        ws.cell(row=rr, column=1, value=row_data[0]).font = data_font
        ws.cell(row=rr, column=2, value=row_data[1]).font = data_font
        ws.cell(row=rr, column=3, value=row_data[2]).font = data_font
        ws.cell(row=rr, column=7, value=row_data[3]).font = data_font
        ws.cell(row=rr, column=8, value=row_data[4]).font = data_font
        ws.cell(row=rr, column=11, value=row_data[5]).font = small_bold
        ws.cell(row=rr, column=12, value=row_data[6]).font = small_bold
        ws.cell(row=rr, column=13, value=row_data[7]).font = small_bold

    ws.freeze_panes = "C10"
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out))
    return out
