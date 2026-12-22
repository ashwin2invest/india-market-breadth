from datetime import datetime
import json
import os
import re
import time
from google import genai
from google.genai import types
import gspread

CACHE_TAB_NAME = "_Funds_Cache"
CACHE_TTL_DAYS = 15


def parse_date_flex(text):
  """Parse YYYY-MM-DD or DD/MM/YYYY into a date object, or return None."""
  s = (text or "").strip()
  for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
    try:
      return datetime.strptime(s, fmt).date()
    except ValueError:
      continue
  return None


def get_or_create_cache_sheet(spreadsheet):
  """Get or create hidden _Funds_Cache sheet for quarterly fund count caching."""
  try:
    return spreadsheet.worksheet(CACHE_TAB_NAME)
  except getattr(gspread, "WorksheetNotFound", Exception):
    spreadsheet.batch_update({
        "requests": [{
            "addSheet": {
                "properties": {"title": CACHE_TAB_NAME, "hidden": True}
            }
        }]
    })
    cache_sheet = spreadsheet.worksheet(CACHE_TAB_NAME)
    cache_sheet.update(
        range_name="A1:C1",
        values=[["Symbol", "Funds", "Updated Date"]],
        value_input_option="USER_ENTERED",
    )
    return cache_sheet


def load_funds_cache(cache_sheet, today_date):
  """Load {symbol: funds_int} for entries verified within CACHE_TTL_DAYS."""
  rows = cache_sheet.get_all_values()
  cache = {}
  for row in rows[1:]:
    if len(row) < 3:
      continue
    sym = row[0].strip()
    updated = parse_date_flex(row[2])
    if not sym or updated is None:
      continue
    if (today_date - updated).days >= CACHE_TTL_DAYS:
      continue
    try:
      cache[sym] = int(row[1].strip())
    except ValueError:
      continue
  return cache


def load_all_cache_entries(cache_sheet):
  """Load all existing {symbol: (funds_int, updated_str)} entries from _Funds_Cache."""
  entries = {}
  for r in cache_sheet.get_all_values()[1:]:
    if len(r) >= 3 and r[0].strip():
      try:
        entries[r[0].strip()] = (int(r[1].strip()), r[2].strip())
      except ValueError:
        continue
  return entries


def save_funds_cache(cache_sheet, all_entries):
  """Persist updated {symbol: (funds_int, date_str)} entries to _Funds_Cache."""
  rows = [["Symbol", "Funds", "Updated Date"]]
  for sym in sorted(all_entries):
    funds_val, date_str = all_entries[sym]
    rows.append([sym, funds_val, date_str])
  cache_sheet.batch_clear([f"A1:C{max(len(rows) + 20, 200)}"])
  cache_sheet.update(
      range_name=f"A1:C{len(rows)}",
      values=rows,
      value_input_option="USER_ENTERED",
  )


def fetch_funds_count_gemini(ai_client, symbol):
  """Query Gemini with Google Search grounding for Total MF + FII/FPI count as compact JSON."""
  prompt = (
      f"For Indian NSE stock {symbol}, find the latest quarterly shareholding "
      "count of Mutual Fund (MF) schemes and FII/FPI investors. "
      'Reply ONLY with compact JSON: {"mf": <int>, "fii": <int>, "total": <int>} '
      "where total = mf + fii."
  )
  try:
    response = ai_client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            temperature=0.0,
            max_output_tokens=128,
        ),
    )
    raw = (response.text or "").strip()
    match = re.search(r"\{.*?\}", raw, re.S)
    if not match:
      return None
    data = json.loads(match.group(0))
    if "total" in data and data["total"] is not None:
      return int(data["total"])
    if "mf" in data and "fii" in data:
      return int(data["mf"]) + int(data["fii"])
  except Exception:
    return None
  return None


def resolve_funds_map(spreadsheet, symbols, today_date, ai_client=None):
  """Return ({symbol: funds_or_na}, ai_client) using 15-day _Funds_Cache + Gemini."""
  today_iso = today_date.strftime("%Y-%m-%d")
  cache_sheet = get_or_create_cache_sheet(spreadsheet)
  fresh_cache = load_funds_cache(cache_sheet, today_date)
  all_cache_entries = load_all_cache_entries(cache_sheet)

  funds_map = {}
  cache_dirty = False
  for sym in symbols:
    if sym in fresh_cache:
      funds_map[sym] = fresh_cache[sym]
      continue
    if ai_client is None:
      ai_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    val = fetch_funds_count_gemini(ai_client, sym)
    if val is not None:
      funds_map[sym] = val
      all_cache_entries[sym] = (val, today_iso)
      cache_dirty = True
    else:
      funds_map[sym] = "N/A"
    time.sleep(2)

  if cache_dirty:
    save_funds_cache(cache_sheet, all_cache_entries)

  return funds_map, ai_client
