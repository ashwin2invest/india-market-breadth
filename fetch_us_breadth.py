from datetime import datetime, timedelta, timezone
import json
import os
import gspread
import requests
from time_utils import format_run_timestamp

# 1. Connect to Google Sheets (US_Data tab)
creds_dict = json.loads(os.environ["GCP_CREDENTIALS"])
gc = gspread.service_account_from_dict(creds_dict)
sheet = gc.open_by_key(os.environ["GSHEET_ID"]).worksheet("US_Data")

# 2. Query TradingView US Scanner (NYSE & NASDAQ, Price > $5, MktCap > $300M, Dollar Vol > $10M)
TV_URL = "https://scanner.tradingview.com/america/scan"
HEADERS = {"User-Agent": "Mozilla/5.0"}

BASE_FILTERS = [
    {"left": "exchange", "operation": "in_range", "right": ["NYSE", "NASDAQ"]},
    {"left": "close", "operation": "greater", "right": 5},
    {"left": "market_cap_basic", "operation": "greater", "right": 300_000_000},
    {"left": "Value.Traded", "operation": "greater", "right": 10_000_000},
]


def get_count(extra_filters=None):
  filters = list(BASE_FILTERS)
  if extra_filters:
    filters.extend(extra_filters)
  payload = {
      "filter": filters,
      "options": {"lang": "en"},
      "symbols": {"query": {"types": []}, "tickers": []},
      "columns": ["name"],
      "range": [0, 1],
  }
  resp = requests.post(TV_URL, json=payload, headers=HEADERS, timeout=20)
  resp.raise_for_status()
  return resp.json().get("totalCount", 0)


# 3. Run all 9 US breadth scans
universe = get_count()
up_4 = get_count([{"left": "change", "operation": "greater", "right": 4}])
down_4 = get_count([{"left": "change", "operation": "less", "right": -4}])
above_40dma = get_count(
    [{"left": "close", "operation": "greater", "right": "SMA40"}]
)
above_20ema = get_count(
    [{"left": "close", "operation": "greater", "right": "EMA20"}]
)
up_20_1m = get_count([{"left": "Perf.1M", "operation": "greater", "right": 20}])
down_20_1m = get_count([{"left": "Perf.1M", "operation": "less", "right": -20}])
up_25_3m = get_count([{"left": "Perf.3M", "operation": "greater", "right": 25}])
down_25_3m = get_count([{"left": "Perf.3M", "operation": "less", "right": -25}])

# 4. Append/update row with US Eastern Time date and execution timestamp (IST / CET)
us_eastern = timezone(timedelta(hours=-5))
today_str = datetime.now(us_eastern).strftime("%Y-%m-%d")
run_ts = format_run_timestamp()

header_row = sheet.row_values(1)
if len(header_row) < 11 or not header_row[10].strip():
  sheet.update(
      range_name="K1",
      values=[["Run Time (IST / CET)"]],
      value_input_option="USER_ENTERED",
  )

row = [
    today_str,
    universe,
    up_4,
    down_4,
    above_40dma,
    above_20ema,
    up_20_1m,
    down_20_1m,
    up_25_3m,
    down_25_3m,
    run_ts,
]
# Replace existing row for today_str if present; otherwise append a new row
existing_dates = sheet.col_values(1)
if today_str in existing_dates:
  row_num = existing_dates.index(today_str) + 1
  sheet.update(
      range_name=f"A{row_num}:K{row_num}",
      values=[row],
      value_input_option="USER_ENTERED",
  )
  print(f"Updated existing row {row_num} for {today_str} in US_Data.")
else:
  sheet.append_row(row, value_input_option="USER_ENTERED")
  print(f"Appended new row for {today_str} in US_Data.")
