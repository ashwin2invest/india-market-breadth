from collections import Counter
from datetime import date, datetime, timedelta, timezone
import json
import os
import gspread
from gspread.utils import rowcol_to_a1
import requests
from time_utils import format_run_timestamp

TAB_NAME = "IND-EP-2B"
MAX_DATA_ROWS = 101  # Row 1 header + up to 100 symbols (rows 2..101)
SUMMARY_HEADER_ROW = 250  # 1-based row for weekly bar-chart helper tables
RETENTION_WEEKS = 5

# 5 soft light pastel fills rotated deterministically by week index
WEEK_ANCHOR_MONDAY = date(2026, 1, 5)
WEEK_LIGHT_COLORS = [
    {"red": 0.898, "green": 0.945, "blue": 0.996},  # Soft Blue
    {"red": 0.898, "green": 0.969, "blue": 0.914},  # Soft Mint
    {"red": 1.000, "green": 0.961, "blue": 0.839},  # Soft Amber
    {"red": 0.945, "green": 0.910, "blue": 0.996},  # Soft Lavender
    {"red": 0.996, "green": 0.902, "blue": 0.914},  # Soft Rose
]
WHITE_BG = {"red": 1.0, "green": 1.0, "blue": 1.0}


def parse_iso_date(text):
  """Parse YYYY-MM-DD string into a date object, or return None."""
  try:
    return datetime.strptime(text.strip(), "%Y-%m-%d").date()
  except (ValueError, AttributeError):
    return None


def week_key(d):
  """Return (iso_year, iso_week) for a date."""
  iso = d.isocalendar()
  return (iso[0], iso[1])


def week_color(d):
  """Pick a deterministic light pastel color for the week of date d."""
  monday = d - timedelta(days=d.weekday())
  week_num = (monday - WEEK_ANCHOR_MONDAY).days // 7
  return WEEK_LIGHT_COLORS[week_num % len(WEEK_LIGHT_COLORS)]


def col_letter(col_idx_0):
  """Convert 0-based column index to A1 column letter."""
  return rowcol_to_a1(1, col_idx_0 + 1)[:-1]


def parse_existing_blocks(all_values):
  """Identify existing date blocks [(start_col, width, date_obj, date_str), ...]."""
  if not all_values:
    return []
  header = all_values[0]
  date_positions = []
  for idx, val in enumerate(header):
    d = parse_iso_date(val)
    if d is not None:
      date_positions.append((idx, d, val.strip()))

  blocks = []
  for i, (start_col, d, date_str) in enumerate(date_positions):
    next_col = (
        date_positions[i + 1][0] if i + 1 < len(date_positions) else None
    )
    if next_col == start_col + 1:
      width = 1  # Legacy 1-column layout
    elif next_col is not None:
      width = 2
    else:
      # Trailing column: check if start_col + 1 already contains industry values
      has_adjacent_industry = any(
          start_col + 1 < len(r) and r[start_col + 1].strip()
          for r in all_values[1:MAX_DATA_ROWS]
      )
      width = 2 if has_adjacent_industry or len(header) > start_col + 1 else 1
    blocks.append({
        "start_col": start_col,
        "width": width,
        "date": d,
        "date_str": date_str,
    })
  return blocks


def fetch_ep_2b_items():
  """Query TradingView India scanner and return [(symbol, industry), ...] sorted by industry."""
  # Filters: NSE, Stocks only, Price > 10 INR, Mkt cap > 5B INR, Chg from open > 2.5%, Price * vol > 700M INR
  tv_url = "https://scanner.tradingview.com/india/scan"
  headers = {"User-Agent": "Mozilla/5.0"}
  payload = {
      "filter": [
          {"left": "exchange", "operation": "equal", "right": "NSE"},
          {"left": "type", "operation": "equal", "right": "stock"},
          {"left": "close", "operation": "greater", "right": 10},
          {
              "left": "market_cap_basic",
              "operation": "greater",
              "right": 5_000_000_000,
          },
          {"left": "change_from_open", "operation": "greater", "right": 2.5},
          {"left": "Value.Traded", "operation": "greater", "right": 700_000_000},
      ],
      "options": {"lang": "en"},
      "symbols": {"query": {"types": ["stock"]}, "tickers": []},
      "columns": ["name", "industry", "Value.Traded"],
      "sort": {"sortBy": "Value.Traded", "sortOrder": "desc"},
      "range": [0, 100],
  }

  resp = requests.post(tv_url, json=payload, headers=headers, timeout=20)
  resp.raise_for_status()
  items = resp.json().get("data", [])

  parsed = [
      (item["d"][0].strip(), (item["d"][1] or "N/A").strip())
      for item in items
      if item.get("d") and item["d"][0]
  ]
  parsed.sort(key=lambda pair: (pair[1].lower(), pair[0]))
  return parsed


def prune_old_weeks(spreadsheet, sheet, blocks, today_date):
  """Delete columns belonging to weeks older than the latest RETENTION_WEEKS."""
  all_weeks = sorted({week_key(b["date"]) for b in blocks} | {week_key(today_date)})
  keep_weeks = set(all_weeks[-RETENTION_WEEKS:])

  cols_to_delete = set()
  for b in blocks:
    if week_key(b["date"]) not in keep_weeks:
      for c in range(b["start_col"], b["start_col"] + b["width"]):
        cols_to_delete.add(c)

  if not cols_to_delete:
    return False

  # Delete contiguous column ranges from right to left to preserve left indices
  sorted_cols = sorted(cols_to_delete, reverse=True)
  requests_list = []
  range_end = sorted_cols[0] + 1
  range_start = sorted_cols[0]

  for col_idx in sorted_cols[1:]:
    if col_idx == range_start - 1:
      range_start = col_idx
    else:
      requests_list.append({
          "deleteDimension": {
              "range": {
                  "sheetId": sheet.id,
                  "dimension": "COLUMNS",
                  "startIndex": range_start,
                  "endIndex": range_end,
              }
          }
      })
      range_end = col_idx + 1
      range_start = col_idx

  requests_list.append({
      "deleteDimension": {
          "range": {
              "sheetId": sheet.id,
              "dimension": "COLUMNS",
              "startIndex": range_start,
              "endIndex": range_end,
          }
      }
  })
  spreadsheet.batch_update({"requests": requests_list})
  print(f"Pruned {len(cols_to_delete)} column(s) older than {RETENTION_WEEKS} weeks.")
  return True


def upsert_today_columns(spreadsheet, sheet, blocks, today_str, parsed_items):
  """Write today's Date header + [Symbol, Industry] pairs into two adjacent columns."""
  existing_today = next(
      (b for b in blocks if b["date_str"] == today_str), None
  )

  if existing_today is not None:
    target_col = existing_today["start_col"]
    if existing_today["width"] == 1:
      # Insert an adjacent column if a legacy 1-col today block has data to its right
      has_block_after = any(
          b["start_col"] > target_col for b in blocks
      )
      if has_block_after:
        spreadsheet.batch_update({
            "requests": [{
                "insertDimension": {
                    "range": {
                        "sheetId": sheet.id,
                        "dimension": "COLUMNS",
                        "startIndex": target_col + 1,
                        "endIndex": target_col + 2,
                    },
                    "inheritFromBefore": False,
                }
            }]
        })
  else:
    if blocks:
      last_block = max(blocks, key=lambda b: b["start_col"])
      target_col = last_block["start_col"] + last_block["width"]
    else:
      target_col = 0

  # Ensure sheet has enough columns and rows
  if target_col + 2 > sheet.col_count:
    sheet.add_cols(target_col + 2 - sheet.col_count + 4)
  if sheet.row_count < 350:
    sheet.add_rows(350 - sheet.row_count)

  c1 = col_letter(target_col)
  c2 = col_letter(target_col + 1)
  sheet.batch_clear([f"{c1}1:{c2}{MAX_DATA_ROWS}"])

  grid_values = [[today_str, format_run_timestamp()]] + [
      [sym, ind] for sym, ind in parsed_items
  ]
  end_row = len(grid_values)
  sheet.update(
      range_name=f"{c1}1:{c2}{end_row}",
      values=grid_values,
      value_input_option="USER_ENTERED",
  )
  print(
      f"Logged {len(parsed_items)} IND-EP-2B symbols+industries into "
      f"columns {c1}:{c2} ({today_str})."
  )


def apply_weekly_colors_and_bar_charts(spreadsheet, sheet):
  """Highlight each week with a light color and build a horizontal Industry bar chart."""
  all_values = sheet.get_all_values()
  blocks = parse_existing_blocks(all_values)
  if not blocks:
    return

  # Determine the deepest data row across active columns (rows 2..MAX_DATA_ROWS)
  last_col_end = max(b["start_col"] + b["width"] for b in blocks)
  max_data_rows = 2
  for b in blocks:
    for r_idx in range(1, min(len(all_values), MAX_DATA_ROWS)):
      row = all_values[r_idx]
      if b["start_col"] < len(row) and row[b["start_col"]].strip():
        max_data_rows = max(max_data_rows, r_idx + 1)

  # Group blocks by ISO week in chronological order
  weeks = {}
  for b in sorted(blocks, key=lambda item: item["start_col"]):
    wk = week_key(b["date"])
    weeks.setdefault(wk, []).append(b)

  # Clear old summary helper tables (rows SUMMARY_HEADER_ROW..end)
  if last_col_end > 0 and sheet.row_count >= SUMMARY_HEADER_ROW:
    end_letter = col_letter(last_col_end - 1)
    sheet.batch_clear([f"A{SUMMARY_HEADER_ROW}:{end_letter}{sheet.row_count}"])

  batch_requests = []

  # Reset fill on data area before applying current week highlights
  batch_requests.append({
      "repeatCell": {
          "range": {
              "sheetId": sheet.id,
              "startRowIndex": 0,
              "endRowIndex": MAX_DATA_ROWS,
              "startColumnIndex": 0,
              "endColumnIndex": max(last_col_end, sheet.col_count),
          },
          "cell": {"userEnteredFormat": {"backgroundColor": WHITE_BG}},
          "fields": "userEnteredFormat.backgroundColor",
      }
  })

  # Bold + center Row 1 date headers
  batch_requests.append({
      "repeatCell": {
          "range": {
              "sheetId": sheet.id,
              "startRowIndex": 0,
              "endRowIndex": 1,
              "startColumnIndex": 0,
              "endColumnIndex": last_col_end,
          },
          "cell": {
              "userEnteredFormat": {
                  "textFormat": {"bold": True},
                  "horizontalAlignment": "CENTER",
                  "wrapStrategy": "WRAP",
              }
          },
          "fields": "userEnteredFormat(textFormat.bold,horizontalAlignment,wrapStrategy)",
      }
  })

  # Remove existing charts on IND-EP-2B so weekly charts stay aligned after pruning/updates
  meta = spreadsheet.fetch_sheet_metadata({
      "fields": "sheets(properties(sheetId),charts(chartId))"
  })
  for s in meta.get("sheets", []):
    if s.get("properties", {}).get("sheetId") == sheet.id:
      for ch in s.get("charts", []):
        batch_requests.append({
            "deleteEmbeddedObject": {"objectId": ch["chartId"]}
        })

  summary_updates = []
  chart_anchor_row = max_data_rows + 2
  prev_chart_end_col_approx = 0
  current_chart_row = chart_anchor_row

  for wk, wk_blocks in weeks.items():
    wk_start_col = wk_blocks[0]["start_col"]
    wk_end_col = wk_blocks[-1]["start_col"] + wk_blocks[-1]["width"]
    fill_color = week_color(wk_blocks[0]["date"])

    # Highlight week columns across header + active symbol rows
    batch_requests.append({
        "repeatCell": {
            "range": {
                "sheetId": sheet.id,
                "startRowIndex": 0,
                "endRowIndex": max_data_rows,
                "startColumnIndex": wk_start_col,
                "endColumnIndex": wk_end_col,
            },
            "cell": {"userEnteredFormat": {"backgroundColor": fill_color}},
            "fields": "userEnteredFormat.backgroundColor",
        }
    })

    # Count Industry occurrences across all 2-column days in this week
    industry_counts = Counter()
    for b in wk_blocks:
      if b["width"] < 2:
        continue
      ind_col = b["start_col"] + 1
      for r_idx in range(1, min(len(all_values), MAX_DATA_ROWS)):
        row = all_values[r_idx]
        sym = row[b["start_col"]].strip() if b["start_col"] < len(row) else ""
        ind = row[ind_col].strip() if ind_col < len(row) else ""
        if sym and ind:
          industry_counts[ind] += 1

    if not industry_counts:
      continue

    sorted_counts = sorted(
        industry_counts.items(), key=lambda x: (-x[1], x[0].lower())
    )
    summary_rows = [[f"Week {wk[0]}-W{wk[1]:02d} Industry", "Occurrences"]] + [
        [ind, cnt] for ind, cnt in sorted_counts
    ]

    # Ensure summary block has 2 columns (if a week only had 1 day, wk_end_col >= wk_start_col + 2)
    s_c1 = col_letter(wk_start_col)
    s_c2 = col_letter(wk_start_col + 1)
    summary_end_row = SUMMARY_HEADER_ROW + len(summary_rows) - 1
    if summary_end_row > sheet.row_count:
      sheet.add_rows(summary_end_row - sheet.row_count + 20)

    summary_updates.append({
        "range": f"{s_c1}{SUMMARY_HEADER_ROW}:{s_c2}{summary_end_row}",
        "values": summary_rows,
    })

    # Position horizontal bar chart cleanly beneath this week without overlapping neighbors
    wk_span_cols = wk_end_col - wk_start_col
    chart_width_px = max(420, min(720, wk_span_cols * 95))
    chart_height_px = max(360, min(680, len(sorted_counts) * 24 + 90))
    chart_cols_approx = chart_width_px / 100.0
    if wk_start_col < prev_chart_end_col_approx and wk_start_col > 0:
      current_chart_row += int(chart_height_px / 21) + 2
    else:
      current_chart_row = chart_anchor_row
    prev_chart_end_col_approx = wk_start_col + chart_cols_approx

    range_start_0idx = SUMMARY_HEADER_ROW - 1
    range_end_0idx = SUMMARY_HEADER_ROW + len(sorted_counts)

    batch_requests.append({
        "addChart": {
            "chart": {
                "spec": {
                    "title": f"Week {wk[0]}-W{wk[1]:02d} Industry Occurrences",
                    "hiddenDimensionStrategy": "SHOW_ALL",
                    "backgroundColor": fill_color,
                    "basicChart": {
                        "chartType": "BAR",
                        "legendPosition": "NO_LEGEND",
                        "headerCount": 1,
                        "axis": [
                            {
                                "position": "LEFT_AXIS",
                                "title": "Industry",
                            },
                            {
                                "position": "BOTTOM_AXIS",
                                "title": "Occurrences",
                            },
                        ],
                        "domains": [{
                            "domain": {
                                "sourceRange": {
                                    "sources": [{
                                        "sheetId": sheet.id,
                                        "startRowIndex": range_start_0idx,
                                        "endRowIndex": range_end_0idx,
                                        "startColumnIndex": wk_start_col,
                                        "endColumnIndex": wk_start_col + 1,
                                    }]
                                }
                            },
                            "reversed": False,
                        }],
                        "series": [{
                            "series": {
                                "sourceRange": {
                                    "sources": [{
                                        "sheetId": sheet.id,
                                        "startRowIndex": range_start_0idx,
                                        "endRowIndex": range_end_0idx,
                                        "startColumnIndex": wk_start_col + 1,
                                        "endColumnIndex": wk_start_col + 2,
                                    }]
                                }
                            },
                            "targetAxis": "BOTTOM_AXIS",
                            "color": {
                                "red": 0.145,
                                "green": 0.388,
                                "blue": 0.922,
                            },
                            "dataLabel": {
                                "type": "DATA",
                                "placement": "OUTSIDE_END",
                            },
                        }],
                    },
                },
                "position": {
                    "overlayPosition": {
                        "anchorCell": {
                            "sheetId": sheet.id,
                            "rowIndex": current_chart_row,
                            "columnIndex": wk_start_col,
                        },
                        "widthPixels": chart_width_px,
                        "heightPixels": chart_height_px,
                    }
                },
            }
        }
    })

  if summary_updates:
    sheet.batch_update(summary_updates, value_input_option="USER_ENTERED")
  if batch_requests:
    spreadsheet.batch_update({"requests": batch_requests})
  print(f"Applied weekly highlights and {len(summary_updates)} bar chart(s) in {TAB_NAME}.")


def main():
  creds_dict = json.loads(os.environ["GCP_CREDENTIALS"])
  gc = gspread.service_account_from_dict(creds_dict)
  spreadsheet = gc.open_by_key(os.environ["GSHEET_ID"])
  sheet = spreadsheet.worksheet(TAB_NAME)

  ist = timezone(timedelta(hours=5, minutes=30))
  today_date = datetime.now(ist).date()
  today_str = today_date.strftime("%Y-%m-%d")

  parsed_items = fetch_ep_2b_items()
  all_values = sheet.get_all_values()
  blocks = parse_existing_blocks(all_values)

  if prune_old_weeks(spreadsheet, sheet, blocks, today_date):
    all_values = sheet.get_all_values()
    blocks = parse_existing_blocks(all_values)

  upsert_today_columns(spreadsheet, sheet, blocks, today_str, parsed_items)
  apply_weekly_colors_and_bar_charts(spreadsheet, sheet)


if __name__ == "__main__":
  main()
