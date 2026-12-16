from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import json
import os
import re
import smtplib
import gspread

RECIPIENT_EMAIL = "ashwin2invest@gmail.com"
LOOKBACK_COUNT = 5


def extract_ind_ep_2b_symbols(spreadsheet, num_cols=LOOKBACK_COUNT):
  """Extract unique symbols from the latest N non-empty date columns in IND-EP-2B."""
  rows = spreadsheet.worksheet("IND-EP-2B").get_all_values()
  if not rows:
    return []

  header = rows[0]
  # Match YYYY-MM-DD headers only (ignores adjacent Run Time headers in Row 1)
  non_empty_cols = [
      idx
      for idx, val in enumerate(header)
      if re.fullmatch(r"\d{4}-\d{2}-\d{2}", val.strip())
  ]
  latest_cols = non_empty_cols[-num_cols:]

  seen = set()
  symbols = []
  # Iterate newest column to oldest so latest high-turnover picks appear first;
  # bound to rows 2..102 to ignore weekly summary tables placed further down.
  for col_idx in reversed(latest_cols):
    for row in rows[1:102]:
      if col_idx < len(row):
        sym = row[col_idx].strip()
        if sym and sym not in seen:
          seen.add(sym)
          symbols.append(sym)
  return symbols


def extract_gappers_symbols(spreadsheet, num_dates=LOOKBACK_COUNT):
  """Extract unique symbols from the latest N unique dates in Gappers (Col A=Date, Col B=Symbol)."""
  rows = spreadsheet.worksheet("Gappers").get_all_values()
  if not rows:
    return []

  # Skip optional header row if present
  start_idx = (
      1
      if rows
      and len(rows[0]) >= 2
      and rows[0][0].strip().lower() == "date"
      else 0
  )

  valid_rows = [
      (r[0].strip(), r[1].strip())
      for r in rows[start_idx:]
      if len(r) >= 2 and r[0].strip() and r[1].strip()
  ]
  latest_dates = list(dict.fromkeys(d for d, _ in reversed(valid_rows)))[:num_dates]

  seen = set()
  symbols = []
  for target_date in latest_dates:
    for date_str, sym in valid_rows:
      if date_str == target_date and sym not in seen:
        seen.add(sym)
        symbols.append(sym)

  return symbols


def format_email_body(ep_symbols, gapper_symbols):
  """Format comma-separated symbol lists under tab headings."""
  ep_line = ", ".join(ep_symbols) if ep_symbols else "None"
  gapper_line = ", ".join(gapper_symbols) if gapper_symbols else "None"
  return f"IND-EP-2B\n{ep_line}\n\nGappers\n{gapper_line}\n"


def send_email(subject, body):
  """Send plain-text email via Gmail SMTP (port 465 SSL with 587 STARTTLS fallback)."""
  gmail_user = os.environ.get("GMAIL_USER", "").strip()
  gmail_app_password = "".join(os.environ.get("GMAIL_APP_PASSWORD", "").split())
  recipient = os.environ.get("RECIPIENT_EMAIL", RECIPIENT_EMAIL).strip()

  if not gmail_user or not gmail_app_password:
    raise RuntimeError(
        "GMAIL_USER and GMAIL_APP_PASSWORD GitHub Secrets must both be set "
        "and non-empty (use a 16-character Google App Password)."
    )

  msg = EmailMessage()
  msg["Subject"] = subject
  msg["From"] = gmail_user
  msg["To"] = recipient
  msg.set_content(body)

  try:
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
      smtp.login(gmail_user, gmail_app_password)
      smtp.send_message(msg)
  except smtplib.SMTPServerDisconnected:
    with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as smtp:
      smtp.ehlo()
      smtp.starttls()
      smtp.ehlo()
      smtp.login(gmail_user, gmail_app_password)
      smtp.send_message(msg)


def main():
  creds_dict = json.loads(os.environ["GCP_CREDENTIALS"])
  gc = gspread.service_account_from_dict(creds_dict)
  spreadsheet = gc.open_by_key(os.environ["GSHEET_ID"])

  ep_symbols = extract_ind_ep_2b_symbols(spreadsheet)
  gapper_symbols = extract_gappers_symbols(spreadsheet)

  ist = timezone(timedelta(hours=5, minutes=30))
  today_str = datetime.now(ist).strftime("%Y-%m-%d")

  body = format_email_body(ep_symbols, gapper_symbols)
  subject = f"TradingView Watchlist ({today_str}) - IND-EP-2B & Gappers"
  send_email(subject, body)
  print(
      f"Sent watchlist email ({len(ep_symbols)} IND-EP-2B, "
      f"{len(gapper_symbols)} Gappers) for {today_str}."
  )


if __name__ == "__main__":
  main()
