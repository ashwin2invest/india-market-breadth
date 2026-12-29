from datetime import datetime
import json
import os
import time
from google import genai
from google.genai import types
import gspread
from gspread.utils import rowcol_to_a1
import requests
from funds_helper import resolve_funds_map
from time_utils import IST, format_run_timestamp

TAB_NAME = "IND-RevBullish"
COLS_PER_DAY = 3
MAX_SCAN_ROWS = 250
MAX_DATA_ROWS = 120  # Row 1 Date + Row 2 Subheaders + matching rows
MIN_DOLLAR_VOL_90D = 100_000_000
MIN_FUNDS_FOR_CATALYST = 70


def parse_dmy_date(text):
  """Parse DD/MM/YYYY date string into a date object, or return None."""
  try:
    return datetime.strptime(text.strip(), "%d/%m/%Y").date()
  except (ValueError, AttributeError):
    return None


def week_key(d):
  """Return (iso_year, iso_week) for a date."""
  iso = d.isocalendar()
  return (iso[0], iso[1])


def col_letter(col_idx_0):
  """Convert 0-based column index to A1 column letter."""
  return rowcol_to_a1(1, col_idx_0 + 1)[:-1]


def parse_existing_blocks(all_values):
  """Identify existing 3-column date blocks from Row 1 DD/MM/YYYY headers."""
  if not all_values:
    return []
  blocks = []
  for idx, val in enumerate(all_values[0]):
    d = parse_dmy_date(val)
    if d is not None:
      blocks.append({
          "start_col": idx,
          "width": COLS_PER_DAY,
          "date": d,
          "date_str": val.strip(),
      })
  return blocks


def fetch_rev_bullish_items():
  """Query TradingView India Scanner for bullish pullback setup candidates."""
  # Criteria: NSE, Price > 20 INR, ADR >= 2%, Perf 1W -20% to -4.5%,
  # Chg from open -1% to 1%, Mkt cap >= 10B INR, Price * avg vol 90D > 100M INR
  tv_url = "https://scanner.tradingview.com/india/scan"
  headers = {"User-Agent": "Mozilla/5.0"}
  payload = {
      "filter": [
          {"left": "exchange", "operation": "equal", "right": "NSE"},
          {"left": "close", "operation": "greater", "right": 20},
          {"left": "ADRP", "operation": "egreater", "right": 2},
          {"left": "Perf.W", "operation": "in_range", "right": [-20, -4.5]},
          {
              "left": "change_from_open",
              "operation": "in_range",
              "right": [-1, 1],
          },
          {
              "left": "market_cap_basic",
              "operation": "egreater",
              "right": 10_000_000_000,
          },
      ],
      "options": {"lang": "en"},
      "symbols": {"query": {"types": []}, "tickers": []},
      "columns": [
          "name",
          "description",
          "close",
          "average_volume_90d_calc",
          "Perf.W",
      ],
      "sort": {"sortBy": "market_cap_basic", "sortOrder": "desc"},
      "range": [0, MAX_SCAN_ROWS],
  }

  resp = requests.post(tv_url, json=payload, headers=headers, timeout=20)
  resp.raise_for_status()
  items = resp.json().get("data", [])

  results = []
  for item in items:
    d = item.get("d", [])
    if len(d) < 5 or not d[0]:
      continue
    close_price = d[2]
    avg_vol_90d = d[3]
    if close_price is None or avg_vol_90d is None:
      continue
    if close_price * avg_vol_90d <= MIN_DOLLAR_VOL_90D:
      continue
    results.append({
        "symbol": str(d[0]).strip(),
        "company_name": (d[1] or d[0]).strip(),
        "perf_1w": round(d[4], 2) if d[4] is not None else 0.0,
    })
  return results


def research_pullback_catalyst(ai_client, item, today_str):
  """Summarize pullback/down-move catalyst in <= 50-70 words using Gemini Search."""
  symbol = item["symbol"]
  company_name = item["company_name"]
  perf_1w = item["perf_1w"]
  prompt = (
      f"Identify why Indian NSE stock {symbol} ({company_name}) pulled back "
      f"{perf_1w:.2f}% over the past week around {today_str}. Write ONLY 1 to 2 "
      "ultra-concise plain-prose sentences (strictly 35 to 60 words max; "
      "shorter is better, never over 70 words) highlighting the main negative "
      "catalyst or profit-booking driver. No headings, bullets, or labels."
  )
  try:
    response = ai_client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0.2,
            max_output_tokens=130,
        ),
    )
    return (response.text or "").strip() or "No catalyst summary returned."
  except Exception as exc:
    return f"Catalyst lookup failed: {exc}"


def get_cached_catalysts(all_values, target_col):
  """Reuse valid same-day pullback catalysts on re-runs to save tokens."""
  cached = {}
  for row in all_values[2:MAX_DATA_ROWS]:
    if target_col + 2 < len(row):
      sym = row[target_col].strip()
      cat = row[target_col + 2].strip()
      if sym and cat and not cat.startswith("Catalyst lookup failed:"):
        cached[sym] = cat
  return cached


def prune_previous_weeks(spreadsheet, sheet, blocks, today_date):
  """Keep only current ISO week's columns; remove previous weeks as soon as a new week starts."""
  current_wk = week_key(today_date)
  cols_to_delete = set()
  for b in blocks:
    if week_key(b["date"]) != current_wk:
      for c in range(b["start_col"], b["start_col"] + b["width"]):
        cols_to_delete.add(c)

  if not cols_to_delete:
    return False

  sorted_cols = sorted(cols_to_delete, reverse=True)
  requests_list = []
  range_end = sorted_cols[0] + 1
  range_start = sorted_cols[0]

  for col_idx in sorted_cols[1:]:
    if col_idx == range_start - 1:
      range_start = col_idx
    else:
      requests_list.append({
          "deleteDimension": {
              "range": {
                  "sheetId": sheet.id,
                  "dimension": "COLUMNS",
                  "startIndex": range_start,
                  "endIndex": range_end,
              }
          }
      })
      range_end = col_idx + 1
      range_start = col_idx

  requests_list.append({
      "deleteDimension": {
          "range": {
              "sheetId": sheet.id,
              "dimension": "COLUMNS",
              "startIndex": range_start,
              "endIndex": range_end,
          }
      }
  })
  spreadsheet.batch_update({"requests": requests_list})
  print(f"Pruned {len(cols_to_delete)} previous-week column(s) in {TAB_NAME}.")
  return True


def upsert_today_block(spreadsheet, sheet, blocks, today_str, rows_data):
  """Write today's 3-column block (Row 1=DD/MM/YYYY + Time, Row 2=Symbol|Funds|Catalyst)."""
  existing_today = next(
      (b for b in blocks if b["date_str"] == today_str), None
  )
  if existing_today is not None:
    target_col = existing_today["start_col"]
  elif blocks:
    last_block = max(blocks, key=lambda b: b["start_col"])
    target_col = last_block["start_col"] + last_block["width"]
  else:
    target_col = 0

  if target_col + COLS_PER_DAY > sheet.col_count:
    sheet.add_cols(target_col + COLS_PER_DAY - sheet.col_count + 6)
  if sheet.row_count < MAX_DATA_ROWS:
    sheet.add_rows(MAX_DATA_ROWS - sheet.row_count)

  c1 = col_letter(target_col)
  c3 = col_letter(target_col + 2)
  sheet.batch_clear([f"{c1}1:{c3}{MAX_DATA_ROWS}"])

  grid_values = [
      [today_str, format_run_timestamp(), ""],
      ["Symbol", "Funds", "Catalyst"],
  ] + rows_data
  end_row = len(grid_values)
  sheet.update(
      range_name=f"{c1}1:{c3}{end_row}",
      values=grid_values,
      value_input_option="USER_ENTERED",
  )

  requests_list = [
      {
          "repeatCell": {
              "range": {
                  "sheetId": sheet.id,
                  "startRowIndex": 0,
                  "endRowIndex": 2,
                  "startColumnIndex": target_col,
                  "endColumnIndex": target_col + COLS_PER_DAY,
              },
              "cell": {
                  "userEnteredFormat": {
                      "textFormat": {"bold": True},
                      "wrapStrategy": "WRAP",
                  }
              },
              "fields": "userEnteredFormat(textFormat.bold,wrapStrategy)",
          }
      },
      {
          "repeatCell": {
              "range": {
                  "sheetId": sheet.id,
                  "startRowIndex": 2,
                  "endRowIndex": max(end_row, 3),
                  "startColumnIndex": target_col,
                  "endColumnIndex": target_col + COLS_PER_DAY,
              },
              "cell": {
                  "userEnteredFormat": {
                      "wrapStrategy": "WRAP",
                      "verticalAlignment": "BOTTOM",
                  }
              },
              "fields": "userEnteredFormat(wrapStrategy,verticalAlignment)",
          }
      },
      {
          "updateDimensionProperties": {
              "range": {
                  "sheetId": sheet.id,
                  "dimension": "COLUMNS",
                  "startIndex": target_col + 2,
                  "endIndex": target_col + 3,
              },
              "properties": {"pixelSize": 420},
              "fields": "pixelSize",
          }
      },
  ]
  spreadsheet.batch_update({"requests": requests_list})
  print(
      f"Logged {len(rows_data)} {TAB_NAME} symbols into "
      f"columns {c1}:{c3} ({today_str})."
  )


def sort_rows_by_funds_desc(rows_data):
  """Sort rows by Funds count descending (numeric N/A last), then Symbol A-Z."""
  return sorted(
      rows_data,
      key=lambda r: (-(r[1] if isinstance(r[1], int) else -1), r[0]),
  )


def build_rows_data(
    scan_items, funds_map, cached_catalysts, today_str, ai_client=None
):
  """Assemble [Symbol, Funds, Catalyst] rows, fetching catalysts only if Funds > threshold."""
  rows_data = []
  for item in scan_items:
    sym = item["symbol"]
    funds_val = funds_map.get(sym, "N/A")
    if isinstance(funds_val, int) and funds_val > MIN_FUNDS_FOR_CATALYST:
      catalyst = cached_catalysts.get(sym)
      if not catalyst:
        if ai_client is None:
          ai_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
        catalyst = research_pullback_catalyst(ai_client, item, today_str)
        time.sleep(2)
    else:
      catalyst = ""
    rows_data.append([sym, funds_val, catalyst])
  return rows_data


def main():
  creds_dict = json.loads(os.environ["GCP_CREDENTIALS"])
  gc = gspread.service_account_from_dict(creds_dict)
  spreadsheet = gc.open_by_key(os.environ["GSHEET_ID"])

  try:
    sheet = spreadsheet.worksheet(TAB_NAME)
  except getattr(gspread, "WorksheetNotFound", Exception):
    sheet = spreadsheet.add_worksheet(title=TAB_NAME, rows=200, cols=20)

  today_date = datetime.now(IST).date()
  today_str = today_date.strftime("%d/%m/%Y")

  all_values = sheet.get_all_values()
  blocks = parse_existing_blocks(all_values)

  # Remove previous week's data immediately upon entering a new week
  if prune_previous_weeks(spreadsheet, sheet, blocks, today_date):
    all_values = sheet.get_all_values()
    blocks = parse_existing_blocks(all_values)

  scan_items = fetch_rev_bullish_items()
  symbols = [item["symbol"] for item in scan_items]

  existing_today = next(
      (b for b in blocks if b["date_str"] == today_str), None
  )
  cached_catalysts = (
      get_cached_catalysts(all_values, existing_today["start_col"])
      if existing_today is not None
      else {}
  )

  # Reuse 15-day _Funds_Cache + ai_client across funds & catalyst lookups
  funds_map, ai_client = resolve_funds_map(spreadsheet, symbols, today_date)

  rows_data = build_rows_data(
      scan_items, funds_map, cached_catalysts, today_str, ai_client=ai_client
  )
  rows_data = sort_rows_by_funds_desc(rows_data)
  upsert_today_block(spreadsheet, sheet, blocks, today_str, rows_data)


if __name__ == "__main__":
  main()
