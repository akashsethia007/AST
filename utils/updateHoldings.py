"""
updateHoldings.py
=================
Maintains a master Excel holdings sheet at:
    data/holdings/holdings.xlsx

One row is added per ticker per execution when st73_signal=1 or st72_signal=1.
If the ticker already has an open row (no SellDate yet), the Sell_Price and
computed columns are refreshed in-place instead of adding a duplicate.

Excel formulas written per row
--------------------------------
Profit_Loss        = Sell_Price - Buy_Price
Actual_Gain_Loss   = (Sell_Price - Buy_Price) * Qty          [Qty always 1 here; adjust if needed]
Days               = SellDate - BuyDate
Daily_Gain%        = (Sell_Price / Buy_Price) ^ (1/Days) - 1  [annualised daily]
AXirr              = XIRR over the two cash-flows for this row
SL                 = default 15% for ST73, 10% for ST72 (editable)
SL_Hit             = 1 if Sell_Price <= Buy_Price*(1-SL), else 0

Sheet-level XIRR is written as a formula in a summary cell above the table.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import openpyxl
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
_ROOT         = Path(__file__).resolve().parents[1]
HOLDINGS_PATH = _ROOT / "data" / "holdings" / "holdings.xlsx"

# ---------------------------------------------------------------------------
# Column layout  (1-indexed, matches Excel columns A, B, C …)
# ---------------------------------------------------------------------------
COLS = {
    "StockName":        1,   # A
    "Flag":             2,   # B  ST73 / ST72
    "Cap":              3,   # C  L/M/S/Z/0
    "BuyDate":          4,   # D
    "SellDate":         5,   # E  = today (refresh every run)
    "Buy_Price":        6,   # F
    "Sell_Price":       7,   # G  = today's close (refresh every run)
    "Profit_Loss":      8,   # H  formula
    "Actual_Gain_Loss": 9,   # I  formula
    "Days":             10,  # J  formula
    "Daily_Gain%":      11,  # K  formula
    "AXirr":            12,  # L  formula
    "SL":               13,  # M  editable constant (15% / 10%)
    "SL_Hit":           14,  # N  formula
}
NUM_COLS    = len(COLS)
DATA_START  = 4   # first data row (rows 1-3 are header / XIRR summary)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _col(name: str) -> str:
    return get_column_letter(COLS[name])


def _cell(name: str, row: int) -> str:
    return f"{_col(name)}{row}"


def _excel_date(dt_str: str) -> str:
    """YYYYMMDD → DD-MMM-YYYY string for Excel date cells."""
    try:
        return datetime.strptime(str(dt_str), "%Y%m%d").strftime("%d-%b-%Y")
    except Exception:
        return str(dt_str)


def _today_str() -> str:
    return datetime.today().strftime("%d-%b-%Y")


def _border():
    s = Side(style="thin")
    return Border(left=s, right=s, top=s, bottom=s)


# ---------------------------------------------------------------------------
# Formula builders
# ---------------------------------------------------------------------------
def _formulas(row: int) -> dict[str, str]:
    r    = row
    A    = _cell("StockName", r)
    F    = _cell("Buy_Price",  r)
    G    = _cell("Sell_Price", r)
    D    = _cell("BuyDate",    r)
    E    = _cell("SellDate",   r)
    M    = _cell("SL",         r)

    return {
        "SellDate":         "=TODAY()",
        "Sell_Price":       f'=GOOGLEFINANCE(CONCAT("NSE:",{A}),"price")',
        "Profit_Loss":      f"={G}-{F}",
        "Actual_Gain_Loss": f"={G}-{F}",
        "Days":             f"=IF({E}<>{D},{E}-{D},0)",
        "Daily_Gain%":      f'=GOOGLEFINANCE(CONCAT("NSE:",{A}),"changepct")/100',
        "AXirr":            f'=IFERROR(XIRR({{-{F},{G}}},{{{D},{E}}}),"")' ,
        "SL_Hit":           f"=IF({G}<={F}*(1-{M}),1,0)",
    }


# ---------------------------------------------------------------------------
# Sheet initialisation
# ---------------------------------------------------------------------------
def _create_workbook() -> Workbook:
    wb = Workbook()
    ws = wb.active
    ws.title = "Holdings"

    # Row 1 — overall XIRR label + formula (filled once data exists)
    ws["A1"] = "Overall XIRR"
    ws["A1"].font = Font(bold=True, size=12)
    ws["B1"] = ""   # placeholder; formula written dynamically

    # Row 2 — blank spacer
    # Row 3 — column headers
    headers = list(COLS.keys())
    header_fill = PatternFill("solid", fgColor="1F4E79")
    for col_name, col_idx in COLS.items():
        cell = ws.cell(row=3, column=col_idx, value=col_name)
        cell.font      = Font(bold=True, color="FFFFFF")
        cell.fill      = header_fill
        cell.alignment = Alignment(horizontal="center")
        cell.border    = _border()

    # Column widths
    widths = [14, 6, 5, 14, 14, 11, 11, 12, 16, 7, 12, 10, 6, 8]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    # Freeze panes below header
    ws.freeze_panes = "A4"

    return wb


def _write_overall_xirr(ws, last_row: int):
    """Update the overall XIRR formula in B1 to cover all data rows."""
    if last_row < DATA_START:
        ws["B1"] = "No data yet"
        return
    F_range = f"{_col('Buy_Price')}{DATA_START}:{_col('Buy_Price')}{last_row}"
    G_range = f"{_col('Sell_Price')}{DATA_START}:{_col('Sell_Price')}{last_row}"
    D_range = f"{_col('BuyDate')}{DATA_START}:{_col('BuyDate')}{last_row}"
    E_range = f"{_col('SellDate')}{DATA_START}:{_col('SellDate')}{last_row}"
    # Build cash-flow arrays: negative buys, positive sells
    ws["B1"] = (
        f'=IFERROR(XIRR('
        f'IF(ROW({F_range})-ROW({_col("Buy_Price")}{DATA_START})+1=ROW({F_range})-ROW({_col("Buy_Price")}{DATA_START})+1,'
        f'({G_range})-({F_range}),0),'
        f'{D_range}),"")'
    )
    # Simpler readable version that works in Excel:
    ws["B1"] = (
        f"=IFERROR(XIRR("
        f"({_col('Sell_Price')}{DATA_START}:{_col('Sell_Price')}{last_row}"
        f"-{_col('Buy_Price')}{DATA_START}:{_col('Buy_Price')}{last_row}),"
        f"{_col('SellDate')}{DATA_START}:{_col('SellDate')}{last_row}"
        f"),\"N/A\")"
    )
    ws["B1"].font = Font(bold=True, size=12, color="00B050")


# ---------------------------------------------------------------------------
# Row styling
# ---------------------------------------------------------------------------
def _style_row(ws, row: int, flag: str):
    if flag == "ST73":
        fill = PatternFill("solid", fgColor="E2EFDA")   # light green
    elif flag == "ST72":
        fill = PatternFill("solid", fgColor="DDEBF7")   # light blue
    else:
        fill = None

    for col_idx in range(1, NUM_COLS + 1):
        cell = ws.cell(row=row, column=col_idx)
        cell.border = _border()
        if fill:
            cell.fill = fill

    # Format date cells
    for col_name in ("BuyDate", "SellDate"):
        ws.cell(row=row, column=COLS[col_name]).number_format = "DD-MMM-YYYY"

    # Format price / money cells
    for col_name in ("Buy_Price", "Sell_Price", "Profit_Loss", "Actual_Gain_Loss"):
        ws.cell(row=row, column=COLS[col_name]).number_format = "#,##0.00"

    # Format percentage cells
    for col_name in ("Daily_Gain%", "AXirr", "SL"):
        ws.cell(row=row, column=COLS[col_name]).number_format = "0.00%"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def update_holdings(signals: list[dict], run_date: str):
    """
    Upsert holdings from today's signals into the master Excel file.

    Parameters
    ----------
    signals  : list of result dicts from _process_batch (st73/st72 signal == 1)
    run_date : YYYYMMDD string (DT from start_here.py)
    """
    HOLDINGS_PATH.parent.mkdir(parents=True, exist_ok=True)

    # Load or create workbook
    if HOLDINGS_PATH.exists():
        wb = openpyxl.load_workbook(str(HOLDINGS_PATH))
        ws = wb["Holdings"]
    else:
        wb = _create_workbook()
        ws = wb["Holdings"]

    # Build lookup: StockName → list of row indices that are open (no SellDate or SellDate == today)
    existing: dict[str, list[int]] = {}
    last_row = ws.max_row
    for r in range(DATA_START, last_row + 1):
        name = ws.cell(row=r, column=COLS["StockName"]).value
        if name:
            existing.setdefault(str(name), []).append(r)

    today_disp = _today_str()
    today_dt   = datetime.today()

    for sig in signals:
        ticker   = sig["ticker"]
        flag     = "ST73" if sig.get("st73_signal") == 1 else "ST72"
        cap      = sig.get("cap_category", "0")
        buy_px   = sig["close_price"]
        buy_date = _excel_date(run_date)
        sl_pct   = 0.15 if flag == "ST73" else 0.10

        if ticker in existing:
            # Existing row — Google Sheets formulas keep SellDate/Sell_Price live, nothing to do
            pass
        else:
            # New row
            r = ws.max_row + 1 if ws.max_row >= DATA_START else DATA_START
            # Avoid writing on header row
            if r < DATA_START:
                r = DATA_START

            formulas = _formulas(r)

            ws.cell(row=r, column=COLS["StockName"]).value        = ticker
            ws.cell(row=r, column=COLS["Flag"]).value             = flag
            ws.cell(row=r, column=COLS["Cap"]).value              = cap
            ws.cell(row=r, column=COLS["BuyDate"]).value          = buy_date
            ws.cell(row=r, column=COLS["SellDate"]).value         = formulas["SellDate"]
            ws.cell(row=r, column=COLS["Buy_Price"]).value        = buy_px
            ws.cell(row=r, column=COLS["Sell_Price"]).value       = formulas["Sell_Price"]
            ws.cell(row=r, column=COLS["Profit_Loss"]).value      = formulas["Profit_Loss"]
            ws.cell(row=r, column=COLS["Actual_Gain_Loss"]).value = formulas["Actual_Gain_Loss"]
            ws.cell(row=r, column=COLS["Days"]).value             = formulas["Days"]
            ws.cell(row=r, column=COLS["Daily_Gain%"]).value      = formulas["Daily_Gain%"]
            ws.cell(row=r, column=COLS["AXirr"]).value            = formulas["AXirr"]
            ws.cell(row=r, column=COLS["SL"]).value               = sl_pct
            ws.cell(row=r, column=COLS["SL_Hit"]).value           = formulas["SL_Hit"]

            _style_row(ws, r, flag)
            existing[ticker] = [r]

    # Update overall XIRR formula
    _write_overall_xirr(ws, ws.max_row)

    wb.save(str(HOLDINGS_PATH))
    print(f"INFO  :: Holdings updated → {HOLDINGS_PATH}  ({ws.max_row - DATA_START + 1} positions)")
