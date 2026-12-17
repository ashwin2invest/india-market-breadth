from datetime import timedelta
from weekly_movers_helper import run_weekly_movers_study

TV_URL = "https://scanner.tradingview.com/india/scan"
TAB_NAME = "IND-Study-10Per"
HEADERS_ROW = [
    "Date",
    "Up 10%+ (1W)",
    "Down 10%+ (1W)",
    "Down 10%+ (1W)",
    "Run Time (IST / CET)",
]
CHART_TITLE = "NSE Weekly 10% Movers (Up vs Down)"

BASE_FILTERS = [
    {"left": "exchange", "operation": "equal", "right": "NSE"},
    {"left": "close", "operation": "greater", "right": 10},
    {"left": "volume|1W", "operation": "greater", "right": 100_000},
]

UP_FILTER = {"left": "Perf.W", "operation": "greater", "right": 10}
DOWN_FILTER = {"left": "Perf.W", "operation": "less", "right": -10}

if __name__ == "__main__":
  run_weekly_movers_study(
      tv_url=TV_URL,
      base_filters=BASE_FILTERS,
      up_filter=UP_FILTER,
      down_filter=DOWN_FILTER,
      tab_name=TAB_NAME,
      headers_row=HEADERS_ROW,
      chart_title=CHART_TITLE,
      tz_offset=timedelta(hours=5, minutes=30),
  )
