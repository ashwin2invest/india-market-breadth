from datetime import datetime, timedelta, timezone
import json
import os
import time
from google import genai
from google.genai import types
import gspread
import requests
from time_utils import format_run_timestamp

# 1. Connect to Google Sheets (IND-Gappers tab)
creds_dict = json.loads(os.environ["GCP_CREDENTIALS"])
gc = gspread.service_account_from_dict(creds_dict)
sheet = gc.open_by_key(os.environ["GSHEET_ID"]).worksheet("IND-Gappers")

# 2. Initialize Gemini client
ai_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

# 3. Query TradingView India Scanner (Matches Stock Screener: NSE, Price > 15, Gap > 2.2%, Vol > 1M, Stocks only)
TV_URL = "https://scanner.tradingview.com/india/scan"
HEADERS = {"User-Agent": "Mozilla/5.0"}

payload = {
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

resp = requests.post(TV_URL, json=payload, headers=HEADERS, timeout=20)
resp.raise_for_status()
items = resp.json().get("data", [])

ist = timezone(timedelta(hours=5, minutes=30))
today_str = datetime.now(ist).strftime("%Y-%m-%d")
run_ts = format_run_timestamp()


def research_catalyst(symbol, company_name, gap_pct):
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

  catalyst_summary = research_catalyst(symbol, company_name, gap_pct)
  rows_to_add.append(
      [today_str, symbol, volume, chg_pct, industry, rel_vol, catalyst_summary, run_ts]
  )
  time.sleep(5)

if rows_to_add:
  header_row = sheet.row_values(1)
  if (
      header_row
      and header_row[0].strip().lower() == "date"
      and (len(header_row) < 8 or not header_row[7].strip())
  ):
    sheet.update(
        range_name="H1",
        values=[["Run Time (IST / CET)"]],
        value_input_option="USER_ENTERED",
    )
  sheet.append_rows(rows_to_add, value_input_option="USER_ENTERED")
  print(f"Logged {len(rows_to_add)} gappers for {today_str}.")
else:
  print(f"No gappers matched criteria on {today_str}.")
