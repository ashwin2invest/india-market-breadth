import json
import os
from datetime import datetime, timedelta, timezone
import gspread
from tradingview_screener import Query, col

# 1. Connect to Google Sheets
creds_dict = json.loads(os.environ["GCP_CREDENTIALS"])
gc = gspread.service_account_from_dict(creds_dict)
sheet = gc.open_by_key(os.environ["GSHEET_ID"]).worksheet("Data")

# 2. Helper to query TradingView India (NSE, Price > 10, MktCap > 5B INR, Turnover > 10M INR)
def get_count(extra_filters=None):
  q = (
      Query()
      .set_markets("india")
      .select("name")
      .where(
          col("exchange") == "NSE",
          col("close") > 10,
          col("market_cap_basic") > 5_000_000_000,
          col("Value.Traded") > 10_000_000,
      )
  )
  if extra_filters:
    q = q.where(*extra_filters)
  total_count, _ = q.limit(1).get_scanner_data()
  return total_count

# 3. Run all 9 scans
universe = get_count()
up_4 = get_count([col("change") > 4])
down_4 = get_count([col("change") < -4])
above_40dma = get_count([col("close") > col("SMA40")])
above_20ema = get_count([col("close") > col("EMA20")])
up_20_1m = get_count([col("Perf.1M") > 20])
down_20_1m = get_count([col("Perf.1M") < -20])
up_25_3m = get_count([col("Perf.3M") > 25])
down_25_3m = get_count([col("Perf.3M") < -25])

# 4. Append row with IST date
ist = timezone(timedelta(hours=5, minutes=30))
today_str = datetime.now(ist).strftime("%Y-%m-%d")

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
]
sheet.append_row(row, value_input_option="USER_ENTERED")
print("Logged successfully:", row)
