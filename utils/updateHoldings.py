"""
updateHoldings.py
=================
Produces two holdings files after every execution:

  data/holdings/holdings.csv   — Google Sheets upload (GOOGLEFINANCE formulas)
  data/holdings/holdings.xlsx  — Excel (live stock data type, prices from last run)

New tickers are appended; existing tickers get Sell_Price + Daily_Gain% refreshed
in the xlsx on every run.
"""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

import openpyxl
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
_ROOT          = Path(__file__).resolve().parents[1]
_DIR           = _ROOT / "data" / "holdings"
CSV_PATH       = _DIR / "holdings.csv"
XLSX_PATH      = _DIR / "holdings.xlsx"

HEADERS = [
    "StockName", "Flag", "Cap", "BuyDate",
    "SellDate", "Buy_Price", "Sell_Price",
    "Profit_Loss", "Actual_Gain_Loss", "Days",
    "Daily_Gain%", "AXirr", "SL", "SL_Hit",
]

# xlsx column positions (1-indexed)
COLS = {h: i for i, h in enumerate(HEADERS, start=1)}
DATA_ROW = 2   # row 1 = header

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------
def _excel_date(dt_str: str) -> str:
    try:
        return datetime.strptime(str(dt_str), "%Y%m%d").strftime("%d-%b-%Y")
    except Exception:
        return str(dt_str)


def _border():
    s = Side(style="thin")
    return Border(left=s, right=s, top=s, bottom=s)


# ---------------------------------------------------------------------------
# Google Sheets formula set  (for CSV)
# ---------------------------------------------------------------------------
def _gs_formulas(row: int) -> dict:
    r = row
    return {
        "SellDate":         "=TODAY()",
        "Sell_Price":       f'=GOOGLEFINANCE(CONCAT("NSE:",A{r}),"price")',
        "Profit_Loss":      f"=G{r}-F{r}",
        "Actual_Gain_Loss": f"=G{r}-F{r}",
        "Days":             f"=IF(E{r}<>D{r},E{r}-D{r},0)",
        "Daily_Gain%":      f'=GOOGLEFINANCE(CONCAT("NSE:",A{r}),"changepct")/100',
        "AXirr":            f'=IFERROR(XIRR({{-F{r},G{r}}},{{D{r},E{r}}}),"N/A")',
        "SL_Hit":           f"=IF(G{r}<=F{r}*(1-M{r}),1,0)",
    }


# ---------------------------------------------------------------------------
# Excel formula set  (for XLSX — uses actual prices, Excel-compatible formulas)
# ---------------------------------------------------------------------------
def _xl_formulas(row: int) -> dict:
    r = row
    return {
        "SellDate":         "=TODAY()",
        "Profit_Loss":      f"=G{r}-F{r}",
        "Actual_Gain_Loss": f"=G{r}-F{r}",
        "Days":             f"=IF(E{r}<>D{r},E{r}-D{r},0)",
        "Daily_Gain%":      f"=IF(G{r}<>0,(G{r}-F{r})/F{r},0)",
        "AXirr":            f'=IFERROR(XIRR({{-F{r},G{r}}},{{D{r},E{r}}}),"N/A")',
        "SL_Hit":           f"=IF(G{r}<=F{r}*(1-M{r}),1,0)",
    }


# ---------------------------------------------------------------------------
# CSV (Google Sheets)
# ---------------------------------------------------------------------------
def _update_csv(all_rows: list[dict], new_rows: list[dict]):
    _DIR.mkdir(parents=True, exist_ok=True)
    with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=HEADERS)
        writer.writeheader()
        writer.writerows(all_rows)
    print(f"INFO  :: CSV  updated → {CSV_PATH}  (+{len(new_rows)} new, {len(all_rows)} total)")


# ---------------------------------------------------------------------------
# XLSX (Excel)
# ---------------------------------------------------------------------------
def _init_xlsx() -> Workbook:
    wb = Workbook()
    ws = wb.active
    ws.title = "Holdings"

    hdr_fill = PatternFill("solid", fgColor="1F4E79")
    for col_name, col_idx in COLS.items():
        c = ws.cell(row=1, column=col_idx, value=col_name)
        c.font      = Font(bold=True, color="FFFFFF")
        c.fill      = hdr_fill
        c.alignment = Alignment(horizontal="center")
        c.border    = _border()

    widths = [14, 6, 5, 14, 14, 11, 11, 12, 16, 7, 12, 10, 6, 8]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    return wb


def _style_xl_row(ws, row: int, flag: str):
    fill = PatternFill("solid", fgColor="E2EFDA" if flag == "ST73" else "DDEBF7")
    for col_idx in range(1, len(COLS) + 1):
        c = ws.cell(row=row, column=col_idx)
        c.border = _border()
        c.fill   = fill
    for col in ("BuyDate", "SellDate"):
        ws.cell(row=row, column=COLS[col]).number_format = "DD-MMM-YYYY"
    for col in ("Buy_Price", "Sell_Price", "Profit_Loss", "Actual_Gain_Loss"):
        ws.cell(row=row, column=COLS[col]).number_format = "#,##0.00"
    for col in ("Daily_Gain%", "AXirr"):
        ws.cell(row=row, column=COLS[col]).number_format = "0.00%"
    ws.cell(row=row, column=COLS["SL"]).number_format = "0%"


def _update_xlsx(all_rows: list[dict], new_rows: list[dict], refreshed: dict[str, float]):
    _DIR.mkdir(parents=True, exist_ok=True)

    if XLSX_PATH.exists():
        wb = openpyxl.load_workbook(str(XLSX_PATH))
        ws = wb["Holdings"]
    else:
        wb = _init_xlsx()
        ws = wb["Holdings"]

    # Refresh Sell_Price + Daily_Gain% for existing tickers
    for r in range(DATA_ROW, ws.max_row + 1):
        name = ws.cell(row=r, column=COLS["StockName"]).value
        if name and str(name) in refreshed:
            ws.cell(row=r, column=COLS["Sell_Price"]).value  = refreshed[str(name)]["sell_price"]
            ws.cell(row=r, column=COLS["Daily_Gain%"]).value = _xl_formulas(r)["Daily_Gain%"]

    # Append new rows
    for row_dict in new_rows:
        r   = ws.max_row + 1 if ws.max_row >= DATA_ROW else DATA_ROW
        f   = _xl_formulas(r)
        flag = row_dict["Flag"]

        ws.cell(row=r, column=COLS["StockName"]).value        = row_dict["StockName"]
        ws.cell(row=r, column=COLS["Flag"]).value             = flag
        ws.cell(row=r, column=COLS["Cap"]).value              = row_dict["Cap"]
        ws.cell(row=r, column=COLS["BuyDate"]).value          = row_dict["BuyDate"]
        ws.cell(row=r, column=COLS["SellDate"]).value         = f["SellDate"]
        ws.cell(row=r, column=COLS["Buy_Price"]).value        = float(row_dict["Buy_Price"])
        ws.cell(row=r, column=COLS["Sell_Price"]).value       = float(row_dict["Buy_Price"])  # day-0
        ws.cell(row=r, column=COLS["Profit_Loss"]).value      = f["Profit_Loss"]
        ws.cell(row=r, column=COLS["Actual_Gain_Loss"]).value = f["Actual_Gain_Loss"]
        ws.cell(row=r, column=COLS["Days"]).value             = f["Days"]
        ws.cell(row=r, column=COLS["Daily_Gain%"]).value      = f["Daily_Gain%"]
        ws.cell(row=r, column=COLS["AXirr"]).value            = f["AXirr"]
        ws.cell(row=r, column=COLS["SL"]).value               = 0.15 if flag == "ST73" else 0.10
        ws.cell(row=r, column=COLS["SL_Hit"]).value           = f["SL_Hit"]

        _style_xl_row(ws, r, flag)

    wb.save(str(XLSX_PATH))
    print(f"INFO  :: XLSX updated → {XLSX_PATH}  (+{len(new_rows)} new, {len(all_rows)} total)")


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def update_holdings(signals: list[dict], run_date: str):
    _DIR.mkdir(parents=True, exist_ok=True)

    # Load existing CSV rows
    existing_rows: list[dict] = []
    existing_tickers: set[str] = set()
    if CSV_PATH.exists():
        with open(CSV_PATH, newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                existing_rows.append(row)
                existing_tickers.add(row["StockName"])

    next_sheet_row = len(existing_rows) + 2   # header = row 1
    new_rows: list[dict] = []
    refreshed: dict[str, dict] = {}

    for sig in signals:
        ticker  = sig["ticker"]
        flag    = "ST73" if sig.get("st73_signal") == 1 else "ST72"
        cap     = sig.get("cap_category", "0")
        buy_px  = sig["close_price"]
        sl_pct  = "15%" if flag == "ST73" else "10%"

        if ticker in existing_tickers:
            # Pass current price to xlsx refresh
            refreshed[ticker] = {"sell_price": buy_px}
            continue

        gs = _gs_formulas(next_sheet_row)
        new_rows.append({
            "StockName":        ticker,
            "Flag":             flag,
            "Cap":              cap,
            "BuyDate":          _excel_date(run_date),
            "SellDate":         gs["SellDate"],
            "Buy_Price":        buy_px,
            "Sell_Price":       gs["Sell_Price"],
            "Profit_Loss":      gs["Profit_Loss"],
            "Actual_Gain_Loss": gs["Actual_Gain_Loss"],
            "Days":             gs["Days"],
            "Daily_Gain%":      gs["Daily_Gain%"],
            "AXirr":            gs["AXirr"],
            "SL":               sl_pct,
            "SL_Hit":           gs["SL_Hit"],
        })
        existing_tickers.add(ticker)
        next_sheet_row += 1

    all_rows = existing_rows + new_rows

    if not new_rows and not refreshed:
        print("INFO  :: Holdings unchanged — no new signals today")
        return

    _update_csv(all_rows, new_rows)
    _update_xlsx(all_rows, new_rows, refreshed)
