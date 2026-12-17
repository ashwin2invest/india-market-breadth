from datetime import timedelta
from weekly_movers_helper import run_weekly_movers_study

TV_URL = "https://scanner.tradingview.com/america/scan"
TAB_NAME = "US-Study-20Per"
HEADERS_ROW = [
    "Date",
    "Up 20%+ (1W)",
    "Down 20%+ (1W)",
    "Down 20%+ (1W)",
    "Run Time (IST / CET)",
]
CHART_TITLE = "US Weekly 20% Movers (Up vs Down)"

# TradingView Screener uses "AMEX" for NYSE Arca / NYSE American listings
BASE_FILTERS = [
    {
        "left": "exchange",
        "operation": "in_range",
        "right": ["NASDAQ", "NYSE", "AMEX"],
    },
    {"left": "close", "operation": "greater", "right": 3},
    {"left": "volume|1W", "operation": "greater", "right": 100_000},
]

UP_FILTER = {"left": "Perf.W", "operation": "greater", "right": 20}
DOWN_FILTER = {"left": "Perf.W", "operation": "less", "right": -20}

if __name__ == "__main__":
  run_weekly_movers_study(
      tv_url=TV_URL,
      base_filters=BASE_FILTERS,
      up_filter=UP_FILTER,
      down_filter=DOWN_FILTER,
      tab_name=TAB_NAME,
      headers_row=HEADERS_ROW,
      chart_title=CHART_TITLE,
      tz_offset=timedelta(hours=-5),
  )
