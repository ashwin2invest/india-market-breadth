from datetime import datetime, timedelta, timezone
import json
import os
import gspread
from gspread.utils import rowcol_to_a1
import requests

# 1. Connect to Google Sheets (IND-EP-2B tab)
creds_dict = json.loads(os.environ["GCP_CREDENTIALS"])
gc = gspread.service_account_from_dict(creds_dict)
sheet = gc.open_by_key(os.environ["GSHEET_ID"]).worksheet("IND-EP-2B")

# 2. Query TradingView India Scanner
# Filters: NSE, Stocks only, Price > 10 INR, Mkt cap > 5B INR, Chg from open > 2.5%, Price * vol > 2B INR
TV_URL = "https://scanner.tradingview.com/india/scan"
HEADERS = {"User-Agent": "Mozilla/5.0"}

payload = {
    "filter": [
        {"left": "exchange", "operation": "equal", "right": "NSE"},
        {"left": "type", "operation": "equal", "right": "stock"},
        {"left": "close", "operation": "greater", "right": 10},
        {"left": "market_cap_basic", "operation": "greater", "right": 5_000_000_000},
        {"left": "change_from_open", "operation": "greater", "right": 2.5},
        {"left": "Value.Traded", "operation": "greater", "right": 1_500_000_000},
    ],
    "options": {"lang": "en"},
    "symbols": {"query": {"types": ["stock"]}, "tickers": []},
    "columns": ["name", "Value.Traded"],
    "sort": {"sortBy": "Value.Traded", "sortOrder": "desc"},
    "range": [0, 100],
}

resp = requests.post(TV_URL, json=payload, headers=HEADERS, timeout=20)
resp.raise_for_status()
items = resp.json().get("data", [])

symbols = [item["d"][0] for item in items if item.get("d")]

# 3. Determine today's date (IST) and target column (next empty column to the right)
ist = timezone(timedelta(hours=5, minutes=30))
today_str = datetime.now(ist).strftime("%Y-%m-%d")

header_row = sheet.row_values(1)

if today_str in header_row:
    # Overwrite today's column if re-run on the same day
    target_col = header_row.index(today_str) + 1
else:
    # Place in the next available column to the right
    target_col = len(header_row) + 1

# Ensure sheet has enough columns (Google Sheets starts with 26 columns A-Z)
if target_col > sheet.col_count:
    sheet.add_cols(target_col - sheet.col_count + 5)

# Clear any old values in that column (helpful if re-running today) and write Date + Symbols vertically
col_letter = rowcol_to_a1(1, target_col)[:-1]
sheet.batch_clear([f"{col_letter}1:{col_letter}500"])

column_values = [[today_str]] + [[sym] for sym in symbols]
end_cell = rowcol_to_a1(len(column_values), target_col)
sheet.update(range_name=f"{col_letter}1:{end_cell}", values=column_values, value_input_option="USER_ENTERED")

print(f"Logged {len(symbols)} IND-EP-2B symbols into column {col_letter} ({today_str}).")
