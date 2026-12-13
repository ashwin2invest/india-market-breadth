from datetime import datetime, timedelta, timezone
import json
import os
import gspread
import requests

TAB_NAME = "Study-10Per"
HEADERS_ROW = ["Date", "Up 10%+ (1W)", "Down 10%+ (1W)"]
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

# 3. Ensure header row exists, then upsert today's row (IST)
existing_col_a = sheet.col_values(1)
if not existing_col_a:
  sheet.update(
      range_name="A1:C1",
      values=[HEADERS_ROW],
      value_input_option="USER_ENTERED",
  )
  existing_col_a = [HEADERS_ROW[0]]

ist = timezone(timedelta(hours=5, minutes=30))
today_str = datetime.now(ist).strftime("%Y-%m-%d")
row = [today_str, up_10_1w, down_10_1w]

if today_str in existing_col_a:
  row_num = existing_col_a.index(today_str) + 1
  sheet.update(
      range_name=f"A{row_num}:C{row_num}",
      values=[row],
      value_input_option="USER_ENTERED",
  )
  print(f"Updated existing row {row_num} for {today_str} in {TAB_NAME}.")
else:
  sheet.append_row(row, value_input_option="USER_ENTERED")
  print(f"Appended new row for {today_str} in {TAB_NAME}.")


# 4. Ensure a column bar chart exists on Study-10Per (green for Up 10%+, red for Down 10%+)
def ensure_column_chart():
  meta = spreadsheet.fetch_sheet_metadata({
      "fields": "sheets(properties(sheetId,title),charts(chartId))"
  })
  target_sheet_meta = next(
      (
          s
          for s in meta.get("sheets", [])
          if s.get("properties", {}).get("sheetId") == sheet.id
      ),
      None,
  )
  if target_sheet_meta and target_sheet_meta.get("charts"):
    return  # Preserve existing chart (including any manual UI 90-degree x-axis label slant)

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

  add_chart_request = {
      "addChart": {
          "chart": {
              "spec": {
                  "title": CHART_TITLE,
                  "basicChart": {
                      "chartType": "COLUMN",
                      "legendPosition": "TOP_LEGEND",
                      "headerCount": 1,
                      "axis": [
                          {
                              "position": "BOTTOM_AXIS",
                              "title": "Date",
                          },
                          {
                              "position": "LEFT_AXIS",
                              "title": "Number of Stocks",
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
                              "series": col_range(2),
                              "targetAxis": "LEFT_AXIS",
                              "color": {
                                  "red": 0.859,
                                  "green": 0.204,
                                  "blue": 0.204,
                              },
                          },
                      ],
                  },
              },
              "position": {
                  "overlayPosition": {
                      "anchorCell": {
                          "sheetId": sheet.id,
                          "rowIndex": 1,
                          "columnIndex": 4,
                      },
                      "widthPixels": 860,
                      "heightPixels": 440,
                  }
              },
          }
      }
  }
  spreadsheet.batch_update({"requests": [add_chart_request]})
  print(f"Created column chart '{CHART_TITLE}' in {TAB_NAME}.")


ensure_column_chart()
