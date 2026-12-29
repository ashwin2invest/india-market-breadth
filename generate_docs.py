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
ep_code = read_file("fetch_ep_2b.py")
ind10_code = read_file("fetch_ind_10_percent.py")
us20_code = read_file("fetch_us_20_percent.py")
daily_yml = read_file(".github/workflows/daily_run.yml")
gappers_yml = read_file(".github/workflows/morning_gappers.yml")
watchlist_yml = read_file(".github/workflows/watchlist_email.yml")
watchlist_code = read_file("send_watchlist_email.py")
mom_yml = read_file(".github/workflows/ind_mom_bursts.yml")
mom_code = read_file("fetch_IND_MOM_bursts.py")
confluence_yml = read_file(".github/workflows/gap_ep_mom.yml")
confluence_code = read_file("fetch_gap_ep_mom.py")
funds_code = read_file("funds_helper.py")
rev_yml = read_file(".github/workflows/ind_rev_bullish.yml")
rev_code = read_file("fetch_IND_RevBullish.py")
cal_yml = read_file(".github/workflows/weekly_calendar.yml")
cal_code = read_file("fetch_weekly_calendar.py")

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

ep_price = extract_number(ep_code, "close", "10")
ep_mcap = extract_number(ep_code, "market_cap_basic", "5,000,000,000")
ep_open_chg = extract_number(ep_code, "change_from_open", "2.5")
ep_val = extract_number(ep_code, "Value.Traded", "700,000,000")
ep_ai_model = extract_model(ep_code)

ind10_price = extract_number(ind10_code, "close", "10")
ind10_vol_1w = extract_number(ind10_code, "volume|1W", "100,000")
ind10_perf_w = extract_number(ind10_code, "Perf.W", "10")

us20_price = extract_number(us20_code, "close", "3")
us20_vol_1w = extract_number(us20_code, "volume|1W", "100,000")
us20_perf_w = extract_number(us20_code, "Perf.W", "20")

mom_price = extract_number(mom_code, "close", "15")
mom_mcap = extract_number(mom_code, "market_cap_basic", "20,000,000,000")
mom_val_1m = extract_number(mom_code, "Value.Traded|1M", "100,000,000")
mom_avg_vol = extract_number(mom_code, "average_volume_30d_calc", "100,000")
mom_perf_min = extract_number(mom_code, "Perf.W", "10")
mom_ai_model = extract_model(mom_code)

daily_crons = extract_crons(daily_yml)
morning_crons = extract_crons(gappers_yml)
watchlist_crons = extract_crons(watchlist_yml)
mom_crons = extract_crons(mom_yml)
confluence_crons = extract_crons(confluence_yml)
confluence_ai_model = extract_model(funds_code or confluence_code)
cache_ttl_match = re.search(r"CACHE_TTL_DAYS\s*=\s*(\d+)", funds_code or confluence_code)
cache_ttl_days = cache_ttl_match.group(1) if cache_ttl_match else "15"
rev_crons = extract_crons(rev_yml)
rev_price = extract_number(rev_code, "close", "20")
rev_adr = extract_number(rev_code, "ADRP", "2")
rev_mcap = extract_number(rev_code, "market_cap_basic", "10,000,000,000")
rev_val_90d_match = re.search(r"MIN_DOLLAR_VOL_90D\s*=\s*([0-9_]+)", rev_code)
rev_val_90d = (
    f"{int(rev_val_90d_match.group(1).replace('_', '')):,}"
    if rev_val_90d_match
    else "100,000,000"
)
rev_funds_match = re.search(r"MIN_FUNDS_FOR_CATALYST\s*=\s*(\d+)", rev_code)
rev_min_funds = rev_funds_match.group(1) if rev_funds_match else "70"
rev_perf_match = re.search(
    r'"left":\s*"Perf\.W"[^}]+?"right":\s*\[\s*([^,\]]+),\s*([^\]]+)\s*\]',
    rev_code,
)
rev_perf_low = rev_perf_match.group(1).strip() if rev_perf_match else "-20"
rev_perf_high = rev_perf_match.group(2).strip() if rev_perf_match else "-4.5"
rev_ai_model = extract_model(rev_code)
cal_crons = extract_crons(cal_yml)
cal_ai_model = extract_model(cal_code)
lookback_match = re.search(r"LOOKBACK_COUNT\s*=\s*(\d+)", watchlist_code)
watchlist_lookback = lookback_match.group(1) if lookback_match else "5"

ist = timezone(timedelta(hours=5, minutes=30))
updated_at = datetime.now(ist).strftime("%Y-%m-%d %H:%M IST")

html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Market Breadth &amp; Pre-Market Gapper Automation</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; line-height: 1.6; color: #1f2937; max-width: 900px; margin: 40px auto; padding: 0 20px; background: #f9fafb; }}
    .card {{ background: #ffffff; border: 1px solid #e5e7eb; border-radius: 10px; padding: 24px 28px; margin-bottom: 24px; box-shadow: 0 1px 3px rgba(0,0,0,0.04); }}
    h1 {{ font-size: 1.75rem; margin-top: 0; color: #111827; }}
    h2 {{ font-size: 1.25rem; color: #111827; border-bottom: 2px solid #f3f4f6; padding-bottom: 8px; margin-top: 0; }}
    .meta {{ color: #6b7280; font-size: 0.9rem; margin-bottom: 0; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 12px; font-size: 0.92rem; }}
    th, td {{ text-align: left; padding: 10px 12px; border-bottom: 1px solid #e5e7eb; }}
    th {{ background: #f3f4f6; font-weight: 600; color: #374151; }}
    code {{ background: #f3f4f6; padding: 2px 6px; border-radius: 4px; font-size: 0.88em; color: #b91c1c; }}
    ul {{ padding-left: 20px; margin: 8px 0 0; }}
    li {{ margin-bottom: 8px; }}
  </style>
</head>
<body>
  <div class="card">
    <h1>Market Breadth &amp; Pre-Market Gapper Automation</h1>
    <p class="meta">Auto-generated directly from repository scripts &amp; workflows &bull; Last updated: <strong>{updated_at}</strong></p>
  </div>

  <div class="card">
    <h2>1. Automated Execution Schedule</h2>
    <table>
      <thead>
        <tr><th>Workflow</th><th>File</th><th>Cron (UTC)</th><th>Local Market Time</th><th>Action Performed</th></tr>
      </thead>
      <tbody>
        <tr><td><strong>Weekly Swing Calendar</strong></td><td><code>weekly_calendar.yml</code></td><td><code>{cal_crons[0] if cal_crons else '0 3 * * 1'}</code></td><td><strong>08:30 IST</strong> (Every Mon)</td><td>Writes US &amp; India swing caution dates (this week + next week heads-up) into <code>Mobile!A37:B</code></td></tr>
        <tr><td><strong>Morning India Gappers</strong></td><td><code>morning_gappers.yml</code></td><td><code>{morning_crons[0] if morning_crons else '30 8 * * 1-5'}</code></td><td><strong>14:00 IST</strong> (Mon&ndash;Fri)</td><td>Scans NSE gappers, researches AI catalysts, appends to <code>IND-Gappers</code> tab</td></tr>
        <tr><td><strong>India IND-EP-2B Scanner</strong></td><td><code>daily_run.yml</code></td><td><code>{daily_crons[0] if len(daily_crons) > 0 else '20 9 * * 1-5'}</code></td><td><strong>14:50 IST</strong> (Mon&ndash;Fri)</td><td>Logs high-turnover EP symbols &amp; Industry bars into <code>IND-EP-2B</code> tab</td></tr>
        <tr><td><strong>Fetch IND MOM Bursts 10-20 Per</strong></td><td><code>ind_mom_bursts.yml</code></td><td><code>{mom_crons[0] if mom_crons else '30 9 * * 1-5'}</code></td><td><strong>15:00 IST</strong> (Mon&ndash;Fri)</td><td>Logs NSE 10&ndash;20% 1W momentum bursts &amp; AI catalysts to <code>IND-MOM-Bursts</code> tab</td></tr>
        <tr><td><strong>IND Gap EP MOM Confluence</strong></td><td><code>gap_ep_mom.yml</code></td><td><code>{confluence_crons[0] if confluence_crons else '35 9 * * 1-5'}</code></td><td><strong>15:05 IST</strong> (Mon&ndash;Fri)</td><td>Logs stocks in &ge;2 of 3 scans (<code>IND-EP-2B</code>, <code>IND-Gappers</code>, <code>IND-MOM-Bursts</code>) with TV volume &amp; MF+FII fund counts to <code>IND-Gap-EP-MOM</code></td></tr>
        <tr><td><strong>Fetch IND RevBullish</strong></td><td><code>ind_rev_bullish.yml</code></td><td><code>{rev_crons[0] if rev_crons else '40 9 * * 1-5'}</code></td><td><strong>15:10 IST</strong> (Mon&ndash;Fri)</td><td>Logs NSE bullish pullback setups ({rev_perf_high}% to {rev_perf_low}% 1W) sorted by MF+FII Funds desc &amp; AI pullback catalysts to <code>IND-RevBullish</code> tab (current ISO week only)</td></tr>
        <tr><td><strong>Daily Watchlist Email</strong></td><td><code>watchlist_email.yml</code></td><td><code>{watchlist_crons[0] if watchlist_crons else '45 9 * * 1-5'}</code></td><td><strong>15:15 IST</strong> (Mon&ndash;Fri)</td><td>Emails unique symbols from last {watchlist_lookback} columns/dates of <code>IND-EP-2B</code>, <code>IND-Gappers</code>, <code>IND-MOM-Bursts</code> &amp; <code>IND-RevBullish</code></td></tr>
        <tr><td><strong>India Market Breadth</strong></td><td><code>daily_run.yml</code></td><td><code>{daily_crons[1] if len(daily_crons) > 1 else '15 10 * * 1-5'}</code></td><td><strong>15:45 IST</strong> (Mon&ndash;Fri)</td><td>Logs 9 NSE breadth metrics to <code>IND-Data</code> tab</td></tr>
        <tr><td><strong>India 10% Weekly Movers</strong></td><td><code>daily_run.yml</code></td><td><code>{daily_crons[1] if len(daily_crons) > 1 else '15 10 * * 1-5'}</code></td><td><strong>15:45 IST</strong> (Mon&ndash;Fri)</td><td>Logs NSE 1W &plusmn;{ind10_perf_w}% counts &amp; diverging column chart to <code>IND-Study-10Per</code> tab</td></tr>
        <tr><td><strong>US Market Breadth</strong></td><td><code>daily_run.yml</code></td><td><code>{daily_crons[2] if len(daily_crons) > 2 else '15 21 * * 1-5'}</code></td><td><strong>16:15 EST</strong> (Mon&ndash;Fri)</td><td>Logs 9 NYSE/NASDAQ breadth metrics to <code>US-Data</code> tab</td></tr>
        <tr><td><strong>US 20% Weekly Movers</strong></td><td><code>daily_run.yml</code></td><td><code>{daily_crons[2] if len(daily_crons) > 2 else '15 21 * * 1-5'}</code></td><td><strong>16:15 EST</strong> (Mon&ndash;Fri)</td><td>Logs US 1W &plusmn;{us20_perf_w}% counts &amp; diverging column chart to <code>US-Study-20Per</code> tab</td></tr>
        <tr><td><strong>Missing-Entry Watchdog</strong></td><td>Google Apps Script</td><td>Daily Timer</td><td><strong>16:30 IST</strong> (Mon&ndash;Fri)</td><td>Emails alert if today's <code>IND-Data</code> row is missing (skips weekends)</td></tr>
      </tbody>
    </table>
  </div>

  <div class="card">
    <h2>2. Daily Market Breadth Logger (<code>IND-Data</code> &amp; <code>US-Data</code> Tabs)</h2>
    <p>Both breadth scripts query TradingView's scanner API across 9 dimensions: <strong>Total Universe</strong>, <strong>Up 4%+</strong>, <strong>Down 4%+</strong>, <strong>Above 40 DMA</strong>, <strong>Above 20 EMA</strong>, <strong>Up 20%+ (1M)</strong>, <strong>Down 20%+ (1M)</strong>, <strong>Up 25%+ (3M)</strong>, and <strong>Down 25%+ (3M)</strong>.</p>
    <table>
      <thead>
        <tr><th>Market</th><th>Script</th><th>Exchanges</th><th>Min Price</th><th>Min Market Cap</th><th>Min Daily Turnover</th></tr>
      </thead>
      <tbody>
        <tr><td><strong>India</strong></td><td><code>fetch_breadth.py</code></td><td>NSE</td><td><code>&gt; {in_price} INR</code></td><td><code>&gt; {in_mcap} INR</code></td><td><code>&gt; {in_val} INR</code></td></tr>
        <tr><td><strong>United States</strong></td><td><code>fetch_us_breadth.py</code></td><td>NYSE, NASDAQ</td><td><code>&gt; ${us_price}</code></td><td><code>&gt; ${us_mcap}</code></td><td><code>&gt; ${us_val}</code></td></tr>
      </tbody>
    </table>
  </div>

  <div class="card">
    <h2>3. Morning Pre-Market Gapper &amp; AI Catalyst Scanner (<code>IND-Gappers</code> Tab)</h2>
    <p>Upserts today&rsquo;s matches (replacing prior runs on the same day) and keeps all rows sorted by <strong>Date descending</strong> (latest at Row 2), then <strong>Volume descending</strong>.</p>
    <ul>
      <li><strong>Exchange &amp; Asset Type:</strong> <code>NSE</code> (<code>stock</code> only &mdash; ETFs excluded)</li>
      <li><strong>Minimum Price:</strong> <code>&gt; {gap_price} INR</code></li>
      <li><strong>Minimum Opening Gap:</strong> <code>&gt; {gap_pct}%</code> (captures gap-ups even if intraday profit-booking pulls <code>Chg %</code> lower)</li>
      <li><strong>Minimum Volume:</strong> <code>&gt; {gap_vol}</code> shares</li>
      <li><strong>AI Research Model:</strong> <code>{ai_model}</code> with live Google Search Grounding</li>
    </ul>
  </div>

  <div class="card">
    <h2>4. End-of-Day Episodic Pivot Scanner (<code>IND-EP-2B</code> Tab)</h2>
    <p>Executed at 14:50 IST by <code>fetch_ep_2b.py</code>, writing each trading date into three adjacent columns (<code>Symbol</code> | <code>Industry</code> | <code>Catalyst</code>, with Row 1 = <code>YYYY-MM-DD | Run Time | Catalyst</code>), grouped &amp; sorted alphabetically by <code>Industry</code> (then <code>Symbol</code>). Reuses recent short catalysts from <code>IND-Gappers</code>/<code>IND-MOM-Bursts</code> to save tokens, retains the latest 5 ISO weeks, highlights each week with a distinct light pastel color, and renders a horizontal bar chart of Industry occurrences beneath each week.</p>
    <ul>
      <li><strong>Exchange &amp; Asset Type:</strong> <code>NSE</code> (<code>stock</code> only &mdash; ETFs excluded)</li>
      <li><strong>Minimum Price:</strong> <code>&gt; {ep_price} INR</code></li>
      <li><strong>Minimum Market Cap:</strong> <code>&gt; {ep_mcap} INR</code></li>
      <li><strong>Minimum Change From Open:</strong> <code>&gt; {ep_open_chg}%</code></li>
      <li><strong>Minimum Daily Turnover (<code>Price &times; Vol</code>):</strong> <code>&gt; {ep_val} INR</code></li>
      <li><strong>AI Research Model:</strong> <code>{ep_ai_model}</code> with Google Search Grounding (concise &le; 60&ndash;80 word catalyst)</li>
    </ul>
  </div>

  <div class="card">
    <h2>5. Weekly Movers Scanners (<code>IND-Study-10Per</code> &amp; <code>US-Study-20Per</code> Tabs)</h2>
    <p>Executed at market close by <code>fetch_ind_10_percent.py</code> and <code>fetch_us_20_percent.py</code> (via <code>weekly_movers_helper.py</code>), upserting daily counts into <code>A:E</code> (with <code>D</code> holding <code>=-C</code> and <code>E</code> logging the <code>IST / CET(CEST)</code> run time) and maintaining diverging stacked column charts (green Up bars above 0, red Down bars below 0).</p>
    <table>
      <thead>
        <tr><th>Market</th><th>Script &amp; Tab</th><th>Exchanges</th><th>Min Price</th><th>Min Vol (1W)</th><th>Perf (1W)</th></tr>
      </thead>
      <tbody>
        <tr><td><strong>India</strong></td><td><code>fetch_ind_10_percent.py</code> &rarr; <code>IND-Study-10Per</code></td><td>NSE</td><td><code>&gt; {ind10_price} INR</code></td><td><code>&gt; {ind10_vol_1w}</code></td><td><code>&gt; {ind10_perf_w}%</code> / <code>&lt; -{ind10_perf_w}%</code></td></tr>
        <tr><td><strong>United States</strong></td><td><code>fetch_us_20_percent.py</code> &rarr; <code>US-Study-20Per</code></td><td>NASDAQ, NYSE, NYSE Arca (<code>AMEX</code>)</td><td><code>&gt; ${us20_price}</code></td><td><code>&gt; {us20_vol_1w}</code></td><td><code>&gt; {us20_perf_w}%</code> / <code>&lt; -{us20_perf_w}%</code></td></tr>
      </tbody>
    </table>
  </div>

  <div class="card">
    <h2>6. Mobile Dashboard &amp; Regime Rules (<code>Mobile</code> Tab)</h2>
    <ul>
      <li><strong>Market Stages:</strong> <code>WASHOUT</code> (20 EMA &lt; 15%), <code>THRUST</code> (Up 4%+ &ge; 250 IN / 500 US), <code>BOUNCE</code> (20 EMA &ge; 30% &amp; 40 DMA &lt; 40%), <code>TREND</code> (40 DMA &ge; 50%), or <code>BREAKDOWN</code>.</li>
      <li><strong>Chop / Regime Quality Detector:</strong> Compares today vs. yesterday (<code>COUNTA - 1</code>) to flag <strong>Failed Follow-Through</strong> (strong Up 4%+ yesterday followed by falling 20 EMA % today), <strong>Ping-Pong Reversals</strong>, or <strong>Sideways Dead-Zones</strong>.</li>
      <li><strong>Weekly Swing Caution Calendar (<code>Mobile!A37:B</code> via <code>fetch_weekly_calendar.py</code>):</strong> Hybrid engine combining deterministic calendar rules (Holiday Lull, Month/Quarter-End Rebalancing, Quad Witching / Monthly US OpEx, Thanksgiving Week, Tax-Loss Harvesting, Aug Doldrums, Peak Earnings) with <code>{cal_ai_model}</code> + Google Search Grounding for US &amp; India macro releases, FOMC/RBI MPC, NSE monthly F&amp;O expiry, and exchange holidays (current week + Next Week Heads-Up).</li>
    </ul>
  </div>
  <div class="card">
    <h2>7. Daily Watchlist Email (<code>send_watchlist_email.py</code>)</h2>
    <p>Runs at 15:15 IST (Mon&ndash;Fri) via Gmail SMTP and emails comma-separated bare symbols for direct TradingView watchlist import:</p>
    <ul>
      <li><strong><code>IND-EP-2B</code>:</strong> Deduplicates symbols across the latest <code>{watchlist_lookback}</code> non-empty date columns (newest column first).</li>
      <li><strong><code>IND-Gappers</code>:</strong> Deduplicates symbols across the latest <code>{watchlist_lookback}</code> unique dates in Column A (reading tickers from Column B).</li>
      <li><strong><code>IND-MOM-Bursts</code>:</strong> Deduplicates symbols across the latest <code>{watchlist_lookback}</code> <code>DD/MM/YYYY</code> date columns (newest column first).</li>
      <li><strong><code>IND-RevBullish</code>:</strong> Deduplicates symbols across the latest <code>{watchlist_lookback}</code> <code>DD/MM/YYYY</code> date columns (newest column first).</li>
    </ul>
  </div>
  <div class="card">
    <h2>8. NSE Momentum Bursts Scanner (<code>IND-MOM-Bursts</code> Tab)</h2>
    <p>Runs at 15:00 IST (Mon&ndash;Fri) via <code>fetch_IND_MOM_bursts.py</code>, writing 3 columns per date (Row 1 = <code>DD/MM/YYYY</code> + <code>IST / CET(CEST)</code> run timestamp in Cell 2, Row 2 = <code>Symbol | Industry | Catalyst</code>, sorted A&ndash;Z by <code>Industry</code>). Retains 2 full weeks and prunes Week 1 after Week 3&rsquo;s Friday entry.</p>
    <ul>
      <li><strong>Exchange:</strong> <code>NSE</code></li>
      <li><strong>Minimum Price:</strong> <code>&gt; {mom_price} INR</code></li>
      <li><strong>Minimum Market Cap:</strong> <code>&ge; {mom_mcap} INR</code></li>
      <li><strong>1M Value Traded (<code>Price &times; Vol, 1M</code>):</strong> <code>&gt; {mom_val_1m} INR</code></li>
      <li><strong>30D Average Volume:</strong> <code>&gt; {mom_avg_vol}</code> shares</li>
      <li><strong>Weekly Performance (<code>Perf, 1W</code>):</strong> <code>&gt; {mom_perf_min}%</code> and <code>&lt; 20%</code></li>
      <li><strong>AI Research Model:</strong> <code>{mom_ai_model}</code> with Google Search Grounding (&lt; 100-word summary)</li>
    </ul>
  </div>
  <div class="card">
    <h2>9. Daily Confluence Scanner (<code>IND-Gap-EP-MOM</code> Tab)</h2>
    <p>Runs at 15:05 IST (Mon&ndash;Fri) via <code>fetch_gap_ep_mom.py</code>, finding stocks present on the same day in at least 2 of the 3 tabs (<code>IND-EP-2B</code>, <code>IND-Gappers</code>, <code>IND-MOM-Bursts</code>; 3/3 matches sorted first). Retains current ISO week rows only (upserts today, prunes prior weeks), and supports an optional manual <code>target_date</code> input for testing past dates without disturbing current-week rows.</p>
    <ul>
      <li><strong>Columns:</strong> <code>Symbol | Scans | Volume | Funds | Run Time (IST / CET) | Date</code></li>
      <li><strong>Volume:</strong> Batched TradingView <code>india/scan</code> query across all matched tickers</li>
      <li><strong>Funds (MF + FII/FPI):</strong> <code>{confluence_ai_model}</code> with Google Search Grounding, cached for <code>{cache_ttl_days}</code> days in hidden tab <code>_Funds_Cache</code></li>
    </ul>
  </div>
  <div class="card">
    <h2>10. NSE RevBullish Pullback Scanner (<code>IND-RevBullish</code> Tab)</h2>
    <p>Runs at 15:10 IST (Mon&ndash;Fri) via <code>fetch_IND_RevBullish.py</code>, writing 3 columns per date (Row 1 = <code>DD/MM/YYYY</code> + <code>IST / CET(CEST)</code> run timestamp in Cell 2, Row 2 = <code>Symbol | Funds | Catalyst</code>, sorted by <code>Funds</code> descending then <code>Symbol</code> A&ndash;Z). Retains <strong>1 week only</strong> (current ISO week; prior weeks are pruned automatically when a new week begins) and replaces today&rsquo;s block on same-day re-runs.</p>
    <ul>
      <li><strong>Exchange:</strong> <code>NSE</code></li>
      <li><strong>Minimum Price:</strong> <code>&gt; {rev_price} INR</code></li>
      <li><strong>Minimum ADR % (<code>ADRP</code>):</strong> <code>&ge; {rev_adr}%</code></li>
      <li><strong>Weekly Pullback (<code>Perf, 1W</code>):</strong> <code>{rev_perf_low}% to {rev_perf_high}%</code></li>
      <li><strong>Intraday Tightness (<code>Chg from open</code>):</strong> <code>-1% to 1%</code></li>
      <li><strong>90D Turnover (<code>Price &times; avg vol, 90D</code>):</strong> <code>&gt; {rev_val_90d} INR</code></li>
      <li><strong>Minimum Market Cap:</strong> <code>&ge; {rev_mcap} INR</code></li>
      <li><strong>Funds &amp; AI Pullback Catalyst:</strong> Shares <code>{cache_ttl_days}</code>-day <code>_Funds_Cache</code> (via <code>funds_helper.py</code>) to resolve institutional fund counts first, then summarizes each pullback driver (&le;50&ndash;70 words) with <code>{rev_ai_model}</code> + Google Search Grounding only for stocks with <code>Funds &gt; {rev_min_funds}</code> (leaving <code>Catalyst</code> blank for all remaining stocks)</li>
    </ul>
  </div>
</body>
</html>
"""

os.makedirs("docs", exist_ok=True)
with open("docs/index.html", "w", encoding="utf-8") as f:
  f.write(html)

print("Successfully generated docs/index.html")
