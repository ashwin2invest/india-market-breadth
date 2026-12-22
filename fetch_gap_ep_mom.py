from datetime import datetime
import json
import os
import gspread
import requests
from funds_helper import (
    CACHE_TTL_DAYS,
    parse_date_flex,
    resolve_funds_map,
)
from time_utils import IST, format_run_timestamp

TAB_NAME = "IND-Gap-EP-MOM"
HEADERS_ROW = ["Symbol", "Scans", "Volume", "Funds", "Run Time (IST / CET)", "Date"]


def week_key(d):
  """Return (iso_year, iso_week) for a date."""
  iso = d.isocalendar()
  return (iso[0], iso[1])


def _get_sheet_rows(spreadsheet, tab_name):
  """Return all values from tab_name, or [] if the worksheet is missing."""
  try:
    return spreadsheet.worksheet(tab_name).get_all_values()
  except getattr(gspread, "WorksheetNotFound", Exception):
    return []


def get_today_symbols_from_column_tab(
    spreadsheet, tab_name, target_date_str, data_start_row, data_end_row
):
  """Extract symbols from today's date-headed column in a horizontal tab."""
  rows = _get_sheet_rows(spreadsheet, tab_name)
  if not rows:
    return set()

  header = rows[0]
  matching_cols = [
      idx for idx, val in enumerate(header) if val.strip() == target_date_str
  ]
  symbols = set()
  for col_idx in matching_cols:
    for row in rows[data_start_row:data_end_row]:
      if col_idx < len(row):
        sym = row[col_idx].strip()
        if sym:
          symbols.add(sym)
  return symbols


def get_today_gappers_symbols(spreadsheet, today_date):
  """Extract symbols logged for today_date in IND-Gappers (Col A=Date, Col B=Symbol)."""
  rows = _get_sheet_rows(spreadsheet, "IND-Gappers")
  if not rows:
    return set()

  start_idx = (
      1 if rows and len(rows[0]) >= 2 and rows[0][0].strip().lower() == "date" else 0
  )
  symbols = set()
  for row in rows[start_idx:]:
    if len(row) < 2:
      continue
    row_date = parse_date_flex(row[0])
    sym = row[1].strip()
    if row_date == today_date and sym:
      symbols.add(sym)
  return symbols


def get_common_today_symbols(spreadsheet, today_date):
  """Return [(symbol, scans_label), ...] present today in at least 2 of 3 tabs."""
  ep_syms = get_today_symbols_from_column_tab(
      spreadsheet, "IND-EP-2B", today_date.strftime("%Y-%m-%d"), 1, 102
  )
  gapper_syms = get_today_gappers_symbols(spreadsheet, today_date)
  mom_syms = get_today_symbols_from_column_tab(
      spreadsheet, "IND-MOM-Bursts", today_date.strftime("%d/%m/%Y"), 2, 53
  )

  matches = []
  for sym in ep_syms | gapper_syms | mom_syms:
    tags = []
    if sym in gapper_syms:
      tags.append("GAP")
    if sym in ep_syms:
      tags.append("EP")
    if sym in mom_syms:
      tags.append("MOM")
    if len(tags) >= 2:
      matches.append((len(tags), sym, "+".join(tags)))

  matches.sort(key=lambda item: (-item[0], item[1]))
  return [(sym, label) for _, sym, label in matches]


def fetch_batch_volumes(symbols):
  """Fetch latest TradingView NSE volume for all symbols in a single API call."""
  if not symbols:
    return {}
  tv_url = "https://scanner.tradingview.com/india/scan"
  headers = {"User-Agent": "Mozilla/5.0"}
  payload = {
      "symbols": {"tickers": [f"NSE:{sym}" for sym in symbols]},
      "columns": ["name", "volume"],
  }
  resp = requests.post(tv_url, json=payload, headers=headers, timeout=20)
  resp.raise_for_status()

  volumes = {}
  for item in resp.json().get("data", []):
    d = item.get("d", [])
    if d and d[0]:
      volumes[str(d[0]).strip()] = int(d[1]) if d[1] is not None else 0
  return volumes


def resolve_target_date(raw_target_date=None):
  """Return (target_date, is_manual_override) using IST today if blank."""
  raw = (raw_target_date or "").strip()
  if not raw:
    return datetime.now(IST).date(), False
  parsed = parse_date_flex(raw)
  if parsed is None:
    raise ValueError(
        f"Invalid TARGET_DATE '{raw}'. Use YYYY-MM-DD or DD/MM/YYYY."
    )
  return parsed, True


def upsert_current_week_rows(
    spreadsheet, sheet, today_date, new_rows, prune_older_weeks=True
):
  """Keep current ISO week's rows (unless manual date override), replacing today."""
  today_iso = today_date.strftime("%Y-%m-%d")
  current_wk = week_key(today_date)

  existing = sheet.get_all_values()
  kept_rows = []
  for row in existing[1:]:
    if len(row) < 6:
      continue
    row_date = parse_date_flex(row[5])
    if row_date is None:
      continue
    if row_date == today_date:
      continue  # Replace today's entries with latest run
    if prune_older_weeks and week_key(row_date) != current_wk:
      continue  # Remove data from older weeks
    kept_rows.append(row[:6])

  final_rows = kept_rows + new_rows
  grid_values = [HEADERS_ROW] + final_rows

  clear_end = max(len(existing) + 20, len(grid_values) + 20, 100)
  if clear_end > sheet.row_count:
    sheet.add_rows(clear_end - sheet.row_count)
  if sheet.col_count < len(HEADERS_ROW):
    sheet.add_cols(len(HEADERS_ROW) - sheet.col_count)

  sheet.batch_clear([f"A1:F{clear_end}"])
  sheet.update(
      range_name=f"A1:F{len(grid_values)}",
      values=grid_values,
      value_input_option="USER_ENTERED",
  )

  spreadsheet.batch_update({
      "requests": [{
          "repeatCell": {
              "range": {
                  "sheetId": sheet.id,
                  "startRowIndex": 0,
                  "endRowIndex": 1,
                  "startColumnIndex": 0,
                  "endColumnIndex": 6,
              },
              "cell": {"userEnteredFormat": {"textFormat": {"bold": True}}},
              "fields": "userEnteredFormat.textFormat.bold",
          }
      }]
  })


def main():
  creds_dict = json.loads(os.environ["GCP_CREDENTIALS"])
  gc = gspread.service_account_from_dict(creds_dict)
  spreadsheet = gc.open_by_key(os.environ["GSHEET_ID"])

  try:
    sheet = spreadsheet.worksheet(TAB_NAME)
  except getattr(gspread, "WorksheetNotFound", Exception):
    sheet = spreadsheet.add_worksheet(title=TAB_NAME, rows=200, cols=8)

  today_date, is_override = resolve_target_date(os.environ.get("TARGET_DATE"))
  today_iso = today_date.strftime("%Y-%m-%d")
  run_ts = format_run_timestamp()

  common_matches = get_common_today_symbols(spreadsheet, today_date)
  symbols_only = [sym for sym, _ in common_matches]
  volumes = fetch_batch_volumes(symbols_only)
  funds_map, _ = resolve_funds_map(spreadsheet, symbols_only, today_date)

  new_rows = [
      [
          sym,
          scans_label,
          volumes.get(sym, 0),
          funds_map.get(sym, "N/A"),
          run_ts,
          today_iso,
      ]
      for sym, scans_label in common_matches
  ]

  upsert_current_week_rows(
      spreadsheet,
      sheet,
      today_date,
      new_rows,
      prune_older_weeks=not is_override,
  )
  print(
      f"Logged {len(new_rows)} 2+ scan symbol(s) for {today_iso} in {TAB_NAME} "
      f"(symbols={common_matches})."
  )


if __name__ == "__main__":
  main()
