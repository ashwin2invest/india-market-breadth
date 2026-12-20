from datetime import datetime, timedelta, timezone
import json
import os
import time
from google import genai
from google.genai import types
import gspread
import requests
from time_utils import format_run_timestamp

TAB_NAME = "IND-Gappers"
HEADERS_ROW = [
    "Date",
    "Symbol",
    "Volume",
    "Chg%",
    "Industry",
    "Rel Vol",
    "Catalyst",
    "Run Time (IST / CET)",
]
TV_URL = "https://scanner.tradingview.com/india/scan"
TV_HEADERS = {"User-Agent": "Mozilla/5.0"}

PAYLOAD = {
    "filter": [
        {"left": "exchange", "operation": "equal", "right": "NSE"},
        {"left": "type", "operation": "equal", "right": "stock"},
        {"left": "close", "operation": "greater", "right": 15},
        {"left": "gap", "operation": "greater", "right": 2.2},
        {"left": "volume", "operation": "greater", "right": 1_000_000},
    ],
    "options": {"lang": "en"},
    "symbols": {"query": {"types": ["stock"]}, "tickers": []},
    "columns": [
        "name",
        "description",
        "volume",
        "change",
        "industry",
        "relative_volume_10d_calc",
        "gap",
    ],
    "sort": {"sortBy": "volume", "sortOrder": "desc"},
    "range": [0, 15],
}


def parse_date_key(text):
  """Parse YYYY-MM-DD or DD/MM/YYYY for chronological sorting."""
  s = (text or "").strip()
  for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
    try:
      return datetime.strptime(s, fmt).date()
    except ValueError:
      continue
  return datetime.min.date()


def parse_volume(val):
  """Convert volume cell to float for descending numeric sorting."""
  try:
    return float(str(val).replace(",", "").strip())
  except (ValueError, TypeError):
    return 0.0


def research_catalyst(ai_client, symbol, company_name, gap_pct, today_str):
  """Research primary gap-up catalyst using Gemini with Google Search grounding."""
  prompt = (
      f"Research why Indian NSE stock {symbol} ({company_name}) gapped up by"
      f" {gap_pct:.2f}% at market open around {today_str}. Write ONLY a single"
      " concise 2-to-3 sentence summary (45 to 65 words total) explaining the"
      " primary catalyst, key financial/order figures, and sector context. Do"
      " NOT include headings, bullet points, titles, or labels—output plain"
      " summary prose only."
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
  except Exception as e:
    return f"Catalyst lookup failed: {e}"


def get_cached_catalysts(existing_rows, today_str):
  """Reuse valid same-day catalyst summaries on re-runs to save tokens."""
  cached = {}
  for row in existing_rows[1:]:
    if len(row) >= 7 and row[0].strip() == today_str:
      sym = row[1].strip()
      cat = row[6].strip()
      if sym and cat and not cat.startswith("Catalyst lookup failed:"):
        cached[sym] = cat
  return cached


def upsert_and_sort_gappers(sheet, existing_rows, today_str, new_rows):
  """Replace today's entries (if any) and sort all rows by Date desc, Volume desc."""
  has_header = (
      existing_rows
      and len(existing_rows[0]) > 0
      and existing_rows[0][0].strip().lower() == "date"
  )
  data_rows = existing_rows[1:] if has_header else existing_rows

  # Replace earlier runs from today when new_rows are logged; keep other dates
  kept_rows = []
  for row in data_rows:
    if not row or not any(str(c).strip() for c in row):
      continue
    row_date = row[0].strip()
    if new_rows and row_date == today_str:
      continue
    padded = list(row[:8]) + [""] * max(0, 8 - len(row))
    kept_rows.append(padded)

  combined = new_rows + kept_rows
  combined.sort(
      key=lambda r: (parse_date_key(r[0]), parse_volume(r[2])),
      reverse=True,
  )

  grid_values = [HEADERS_ROW] + combined
  clear_end = max(len(existing_rows) + 20, len(grid_values) + 20, 100)
  if clear_end > sheet.row_count:
    sheet.add_rows(clear_end - sheet.row_count)

  sheet.batch_clear([f"A1:H{clear_end}"])
  sheet.update(
      range_name=f"A1:H{len(grid_values)}",
      values=grid_values,
      value_input_option="USER_ENTERED",
  )


def main():
  creds_dict = json.loads(os.environ["GCP_CREDENTIALS"])
  gc = gspread.service_account_from_dict(creds_dict)
  sheet = gc.open_by_key(os.environ["GSHEET_ID"]).worksheet(TAB_NAME)

  ai_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

  resp = requests.post(TV_URL, json=PAYLOAD, headers=TV_HEADERS, timeout=20)
  resp.raise_for_status()
  items = resp.json().get("data", [])

  ist = timezone(timedelta(hours=5, minutes=30))
  today_str = datetime.now(ist).strftime("%Y-%m-%d")
  run_ts = format_run_timestamp()

  existing_rows = sheet.get_all_values()
  cached_catalysts = get_cached_catalysts(existing_rows, today_str)

  rows_to_add = []
  for item in items:
    d = item.get("d", [])
    symbol = d[0]
    company_name = d[1] or symbol
    volume = d[2] or 0
    chg_pct = round(d[3], 2) if d[3] is not None else 0
    industry = d[4] or "N/A"
    rel_vol = round(d[5], 2) if d[5] is not None else 0
    gap_pct = round(d[6], 2) if d[6] is not None else chg_pct

    catalyst_summary = cached_catalysts.get(symbol)
    if not catalyst_summary:
      catalyst_summary = research_catalyst(
          ai_client, symbol, company_name, gap_pct, today_str
      )
      time.sleep(5)

    rows_to_add.append([
        today_str,
        symbol,
        volume,
        chg_pct,
        industry,
        rel_vol,
        catalyst_summary,
        run_ts,
    ])

  upsert_and_sort_gappers(sheet, existing_rows, today_str, rows_to_add)
  if rows_to_add:
    print(f"Logged {len(rows_to_add)} gappers for {today_str} (sorted latest-first).")
  else:
    print(f"No gappers matched criteria on {today_str}; existing rows sorted latest-first.")


if __name__ == "__main__":
  main()
