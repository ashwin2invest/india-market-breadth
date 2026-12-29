import calendar
from datetime import date, datetime, timedelta
import json
import os
import re
from google import genai
from google.genai import types
import gspread
from time_utils import IST, format_run_timestamp

TAB_NAME = "Mobile"
CALENDAR_START_ROW = 37  # Preserve Rows 1-35 (India & US Breadth) + Row 36 spacer
CALENDAR_MAX_ROW = 85

SEVERITY_RANK = {
    "HIGH": 0,
    "HOLIDAY": 1,
    "MED": 2,
    "LOW-LIQ": 3,
    "NOTE": 4,
    "NORMAL": 5,
}

# Soft pastel fills (RGB 0..1) aligned with Mobile tab severity readability
SEVERITY_FILLS = {
    "HEADER": {"red": 0.0, "green": 0.8, "blue": 0.85},
    "DIVIDER": {"red": 0.94, "green": 0.96, "blue": 0.98},
    "HIGH": {"red": 0.98, "green": 0.82, "blue": 0.81},
    "HOLIDAY": {"red": 0.91, "green": 0.89, "blue": 0.96},
    "MED": {"red": 1.0, "green": 0.94, "blue": 0.78},
    "LOW-LIQ": {"red": 0.84, "green": 0.91, "blue": 0.99},
    "NOTE": {"red": 0.93, "green": 0.95, "blue": 0.97},
    "NORMAL": {"red": 0.81, "green": 0.93, "blue": 0.85},
}

STRUCTURAL_DEDUP_KEYWORDS = (
    "holiday lull",
    "quarter-end",
    "quarter end",
    "month-end",
    "month end",
    "rebalancing",
    "quad witching",
    "triple witching",
    "monthly opex",
    "monthly us opex",
    "tax-loss",
    "tax loss",
    "thanksgiving",
    "doldrums",
    "earnings season",
)


def parse_iso_date(text):
  """Parse YYYY-MM-DD string into a date, or return None."""
  try:
    return datetime.strptime((text or "").strip(), "%Y-%m-%d").date()
  except (ValueError, AttributeError):
    return None


def get_week_windows(ref_date):
  """Return (this_mon, this_fri, next_mon, next_fri); weekends preview upcoming week."""
  wd = ref_date.weekday()
  if wd >= 5:
    this_mon = ref_date + timedelta(days=7 - wd)
  else:
    this_mon = ref_date - timedelta(days=wd)
  this_fri = this_mon + timedelta(days=4)
  next_mon = this_mon + timedelta(days=7)
  next_fri = this_fri + timedelta(days=7)
  return this_mon, this_fri, next_mon, next_fri


def last_n_weekdays_of_month(year, month, count=3):
  """Return the last N Mon-Fri dates in (year, month) in chronological order."""
  last_day = calendar.monthrange(year, month)[1]
  cur = date(year, month, last_day)
  days = []
  while len(days) < count:
    if cur.weekday() < 5:
      days.append(cur)
    cur -= timedelta(days=1)
  return sorted(days)


def nth_weekday_of_month(year, month, weekday, n):
  """Return the Nth (1-based) occurrence of weekday (0=Mon..6=Sun) in month."""
  first = date(year, month, 1)
  offset = (weekday - first.weekday()) % 7
  return first + timedelta(days=offset + (n - 1) * 7)


def format_date_range_label(dates):
  """Format a non-empty sorted list of dates concisely, e.g. '29-31 Dec' or 'Tue 29 Dec'."""
  if len(dates) == 1:
    return dates[0].strftime("%a %d %b")
  if dates[0].month == dates[-1].month:
    return f"{dates[0].strftime('%d')}-{dates[-1].strftime('%d %b')}"
  return f"{dates[0].strftime('%d %b')}-{dates[-1].strftime('%d %b')}"


def detect_structural_events(week_mon, week_fri):
  """Return deterministic calendar/structural swing caution events within Mon-Fri."""
  weekdays = [week_mon + timedelta(days=i) for i in range(5)]
  events = []

  # 1. Late-December / New Year Holiday Lull (Dec 20 - Jan 2)
  lull_days = [
      d for d in weekdays
      if (d.month == 12 and d.day >= 20) or (d.month == 1 and d.day <= 2)
  ]
  if lull_days:
    events.append({
        "sort_date": lull_days[0],
        "date_label": format_date_range_label(lull_days),
        "market": "US/IND",
        "severity": "LOW-LIQ",
        "event": "Holiday Lull (Dec 20-Jan 2)",
        "action": "Thin institutional volume & wide spreads; avoid chasing breakouts.",
    })

  # 2. Quarter-End / Month-End Rebalancing (last 3 weekdays of any touched month)
  seen_months = sorted({(d.year, d.month) for d in weekdays})
  for yr, mo in seen_months:
    rebal_days = [
        d for d in last_n_weekdays_of_month(yr, mo, count=3) if d in weekdays
    ]
    if rebal_days:
      if mo in (3, 6, 9, 12):
        events.append({
            "sort_date": rebal_days[0],
            "date_label": format_date_range_label(rebal_days),
            "market": "US/IND",
            "severity": "MED",
            "event": f"Q{mo // 3} Quarter-End Rebalancing",
            "action": "Pension/ETF rebalancing flows may stall trends or reverse late.",
        })
      else:
        events.append({
            "sort_date": rebal_days[0],
            "date_label": format_date_range_label(rebal_days),
            "market": "US/IND",
            "severity": "NOTE",
            "event": "Month-End Rebalancing",
            "action": "Final-session allocation flows; watch for trend stalls.",
        })

  # 3. US Quad Witching (3rd Fri of Mar/Jun/Sep/Dec) & Monthly US OpEx (3rd Fri)
  if 15 <= week_fri.day <= 21:
    if week_fri.month in (3, 6, 9, 12):
      events.append({
          "sort_date": week_fri,
          "date_label": week_fri.strftime("%a %d %b"),
          "market": "US",
          "severity": "HIGH",
          "event": "Quad Witching (US OpEx)",
          "action": "Index/stock options & futures expire; erratic close & Mon reversal risk.",
      })
    else:
      events.append({
          "sort_date": week_fri,
          "date_label": week_fri.strftime("%a %d %b"),
          "market": "US",
          "severity": "MED",
          "event": "Monthly US OpEx (3rd Fri)",
          "action": "Gamma strike pinning Thu-Fri; momentum can stall until Mon.",
      })

  # 4. US Thanksgiving Week (4th Thursday of Nov)
  for yr, mo in seen_months:
    if mo == 11:
      thanksgiving = nth_weekday_of_month(yr, 11, weekday=3, n=4)
      if week_mon <= thanksgiving <= week_fri:
        events.append({
            "sort_date": thanksgiving,
            "date_label": format_date_range_label([week_mon, week_fri]),
            "market": "US",
            "severity": "LOW-LIQ",
            "event": "Thanksgiving Week (Half-Day Fri)",
            "action": "US closed Thu & early close Fri; light desks, choppy breakouts.",
        })

  # 5. Tax-Loss Harvesting Window (Nov 20 - Dec 15)
  tax_days = [
      d for d in weekdays
      if (d.month == 11 and d.day >= 20) or (d.month == 12 and d.day <= 15)
  ]
  if tax_days:
    events.append({
        "sort_date": tax_days[0],
        "date_label": format_date_range_label(tax_days),
        "market": "US",
        "severity": "NOTE",
        "event": "Tax-Loss Harvesting Window",
        "action": "YTD weak stocks face extra selling; avoid early bottom-fishing.",
    })

  # 6. August Doldrums (Aug 15 - Aug 31)
  aug_days = [d for d in weekdays if d.month == 8 and d.day >= 15]
  if aug_days:
    events.append({
        "sort_date": aug_days[0],
        "date_label": format_date_range_label(aug_days),
        "market": "US/EU",
        "severity": "LOW-LIQ",
        "event": "August Doldrums",
        "action": "Late-summer vacation liquidity slump; lower breakout follow-through.",
    })

  # 7. Peak Earnings Seasons (Jan 20-Feb 15, Apr 20-May 15, Jul 20-Aug 15, Oct 20-Nov 15)
  earnings_days = [
      d for d in weekdays
      if (d.month == 1 and d.day >= 20)
      or (d.month == 2 and d.day <= 15)
      or (d.month == 4 and d.day >= 20)
      or (d.month == 5 and d.day <= 15)
      or (d.month == 7 and d.day >= 20)
      or (d.month == 8 and d.day <= 15)
      or (d.month == 10 and d.day >= 20)
      or (d.month == 11 and d.day <= 15)
  ]
  if earnings_days:
    events.append({
        "sort_date": earnings_days[0],
        "date_label": format_date_range_label(earnings_days),
        "market": "US/IND",
        "severity": "NOTE",
        "event": "Peak Earnings Season",
        "action": "Check stock & sector-peer earnings dates before swing entries.",
    })

  return events


def is_duplicate_structural(event_name):
  """Check if Gemini returned an event already covered by deterministic rules."""
  lowered = (event_name or "").lower()
  return any(kw in lowered for kw in STRUCTURAL_DEDUP_KEYWORDS)


def normalize_gemini_events(raw_list, win_start, win_end):
  """Validate and normalize Gemini-returned dated events strictly inside [win_start, win_end]."""
  valid = []
  for item in raw_list or []:
    if not isinstance(item, dict):
      continue
    d = parse_iso_date(item.get("date"))
    if d is None or not (win_start <= d <= win_end):
      continue
    name = str(item.get("event", "")).strip()
    if not name or is_duplicate_structural(name):
      continue
    market = str(item.get("market", "US/IND")).strip().upper()
    if market not in {"US", "IND", "US/IND", "BOTH"}:
      market = "US/IND"
    if market == "BOTH":
      market = "US/IND"
    sev = str(item.get("severity", "MED")).strip().upper()
    if sev not in SEVERITY_RANK:
      sev = "MED"
    action = str(item.get("action", "")).strip() or "Reduce size or avoid fresh breakouts."
    valid.append({
        "sort_date": d,
        "date_label": d.strftime("%a %d %b"),
        "market": market,
        "severity": sev,
        "event": name,
        "action": action,
    })
  return valid


def fetch_macro_events_gemini(week_mon, week_fri, next_mon, next_fri):
  """Query Gemini + Google Search for dated US/India macro releases & holidays."""
  api_key = os.environ.get("GEMINI_API_KEY", "").strip()
  if not api_key:
    return [], [], "Skipped Gemini lookup (GEMINI_API_KEY unset)."

  prompt = f"""Using Google Search, find verified official market-moving economic releases, central bank decisions, NSE monthly F&O expiry, and stock exchange holidays/half-days for US (NYSE/NASDAQ) and India (NSE/BSE).

CRITICAL DATE BOUNDARIES:
1. "this_week": ONLY events falling strictly between {week_mon.isoformat()} (Monday) and {week_fri.isoformat()} (Friday).
2. "next_week": ONLY major events (FOMC, RBI MPC, CPI, NFP, PCE, Union Budget, NSE/NYSE Holidays, NSE Monthly Expiry) falling strictly between {next_mon.isoformat()} (Monday) and {next_fri.isoformat()} (Friday).

Check specifically for:
- US: FOMC Rate Decision (include 14:00 ET / 20:00 CET), US CPI, US NFP (Jobs), Core PCE, PPI, NYSE/NASDAQ Holidays or Early Close.
- India: RBI MPC Decision, India CPI, Union Budget, NSE/BSE Market Holidays, NSE Monthly F&O Expiry.

DO NOT include Month-End/Quarter-End rebalancing, Quad Witching, Monthly OpEx, Holiday Lull, Tax-Loss Harvesting, August Doldrums, or generic Earnings Season.
If NO verified events fall inside a week, return an empty list [] for that key. Never guess dates from another week.

Return ONLY valid JSON matching this schema:
{{
  "this_week": [
    {{"date": "YYYY-MM-DD", "market": "US|IND", "severity": "HIGH|HOLIDAY|MED", "event": "Short name", "action": "Concise <=10 word swing guidance"}}
  ],
  "next_week": [
    {{"date": "YYYY-MM-DD", "market": "US|IND", "severity": "HIGH|HOLIDAY|MED", "event": "Short name", "action": "Concise <=10 word swing guidance"}}
  ]
}}"""

  try:
    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0.0,
            max_output_tokens=600,
        ),
    )
    raw = (response.text or "").strip()
    match = re.search(r"\{.*\}", raw, re.S)
    if not match:
      return [], [], "Gemini returned non-JSON calendar output."
    payload = json.loads(match.group(0))
    this_week = normalize_gemini_events(payload.get("this_week"), week_mon, week_fri)
    next_week = normalize_gemini_events(payload.get("next_week"), next_mon, next_fri)
    return this_week, next_week, None
  except Exception as exc:
    return [], [], f"Gemini lookup warning: {exc}"


def merge_and_sort_events(structural_events, macro_events):
  """Combine deterministic and macro events, deduplicate, and sort chronologically."""
  seen = set()
  combined = []
  for ev in macro_events + structural_events:
    key = (ev["sort_date"], ev["market"], ev["event"].lower())
    if key in seen:
      continue
    seen.add(key)
    combined.append(ev)

  combined.sort(key=lambda e: (e["sort_date"], SEVERITY_RANK.get(e["severity"], 9), e["event"]))
  return combined


def compute_week_posture(events):
  """Return (posture_label, posture_severity) summarizing overall weekly swing caution."""
  severities = {e["severity"] for e in events}
  if "HIGH" in severities:
    high_names = [e["event"] for e in events if e["severity"] == "HIGH"][:2]
    return f"HIGH CAUTION ({' / '.join(high_names)})", "HIGH"
  if "HOLIDAY" in severities and "LOW-LIQ" in severities:
    return "LOW LIQUIDITY / HOLIDAY", "LOW-LIQ"
  if "HOLIDAY" in severities:
    return "HOLIDAY WEEK (REDUCED SESSIONS)", "HOLIDAY"
  if "MED" in severities or "LOW-LIQ" in severities:
    return "MODERATE CAUTION / FLOWS", "MED"
  if "NOTE" in severities:
    return "WATCHLIST / SEASONAL NOTE", "NOTE"
  return "NORMAL (NO MAJOR CALENDAR FLAGS)", "NORMAL"


def build_mobile_calendar_payload(
    this_events, next_events, week_mon, week_fri, next_mon, next_fri, timestamp_str, warning=None
):
  """Build A:B cell matrix and per-row severity styles starting at Row 37."""
  posture_label, posture_sev = compute_week_posture(this_events)
  week_banner = f"{week_mon.strftime('%d %b')} - {week_fri.strftime('%d %b %Y')}"
  next_banner = f"{next_mon.strftime('%d %b')} - {next_fri.strftime('%d %b')}"

  rows = []
  row_styles = []  # (fill_key, bold_col_a, bold_col_b)

  # Header & summary rows
  rows.append(["WEEKLY SWING CALENDAR", week_banner])
  row_styles.append(("HEADER", True, True))

  rows.append(["WEEK RISK POSTURE", posture_label])
  row_styles.append((posture_sev, True, True))

  rows.append(["Updated (IST / CET)", timestamp_str])
  row_styles.append((None, False, False))

  rows.append(["— This Week Events —", ""])
  row_styles.append(("DIVIDER", True, False))

  if this_events:
    for ev in this_events:
      left = f"{ev['date_label']} • {ev['market']} [{ev['severity']}]"
      right = f"{ev['event']} — {ev['action']}"
      rows.append([left, right])
      row_styles.append((ev["severity"], True, False))
  else:
    rows.append(["Mon-Fri • US/IND", "No major macro, expiry, or liquidity caution flags."])
    row_styles.append(("NORMAL", True, False))

  if warning:
    rows.append(["Calendar Sync Note", warning])
    row_styles.append(("NOTE", True, False))

  # Next Week Heads-Up section
  rows.append(["— Next Week Heads-Up —", next_banner])
  row_styles.append(("DIVIDER", True, True))

  if next_events:
    for ev in next_events[:4]:
      left = f"{ev['date_label']} • {ev['market']} [{ev['severity']}]"
      right = f"{ev['event']} — {ev['action']}"
      rows.append([left, right])
      row_styles.append((ev["severity"], True, False))
  else:
    rows.append(["Next Mon-Fri • US/IND", "No major scheduled macro/holiday alerts flagged yet."])
    row_styles.append(("NORMAL", False, False))

  return rows, row_styles


def write_mobile_calendar(spreadsheet, rows, row_styles):
  """Write weekly calendar cleanly into Mobile!A37:B... without disturbing A1:B36."""
  sheet = spreadsheet.worksheet(TAB_NAME)
  needed_rows = CALENDAR_START_ROW + len(rows) + 2
  clear_end_row = max(CALENDAR_MAX_ROW, needed_rows)
  if sheet.row_count < clear_end_row:
    sheet.add_rows(clear_end_row - sheet.row_count)

  sheet.batch_clear([f"A{CALENDAR_START_ROW}:B{clear_end_row}"])

  end_row = CALENDAR_START_ROW + len(rows) - 1
  sheet.update(
      range_name=f"A{CALENDAR_START_ROW}:B{end_row}",
      values=rows,
      value_input_option="USER_ENTERED",
  )

  # Reset formatting across the calendar zone before applying fresh row styles
  requests_list = [{
      "repeatCell": {
          "range": {
              "sheetId": sheet.id,
              "startRowIndex": CALENDAR_START_ROW - 1,
              "endRowIndex": clear_end_row,
              "startColumnIndex": 0,
              "endColumnIndex": 2,
          },
          "cell": {
              "userEnteredFormat": {
                  "backgroundColor": {"red": 1.0, "green": 1.0, "blue": 1.0},
                  "textFormat": {"bold": False},
                  "wrapStrategy": "WRAP",
                  "verticalAlignment": "MIDDLE",
              }
          },
          "fields": "userEnteredFormat(backgroundColor,textFormat.bold,wrapStrategy,verticalAlignment)",
      }
  }]

  for idx, (fill_key, bold_a, bold_b) in enumerate(row_styles):
    r0 = (CALENDAR_START_ROW - 1) + idx
    bg = SEVERITY_FILLS.get(fill_key, {"red": 1.0, "green": 1.0, "blue": 1.0})
    for col_idx, is_bold in ((0, bold_a), (1, bold_b)):
      requests_list.append({
          "repeatCell": {
              "range": {
                  "sheetId": sheet.id,
                  "startRowIndex": r0,
                  "endRowIndex": r0 + 1,
                  "startColumnIndex": col_idx,
                  "endColumnIndex": col_idx + 1,
              },
              "cell": {
                  "userEnteredFormat": {
                      "backgroundColor": bg,
                      "textFormat": {"bold": is_bold},
                      "wrapStrategy": "WRAP",
                      "verticalAlignment": "MIDDLE",
                  }
              },
              "fields": "userEnteredFormat(backgroundColor,textFormat.bold,wrapStrategy,verticalAlignment)",
          }
      })

  spreadsheet.batch_update({"requests": requests_list})
  print(f"Updated {TAB_NAME}!A{CALENDAR_START_ROW}:B{end_row} with {len(rows)} calendar rows.")


def resolve_reference_date():
  """Return TARGET_DATE env override (YYYY-MM-DD / DD/MM/YYYY) or current IST date."""
  raw = os.environ.get("TARGET_DATE", "").strip()
  if raw:
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
      try:
        return datetime.strptime(raw, fmt).date()
      except ValueError:
        continue
  return datetime.now(IST).date()


def main():
  creds_dict = json.loads(os.environ["GCP_CREDENTIALS"])
  gc = gspread.service_account_from_dict(creds_dict)
  spreadsheet = gc.open_by_key(os.environ["GSHEET_ID"])

  ref_date = resolve_reference_date()
  week_mon, week_fri, next_mon, next_fri = get_week_windows(ref_date)

  this_structural = detect_structural_events(week_mon, week_fri)
  next_structural = [
      ev for ev in detect_structural_events(next_mon, next_fri)
      if ev["severity"] in {"HIGH", "MED", "LOW-LIQ"}
  ]

  this_macro, next_macro, warning = fetch_macro_events_gemini(
      week_mon, week_fri, next_mon, next_fri
  )

  this_events = merge_and_sort_events(this_structural, this_macro)
  next_events = merge_and_sort_events(next_structural, next_macro)

  rows, row_styles = build_mobile_calendar_payload(
      this_events,
      next_events,
      week_mon,
      week_fri,
      next_mon,
      next_fri,
      format_run_timestamp(),
      warning=warning,
  )
  write_mobile_calendar(spreadsheet, rows, row_styles)


if __name__ == "__main__":
  main()
