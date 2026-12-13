from datetime import datetime, timedelta, timezone
import json
import os
import gspread
import requests

TAB_NAME = "Study-10Per"
HEADERS_ROW = ["Date", "Up 10%+ (1W)", "Down 10%+ (1W)", "Down 10%+ (1W)"]
CHART_TITLE = "NSE Weekly 10% Movers (Up vs Down)"

# 1. Connect to Google Sheets (Study-10Per tab in same GSHEET_ID)
creds_dict = json.loads(os.environ["GCP_CREDENTIALS"])
gc = gspread.service_account_from_dict(creds_dict)
spreadsheet = gc.open_by_key(os.environ["GSHEET_ID"])

try:
  sheet = spreadsheet.worksheet(TAB_NAME)
except gspread.WorksheetNotFound:
  sheet = spreadsheet.add_worksheet(title=TAB_NAME, rows=1000, cols=12)

# 2. Query TradingView India Scanner
# Criteria: NSE, Price > 10 INR, Vol 1W > 100K, Perf 1W > 10% or < -10%
TV_URL = "https://scanner.tradingview.com/india/scan"
TV_HEADERS = {"User-Agent": "Mozilla/5.0"}

BASE_FILTERS = [
    {"left": "exchange", "operation": "equal", "right": "NSE"},
    {"left": "close", "operation": "greater", "right": 10},
    {"left": "volume|1W", "operation": "greater", "right": 100_000},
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
  resp = requests.post(TV_URL, json=payload, headers=TV_HEADERS, timeout=20)
  resp.raise_for_status()
  return resp.json().get("totalCount", 0)


up_10_1w = get_count([{"left": "Perf.W", "operation": "greater", "right": 10}])
down_10_1w = get_count([{"left": "Perf.W", "operation": "less", "right": -10}])

# 3. Ensure header row (A1:D1) & backfill any missing negative helper formulas in col D
existing_col_a = sheet.col_values(1)
header_row = sheet.row_values(1)
if len(header_row) < 4:
  sheet.update(
      range_name="A1:D1",
      values=[HEADERS_ROW],
      value_input_option="USER_ENTERED",
  )
  if not existing_col_a:
    existing_col_a = [HEADERS_ROW[0]]

# Backfill column D (=-C{row}) for any historical rows created before diverging bars
total_existing_rows = len(existing_col_a)
if total_existing_rows >= 2:
  existing_col_d = sheet.col_values(4)
  missing_formulas = []
  first_missing_row = None
  for r in range(2, total_existing_rows + 1):
    val = existing_col_d[r - 1] if r <= len(existing_col_d) else ""
    if not val:
      if first_missing_row is None:
        first_missing_row = r
      missing_formulas.append([f"=-C{r}"])
    elif first_missing_row is not None:
      sheet.update(
          range_name=f"D{first_missing_row}:D{r - 1}",
          values=missing_formulas,
          value_input_option="USER_ENTERED",
      )
      missing_formulas = []
      first_missing_row = None
  if first_missing_row is not None and missing_formulas:
    sheet.update(
        range_name=f"D{first_missing_row}:D{total_existing_rows}",
        values=missing_formulas,
        value_input_option="USER_ENTERED",
    )

# 4. Upsert today's row (IST) in A:D (Col C stays positive; Col D holds =-C{row} for chart)
ist = timezone(timedelta(hours=5, minutes=30))
today_str = datetime.now(ist).strftime("%Y-%m-%d")

if today_str in existing_col_a:
  row_num = existing_col_a.index(today_str) + 1
  row = [today_str, up_10_1w, down_10_1w, f"=-C{row_num}"]
  sheet.update(
      range_name=f"A{row_num}:D{row_num}",
      values=[row],
      value_input_option="USER_ENTERED",
  )
  print(f"Updated existing row {row_num} for {today_str} in {TAB_NAME}.")
else:
  next_row = total_existing_rows + 1
  row = [today_str, up_10_1w, down_10_1w, f"=-C{next_row}"]
  sheet.append_row(row, value_input_option="USER_ENTERED")
  print(f"Appended new row for {today_str} in {TAB_NAME}.")


# 5. Ensure diverging stacked column chart exists (Up above 0 in green, Down below 0 in red)
def ensure_diverging_chart():
  meta = spreadsheet.fetch_sheet_metadata({
      "fields": (
          "sheets(properties(sheetId,title),"
          "charts(chartId,spec(basicChart(stackedType,"
          "series/series/sourceRange/sources/startColumnIndex))))"
      )
  })
  target_sheet_meta = next(
      (
          s
          for s in meta.get("sheets", [])
          if s.get("properties", {}).get("sheetId") == sheet.id
      ),
      None,
  )

  def col_range(col_idx):
    return {
        "sourceRange": {
            "sources": [
                {
                    "sheetId": sheet.id,
                    "startRowIndex": 0,
                    "endRowIndex": sheet.row_count,
                    "startColumnIndex": col_idx,
                    "endColumnIndex": col_idx + 1,
                }
            ]
        }
    }

  chart_spec = {
      "title": CHART_TITLE,
      "hiddenDimensionStrategy": "SHOW_HIDDEN_ROWS_AND_COLUMNS",
      "basicChart": {
          "chartType": "COLUMN",
          "stackedType": "STACKED",
          "legendPosition": "TOP_LEGEND",
          "headerCount": 1,
          "axis": [
              {
                  "position": "BOTTOM_AXIS",
                  "title": "Date",
              },
              {
                  "position": "LEFT_AXIS",
                  "title": "Number of Stocks (Up + / Down -)",
              },
          ],
          "domains": [{"domain": col_range(0)}],
          "series": [
              {
                  "series": col_range(1),
                  "targetAxis": "LEFT_AXIS",
                  "color": {
                      "red": 0.133,
                      "green": 0.627,
                      "blue": 0.278,
                  },
              },
              {
                  "series": col_range(3),
                  "targetAxis": "LEFT_AXIS",
                  "color": {
                      "red": 0.859,
                      "green": 0.204,
                      "blue": 0.204,
                  },
              },
          ],
      },
  }

  existing_charts = (
      target_sheet_meta.get("charts", []) if target_sheet_meta else []
  )
  if existing_charts:
    existing_chart = existing_charts[0]
    basic = existing_chart.get("spec", {}).get("basicChart", {})
    series_list = basic.get("series", [])
    second_col = (
        series_list[1]
        .get("series", {})
        .get("sourceRange", {})
        .get("sources", [{}])[0]
        .get("startColumnIndex")
        if len(series_list) > 1
        else None
    )
    if basic.get("stackedType") == "STACKED" and second_col == 3:
      return  # Already upgraded; preserve any manual UI customizations (e.g. 90-degree labels)

    spreadsheet.batch_update({
        "requests": [{
            "updateChartSpec": {
                "chartId": existing_chart["chartId"],
                "spec": chart_spec,
            }
        }]
    })
    print(f"Upgraded existing chart '{CHART_TITLE}' to diverging bars in {TAB_NAME}.")
    return

  add_chart_request = {
      "addChart": {
          "chart": {
              "spec": chart_spec,
              "position": {
                  "overlayPosition": {
                      "anchorCell": {
                          "sheetId": sheet.id,
                          "rowIndex": 1,
                          "columnIndex": 5,
                      },
                      "widthPixels": 860,
                      "heightPixels": 440,
                  }
              },
          }
      }
  }
  spreadsheet.batch_update({"requests": [add_chart_request]})
  print(f"Created diverging column chart '{CHART_TITLE}' in {TAB_NAME}.")


ensure_diverging_chart()
