from datetime import datetime, timedelta, timezone
import json
import os
import time
from google import genai
import gspread
import requests

# 1. Connect to Google Sheets (Gappers tab)
creds_dict = json.loads(os.environ["GCP_CREDENTIALS"])
gc = gspread.service_account_from_dict(creds_dict)
sheet = gc.open_by_key(os.environ["GSHEET_ID"]).worksheet("Gappers")

# 2. Initialize Gemini client with Google Search grounding
ai_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

# 3. Query TradingView India Scanner (NSE, Price > 15, Gap > 2.2%, Volume > 1M)
TV_URL = "https://scanner.tradingview.com/india/scan"
HEADERS = {"User-Agent": "Mozilla/5.0"}

payload = {
    "filter": [
        {"left": "exchange", "operation": "equal", "right": "NSE"},
        {"left": "close", "operation": "greater", "right": 15},
        {"left": "gap", "operation": "greater", "right": 2.2},
        {"left": "volume", "operation": "greater", "right": 1_000_000},
    ],
    "options": {"lang": "en"},
    "symbols": {"query": {"types": []}, "tickers": []},
    "columns": [
        "name",
        "description",
        "volume",
        "change",
        "industry",
        "relative_volume_10d_calc",
        "gap",
    ],
    "sort": {"sortBy": "gap", "sortOrder": "desc"},
    "range": [0, 25],  # Caps at top 25 gappers so the script finishes quickly
}

resp = requests.post(TV_URL, json=payload, headers=HEADERS, timeout=20)
resp.raise_for_status()
items = resp.json().get("data", [])

ist = timezone(timedelta(hours=5, minutes=30))
today_str = datetime.now(ist).strftime("%Y-%m-%d")


def research_catalyst(symbol, company_name, gap_pct):
  prompt = (
      f"Research why Indian NSE stock {symbol} ({company_name}) is gapping up "
      f"by {gap_pct:.2f}% today ({today_str}). Search recent news, exchange"
      " filings, "
      "quarterly results, order wins, block deals, or analyst upgrades from the"
      " last 48 hours. "
      "Provide a detailed, well-structured catalyst report (around 800-1000"
      " words) covering: "
      "1) Primary Catalyst & News Details, 2) Financial/Order Numbers & Impact,"
      " and "
      "3) Sector/Peer Context. If no specific news is found, state that"
      " clearly."
  )
  try:
    response = ai_client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config={"tools": [{"google_search": {}}]},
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
      [today_str, symbol, volume, chg_pct, industry, rel_vol, catalyst_summary]
  )
  time.sleep(2)  # Brief pause to respect free-tier API rate limits

if rows_to_add:
  sheet.append_rows(rows_to_add, value_input_option="USER_ENTERED")
  print(f"Logged {len(rows_to_add)} gappers for {today_str}.")
else:
  print(f"No gappers matched criteria on {today_str}.")
