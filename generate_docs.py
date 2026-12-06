from datetime import datetime, timedelta, timezone
import os
import re


def read_file(path):
  if os.path.exists(path):
    with open(path, "r", encoding="utf-8") as f:
      return f.read()
  return ""


def extract_number(text, field_name, default="N/A"):
  pattern = (
      rf'"left":\s*"{re.escape(field_name)}"[^}}]+?"right":\s*([0-9_.]+)'
  )
  match = re.search(pattern, text)
  if match:
    raw = match.group(1).replace("_", "")
    try:
      val = float(raw)
      return f"{int(val):,}" if val.is_integer() else str(val)
    except ValueError:
      return raw
  return default


def extract_model(text, default="gemini-3.5-flash-lite"):
  match = re.search(r'model\s*=\s*["\']([^"\']+)["\']', text)
  return match.group(1) if match else default


def extract_crons(yml_text):
  return re.findall(r"cron:\s*['\"]([^'\"]+)['\"]", yml_text)


india_code = read_file("fetch_breadth.py")
us_code = read_file("fetch_us_breadth.py")
gappers_code = read_file("fetch_gappers.py")
daily_yml = read_file(".github/workflows/daily_run.yml")
gappers_yml = read_file(".github/workflows/morning_gappers.yml")

# Extract live parameters directly from your code
in_price = extract_number(india_code, "close", "10")
in_mcap = extract_number(india_code, "market_cap_basic", "5,000,000,000")
in_val = extract_number(india_code, "Value.Traded", "5,000,000")

us_price = extract_number(us_code, "close", "5")
us_mcap = extract_number(us_code, "market_cap_basic", "300,000,000")
us_val = extract_number(us_code, "Value.Traded", "10,000,000")

gap_price = extract_number(gappers_code, "close", "15")
gap_pct = extract_number(gappers_code, "gap", "2.2")
gap_vol = extract_number(gappers_code, "volume", "1,000,000")
ai_model = extract_model(gappers_code)

daily_crons = extract_crons(daily_yml)
morning_crons = extract_crons(gappers_yml)

ist = timezone(timedelta(hours=5, minutes=30))
updated_at = datetime.now(ist).strftime("%Y-%m-%d %H:%M IST")

md = f"""# Market Breadth & Pre-Market Gapper Automation

*Auto-generated directly from repository scripts & workflows • Last updated: **{updated_at}***

---

## 1. Automated Execution Schedule

| Workflow | File | Cron (UTC) | Local Market Time | Action Performed |
| :--- | :--- | :--- | :--- | :--- |
| **Morning India Gappers** | `morning_gappers.yml` | `{morning_crons[0] if morning_crons else '45 3 * * 1-5'}` | **09:15 IST** (Mon–Fri) | Scans NSE gappers, researches AI catalysts, appends to `Gappers` tab |
| **India Market Breadth** | `daily_run.yml` | `{daily_crons[0] if len(daily_crons) > 0 else '15 10 * * 1-5'}` | **15:45 IST** (Mon–Fri) | Logs 9 NSE breadth metrics to `Data` tab |
| **US Market Breadth** | `daily_run.yml` | `{daily_crons[1] if len(daily_crons) > 1 else '15 21 * * 1-5'}` | **16:15 EST** (Mon–Fri) | Logs 9 NYSE/NASDAQ breadth metrics to `US_Data` tab |
| **Missing-Entry Watchdog** | Google Apps Script | Daily Timer | **16:30 IST** (Mon–Fri) | Emails alert if today's `Data` row is missing (skips weekends) |

---

## 2. Daily Market Breadth Logger (`Data` & `US_Data` Tabs)

Both breadth scripts query TradingView's scanner API across 9 breadth dimensions: **Total Universe**, **Up 4%+**, **Down 4%+**, **Above 40 DMA**, **Above 20 EMA**, **Up 20%+ (1M)**, **Down 20%+ (1M)**, **Up 25%+ (3M)**, and **Down 25%+ (3M)**.

### Live Universe Liquidity Filters (Auto-Extracted from Code)

| Market | Script | Exchanges | Min Price | Min Market Cap | Min Daily Turnover (`Price × Vol`) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **India** | `fetch_breadth.py` | NSE | `> {in_price} INR` | `> {in_mcap} INR` | `> {in_val} INR` |
| **United States** | `fetch_us_breadth.py` | NYSE, NASDAQ | `> ${us_price}` | `> ${us_mcap}` | `> ${us_val}` |

---

## 3. Morning Pre-Market Gapper & AI Catalyst Scanner (`Gappers` Tab)

Every weekday morning at market open, `fetch_gappers.py` scans NSE equities, extracts **Symbol, Volume, Chg %, Industry, and Relative Volume**, and uses Google Search-grounded AI to summarize the opening catalyst.

* **Exchange & Asset Type:** `NSE` (`stock` only — ETFs excluded)
* **Minimum Price:** `> {gap_price} INR`
* **Minimum Opening Gap:** `> {gap_pct}%` (captures gap-ups even if intraday profit-booking pulls `Chg %` lower)
* **Minimum Volume:** `> {gap_vol}` shares
* **AI Research Model:** `{ai_model}` with live Google Search Grounding

---

## 4. Mobile Dashboard & Regime Rules (`Mobile` Tab)

The `Mobile` tab reads the bottom row (`COUNTA`) of `Data`, `US_Data`, and `Gappers` automatically:
* **Market Stages:** `WASHOUT` (`20 EMA < 15%`), `THRUST` (`Up 4%+ >= 250` IN / `500` US), `BOUNCE` (`20 EMA >= 30%` & `40 DMA < 40%`), `TREND` (`40 DMA >= 50%`), or `BREAKDOWN`.
* **Chop / Regime Quality Detector:** Compares today vs. yesterday (`COUNTA - 1`) to flag **Failed Follow-Through** (strong `Up 4%+` yesterday followed by falling `20 EMA %` today), **Ping-Pong Reversals**, or **Sideways Dead-Zones**.
"""

os.makedirs("docs", exist_ok=True)
with open("docs/index.md", "w", encoding="utf-8") as f:
  f.write(md)

print("Successfully generated docs/index.md")
