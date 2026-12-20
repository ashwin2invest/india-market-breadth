from datetime import datetime, timedelta, timezone
import json
import os
import re
import time
from google import genai
from google.genai import types
import gspread
import requests
from time_utils import IST, format_run_timestamp

TAB_NAME = "IND-Gap-EP-MOM"
CACHE_TAB_NAME = "_Funds_Cache"
CACHE_TTL_DAYS = 15
HEADERS_ROW = ["Symbol", "Scans", "Volume", "Funds", "Run Time (IST / CET)", "Date"]


def parse_date_flex(text):
  """Parse YYYY-MM-DD or DD/MM/YYYY into a date object, or return None."""
  s = (text or "").strip()
  for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
    try:
      return datetime.strptime(s, fmt).date()
    except ValueError:
      continue
  return None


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


def get_or_create_cache_sheet(spreadsheet):
  """Get or create hidden _Funds_Cache sheet for 30-day quarterly fund count caching."""
  try:
    return spreadsheet.worksheet(CACHE_TAB_NAME)
  except getattr(gspread, "WorksheetNotFound", Exception):
    spreadsheet.batch_update({
        "requests": [{
            "addSheet": {
                "properties": {"title": CACHE_TAB_NAME, "hidden": True}
            }
        }]
    })
    cache_sheet = spreadsheet.worksheet(CACHE_TAB_NAME)
    cache_sheet.update(
        range_name="A1:C1",
        values=[["Symbol", "Funds", "Updated Date"]],
        value_input_option="USER_ENTERED",
    )
    return cache_sheet


def load_funds_cache(cache_sheet, today_date):
  """Load {symbol: funds_int} for entries verified within CACHE_TTL_DAYS."""
  rows = cache_sheet.get_all_values()
  cache = {}
  for row in rows[1:]:
    if len(row) < 3:
      continue
    sym = row[0].strip()
    updated = parse_date_flex(row[2])
    if not sym or updated is None:
      continue
    if (today_date - updated).days >= CACHE_TTL_DAYS:
      continue
    try:
      cache[sym] = int(row[1].strip())
    except ValueError:
      continue
  return cache


def save_funds_cache(cache_sheet, all_entries):
  """Persist updated {symbol: (funds_int, date_str)} entries to _Funds_Cache."""
  rows = [["Symbol", "Funds", "Updated Date"]]
  for sym in sorted(all_entries):
    funds_val, date_str = all_entries[sym]
    rows.append([sym, funds_val, date_str])
  cache_sheet.batch_clear([f"A1:C{max(len(rows) + 20, 200)}"])
  cache_sheet.update(
      range_name=f"A1:C{len(rows)}",
      values=rows,
      value_input_option="USER_ENTERED",
  )


def fetch_funds_count_gemini(ai_client, symbol):
  """Query Gemini with Google Search grounding for Total MF + FII/FPI count as compact JSON."""
  prompt = (
      f"For Indian NSE stock {symbol}, find the latest quarterly shareholding "
      "count of Mutual Fund (MF) schemes and FII/FPI investors. "
      'Reply ONLY with compact JSON: {"mf": <int>, "fii": <int>, "total": <int>} '
      "where total = mf + fii."
  )
  try:
    response = ai_client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0.0,
            max_output_tokens=128,
        ),
    )
    raw = (response.text or "").strip()
    match = re.search(r"\{.*?\}", raw, re.S)
    if not match:
      return None
    data = json.loads(match.group(0))
    if "total" in data and data["total"] is not None:
      return int(data["total"])
    if "mf" in data and "fii" in data:
      return int(data["mf"]) + int(data["fii"])
  except Exception:
    return None
  return None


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

  cache_sheet = get_or_create_cache_sheet(spreadsheet)
  fresh_cache = load_funds_cache(cache_sheet, today_date)

  # Preserve all valid cache entries so unreferenced symbols aren't lost on update
  raw_cache_rows = cache_sheet.get_all_values()
  all_cache_entries = {}
  for r in raw_cache_rows[1:]:
    if len(r) >= 3 and r[0].strip():
      try:
        all_cache_entries[r[0].strip()] = (int(r[1].strip()), r[2].strip())
      except ValueError:
        continue

  ai_client = None
  cache_dirty = False
  new_rows = []

  for sym, scans_label in common_matches:
    if sym in fresh_cache:
      funds_val = fresh_cache[sym]
    else:
      if ai_client is None:
        ai_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
      funds_val = fetch_funds_count_gemini(ai_client, sym)
      if funds_val is not None:
        all_cache_entries[sym] = (funds_val, today_iso)
        cache_dirty = True
      else:
        funds_val = "N/A"
      time.sleep(3)

    new_rows.append(
        [sym, scans_label, volumes.get(sym, 0), funds_val, run_ts, today_iso]
    )

  if cache_dirty:
    save_funds_cache(cache_sheet, all_cache_entries)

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
