from datetime import datetime, timezone
import json
import os
import gspread
import requests
from time_utils import format_run_timestamp

TV_HEADERS = {"User-Agent": "Mozilla/5.0"}


def get_scanner_count(tv_url, base_filters, extra_filters=None):
  """Query TradingView scanner API and return matching symbol totalCount."""
  filters = list(base_filters)
  if extra_filters:
    filters.extend(extra_filters)
  payload = {
      "filter": filters,
      "options": {"lang": "en"},
      "symbols": {"query": {"types": []}, "tickers": []},
      "columns": ["name"],
      "range": [0, 1],
  }
  resp = requests.post(
      tv_url, json=payload, headers=TV_HEADERS, timeout=20
  )
  resp.raise_for_status()
  return resp.json().get("totalCount", 0)


def _backfill_negative_column(sheet, total_existing_rows):
  """Populate missing =-C{row} formulas in column D for existing rows."""
  if total_existing_rows < 2:
    return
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


def _ensure_diverging_chart(spreadsheet, sheet, tab_name, chart_title):
  """Create or upgrade a diverging stacked column chart (Up +green, Down -red)."""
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
      "title": chart_title,
      "hiddenDimensionStrategy": "SHOW_ALL",
      "basicChart": {
          "chartType": "COLUMN",
          "stackedType": "STACKED",
          "legendPosition": "TOP_LEGEND",
          "headerCount": 1,
          "axis": [
              {"position": "BOTTOM_AXIS", "title": "Date"},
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
                  "color": {"red": 0.133, "green": 0.627, "blue": 0.278},
              },
              {
                  "series": col_range(3),
                  "targetAxis": "LEFT_AXIS",
                  "color": {"red": 0.859, "green": 0.204, "blue": 0.204},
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
      return  # Already configured; preserve any manual UI customizations

    spreadsheet.batch_update({
        "requests": [{
            "updateChartSpec": {
                "chartId": existing_chart["chartId"],
                "spec": chart_spec,
            }
        }]
    })
    print(f"Upgraded existing chart '{chart_title}' to diverging bars in {tab_name}.")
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
                          "columnIndex": 6,
                      },
                      "widthPixels": 860,
                      "heightPixels": 440,
                  }
              },
          }
      }
  }
  spreadsheet.batch_update({"requests": [add_chart_request]})
  print(f"Created diverging column chart '{chart_title}' in {tab_name}.")


def run_weekly_movers_study(
    *,
    tv_url,
    base_filters,
    up_filter,
    down_filter,
    tab_name,
    headers_row,
    chart_title,
    tz_offset,
):
  """Fetch weekly up/down counts, upsert today's row, and ensure diverging chart."""
  creds_dict = json.loads(os.environ["GCP_CREDENTIALS"])
  gc = gspread.service_account_from_dict(creds_dict)
  spreadsheet = gc.open_by_key(os.environ["GSHEET_ID"])

  try:
    sheet = spreadsheet.worksheet(tab_name)
  except gspread.WorksheetNotFound:
    sheet = spreadsheet.add_worksheet(title=tab_name, rows=1000, cols=12)

  up_count = get_scanner_count(tv_url, base_filters, [up_filter])
  down_count = get_scanner_count(tv_url, base_filters, [down_filter])

  existing_col_a = sheet.col_values(1)
  header_row = sheet.row_values(1)
  if len(header_row) < 5:
    sheet.update(
        range_name="A1:E1",
        values=[headers_row],
        value_input_option="USER_ENTERED",
    )
    if not existing_col_a:
      existing_col_a = [headers_row[0]]

  total_existing_rows = len(existing_col_a)
  _backfill_negative_column(sheet, total_existing_rows)

  tz = timezone(tz_offset)
  today_str = datetime.now(tz).strftime("%Y-%m-%d")
  run_ts = format_run_timestamp()

  if today_str in existing_col_a:
    row_num = existing_col_a.index(today_str) + 1
    row = [today_str, up_count, down_count, f"=-C{row_num}", run_ts]
    sheet.update(
        range_name=f"A{row_num}:E{row_num}",
        values=[row],
        value_input_option="USER_ENTERED",
    )
    print(f"Updated existing row {row_num} for {today_str} in {tab_name}.")
  else:
    next_row = total_existing_rows + 1
    row = [today_str, up_count, down_count, f"=-C{next_row}", run_ts]
    sheet.append_row(row, value_input_option="USER_ENTERED")
    print(f"Appended new row for {today_str} in {tab_name}.")

  _ensure_diverging_chart(spreadsheet, sheet, tab_name, chart_title)
