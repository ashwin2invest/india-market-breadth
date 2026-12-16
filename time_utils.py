from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

IST = timezone(timedelta(hours=5, minutes=30), "IST")


def get_europe_tz():
  """Return Europe/Berlin timezone (auto-handles CET/CEST), with CET fallback."""
  try:
    return ZoneInfo("Europe/Berlin")
  except ZoneInfoNotFoundError:
    return timezone(timedelta(hours=1), "CET")


def format_run_timestamp(now_utc=None):
  """Format execution time as 'HH:MM:SS IST HH:MM:SS CET' (or CEST)."""
  now = now_utc or datetime.now(timezone.utc)
  ist_str = now.astimezone(IST).strftime("%H:%M:%S IST")
  eu_str = now.astimezone(get_europe_tz()).strftime("%H:%M:%S %Z")
  return f"{ist_str} {eu_str}"
