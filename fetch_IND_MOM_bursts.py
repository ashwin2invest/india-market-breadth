from datetime import datetime, timedelta, timezone
import json
import os
import time
from google import genai
from google.genai import types
import gspread
from gspread.utils import rowcol_to_a1
import requests
from time_utils import format_run_timestamp

TAB_NAME = "IND-MOM-Bursts"
COLS_PER_DAY = 3
MAX_SCAN_ROWS = 50
MAX_DATA_ROWS = MAX_SCAN_ROWS + 2  # Row 1 Date + Row 2 Subheaders + up to 50 stocks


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
  header = all_values[0]
  blocks = []
  for idx, val in enumerate(header):
    d = parse_dmy_date(val)
    if d is not None:
      blocks.append({
          "start_col": idx,
          "width": COLS_PER_DAY,
          "date": d,
          "date_str": val.strip(),
      })
  return blocks


def fetch_mom_bursts():
  """Query TradingView India Scanner for 10%-20% 1W momentum bursts."""
  # Filters: NSE, Price > 15 INR, Mkt cap >= 20B INR, Perf 1W in (10%, 20%),
  # Price*Vol 1M > 100M INR, Avg Vol 30D > 100K
  tv_url = "https://scanner.tradingview.com/india/scan"
  headers = {"User-Agent": "Mozilla/5.0"}
  payload = {
      "filter": [
          {"left": "exchange", "operation": "equal", "right": "NSE"},
          {"left": "close", "operation": "greater", "right": 15},
          {
              "left": "market_cap_basic",
              "operation": "egreater",
              "right": 20_000_000_000,
          },
          {"left": "Perf.W", "operation": "greater", "right": 10},
          {"left": "Perf.W", "operation": "less", "right": 20},
          {"left": "Value.Traded|1M", "operation": "greater", "right": 100_000_000},
          {
              "left": "average_volume_30d_calc",
              "operation": "greater",
              "right": 100_000,
          },
      ],
      "options": {"lang": "en"},
      "symbols": {"query": {"types": []}, "tickers": []},
      "columns": ["name", "description", "industry", "Perf.W", "Value.Traded"],
      "sort": {"sortBy": "Perf.W", "sortOrder": "desc"},
      "range": [0, MAX_SCAN_ROWS],
  }

  resp = requests.post(tv_url, json=payload, headers=headers, timeout=20)
  resp.raise_for_status()
  items = resp.json().get("data", [])

  results = []
  for item in items:
    d = item.get("d", [])
    if not d or not d[0]:
      continue
    results.append({
        "symbol": str(d[0]).strip(),
        "company_name": (d[1] or d[0]).strip(),
        "industry": (d[2] or "N/A").strip(),
        "perf_1w": round(d[3], 2) if d[3] is not None else 0.0,
    })
  results.sort(key=lambda item: (item["industry"].lower(), item["symbol"]))
  return results


def research_catalyst(ai_client, symbol, company_name, perf_1w, today_str):
  """Use Gemini with Google Search grounding to summarize the main move catalyst."""
  prompt = (
      f"Identify the main catalyst behind Indian NSE stock {symbol} "
      f"({company_name}) gaining {perf_1w:.2f}% over the past week around "
      f"{today_str}. Write ONLY a single concise plain-prose summary strictly "
      "under 100 words (ideally 40 to 70 words; shorter is better) stating the "
      "primary catalyst and key figures if any. Do NOT include headings, "
      "bullet points, titles, or labels."
  )
  try:
    response = ai_client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0.3,
        ),
    )
    return response.text.strip()
  except Exception as exc:
    return f"Catalyst lookup failed: {exc}"


def get_cached_catalysts(all_values, target_col):
  """Read any already-researched catalysts from today's block to avoid duplicate API calls."""
  cached = {}
  for row in all_values[2:MAX_DATA_ROWS]:
    if target_col + 2 < len(row):
      sym = row[target_col].strip()
      cat = row[target_col + 2].strip()
      if sym and cat and not cat.startswith("Catalyst lookup failed:"):
        cached[sym] = cat
  return cached


def upsert_today_block(spreadsheet, sheet, all_values, blocks, today_str, rows_data):
  """Write today's 3-column block (Date row 1, Symbol|Industry|Catalyst row 2, values row 3+)."""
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
      ["Symbol", "Industry", "Catalyst"],
  ] + rows_data
  end_row = len(grid_values)
  sheet.update(
      range_name=f"{c1}1:{c3}{end_row}",
      values=grid_values,
      value_input_option="USER_ENTERED",
  )

  # Format Row 1-2 bold, Catalyst column wrapped/top-aligned and widened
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
      f"Logged {len(rows_data)} IND-MOM-Bursts symbols into "
      f"columns {c1}:{c3} ({today_str})."
  )


def prune_after_third_week(spreadsheet, sheet, blocks, today_date):
  """Maintain 2 weeks: after Friday's entry of Week 3 (or if 4+ weeks exist), drop Week 1."""
  all_weeks = sorted({week_key(b["date"]) for b in blocks})
  if len(all_weeks) < 3:
    return False

  # Keep 3 weeks Mon-Thu of Week 3; once Friday's entry of Week 3 is logged, keep 2 weeks.
  # If a 4th week starts (e.g. Friday was a holiday), also cap at 3 weeks on Mon-Thu / 2 on Fri.
  keep_count = 2 if today_date.weekday() >= 4 else 3
  if len(all_weeks) <= keep_count:
    return False

  keep_weeks = set(all_weeks[-keep_count:])
  cols_to_delete = set()
  for b in blocks:
    if week_key(b["date"]) not in keep_weeks:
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
  print(f"Pruned {len(cols_to_delete)} column(s) from oldest week in {TAB_NAME}.")
  return True


def main():
  creds_dict = json.loads(os.environ["GCP_CREDENTIALS"])
  gc = gspread.service_account_from_dict(creds_dict)
  spreadsheet = gc.open_by_key(os.environ["GSHEET_ID"])

  try:
    sheet = spreadsheet.worksheet(TAB_NAME)
  except gspread.WorksheetNotFound:
    sheet = spreadsheet.add_worksheet(title=TAB_NAME, rows=200, cols=45)

  ai_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

  ist = timezone(timedelta(hours=5, minutes=30))
  today_date = datetime.now(ist).date()
  today_str = today_date.strftime("%d/%m/%Y")

  scan_items = fetch_mom_bursts()
  all_values = sheet.get_all_values()
  blocks = parse_existing_blocks(all_values)

  existing_today = next(
      (b for b in blocks if b["date_str"] == today_str), None
  )
  cached_catalysts = (
      get_cached_catalysts(all_values, existing_today["start_col"])
      if existing_today is not None
      else {}
  )

  rows_data = []
  for item in scan_items:
    sym = item["symbol"]
    catalyst = cached_catalysts.get(sym)
    if not catalyst:
      catalyst = research_catalyst(
          ai_client, sym, item["company_name"], item["perf_1w"], today_str
      )
      time.sleep(5)
    rows_data.append([sym, item["industry"], catalyst])

  upsert_today_block(spreadsheet, sheet, all_values, blocks, today_str, rows_data)

  # Re-read headers after today's entry so Week 3 Friday pruning runs right after entry
  updated_blocks = parse_existing_blocks(sheet.get_all_values())
  prune_after_third_week(spreadsheet, sheet, updated_blocks, today_date)


if __name__ == "__main__":
  main()
