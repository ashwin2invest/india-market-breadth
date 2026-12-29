# India & US Market Breadth Automation

Automated pipeline that queries TradingView's stock scanner APIs, enriches morning NSE gappers with AI-researched catalysts via Google Gemini, writes structured data into Google Sheets, and publishes live architecture documentation to GitHub Pages.

---

## Architecture Overview

```text
TradingView Scanner API (India & US) & Macro Calendar
   ├── 08:30 IST (Mon)      ──▶ fetch_weekly_calendar.py (+ Gemini)──▶ Google Sheet: [Mobile!A37:B]
   ├── 14:00 IST (Mon–Fri) ──▶ fetch_gappers.py (+ Gemini Search) ──▶ Google Sheet: [IND-Gappers]
   ├── 14:50 IST (Mon–Fri) ──▶ fetch_ep_2b.py                     ──▶ Google Sheet: [IND-EP-2B]
   ├── 15:00 IST (Mon–Fri) ──▶ fetch_IND_MOM_bursts.py (+ Gemini) ──▶ Google Sheet: [IND-MOM-Bursts]
   ├── 15:05 IST (Mon–Fri) ──▶ fetch_gap_ep_mom.py (+ TV + Gemini)──▶ Google Sheet: [IND-Gap-EP-MOM]
   ├── 15:10 IST (Mon–Fri) ──▶ fetch_IND_RevBullish.py (+ Gemini) ──▶ Google Sheet: [IND-RevBullish]
   ├── 15:15 IST (Mon–Fri) ──▶ send_watchlist_email.py            ──▶ Email (IND-EP-2B, IND-Gappers, IND-MOM-Bursts & IND-RevBullish last 5)
   ├── 15:45 IST (Mon–Fri) ──▶ fetch_breadth.py                   ──▶ Google Sheet: [IND-Data]
   ├── 15:45 IST (Mon–Fri) ──▶ fetch_ind_10_percent.py            ──▶ Google Sheet: [IND-Study-10Per]
   ├── 16:15 EST (Mon–Fri) ──▶ fetch_us_breadth.py                ──▶ Google Sheet: [US-Data]
   └── 16:15 EST (Mon–Fri) ──▶ fetch_us_20_percent.py             ──▶ Google Sheet: [US-Study-20Per]
                                                                          │
                                                                          ▼
                                                                   Google Sheet: [Mobile]
                                                                 (Dashboard & Regime Rules)

Push to main (*.py / workflows) ──▶ update_docs.yml ──▶ generate_docs.py ──▶ GitHub Pages (docs/index.html)
```

---

## Scripts & Exact Roles

| Script | Target Tab | Data Source & Filters | Role |
| :--- | :--- | :--- | :--- |
| `fetch_breadth.py` | `IND-Data` | TradingView India (`NSE`)<br>`close > 10` INR, `market_cap_basic > 5,000,000,000` INR, `Value.Traded > 5,000,000` INR | Computes 9 daily NSE breadth counts and upserts today's IST (`UTC+5:30`) row in columns `A:K` (with `Run Time (IST / CET)` in `K`). |
| `fetch_us_breadth.py` | `US-Data` | TradingView America (`NYSE`, `NASDAQ`)<br>`close > 5` USD, `market_cap_basic > 300,000,000` USD, `Value.Traded > 10,000,000` USD | Computes the same 9 daily US breadth counts and upserts today's US Eastern (`UTC-5`) row in columns `A:K` (with `Run Time (IST / CET)` in `K`). |
| `fetch_gappers.py` | `IND-Gappers` | TradingView India (`NSE`, `type == "stock"`)<br>`close > 15` INR, `gap > 2.2%`, `volume > 1,000,000` shares (top 15 by volume) | Scans NSE gappers, queries `gemini-3.5-flash-lite` with Google Search grounding (`temperature=0.3`, caches same-day catalysts), replaces today's rows on re-runs, and sorts all rows newest-date-first (`Date desc, Volume desc`) with `Run Time (IST / CET)` in `H`. |
| `fetch_ep_2b.py` | `IND-EP-2B` | TradingView India (`NSE`, `type == "stock"`)<br>`close > 10` INR, `market_cap_basic > 5,000,000,000` INR, `change_from_open > 2.5%`, `Value.Traded > 700,000,000` INR (top 100 by `Value.Traded`) | Scans EP candidates, upserts 3 adjacent columns (`Symbol \| Industry \| Catalyst`, Row 1 = `YYYY-MM-DD \| IST/CET \| Catalyst`) sorted alphabetically by `Industry`, reuses recent <=80-word catalysts or queries `gemini-3.5-flash-lite` + Google Search, retains the latest 5 ISO weeks, applies per-week pastel fills, and builds a horizontal Industry bar chart under each week. |
| `fetch_IND_MOM_bursts.py` | `IND-MOM-Bursts` | TradingView India (`NSE`)<br>`close > 15` INR, `market_cap_basic >= 20,000,000,000` INR, `10% < Perf.W < 20%`, `Value.Traded\|1M > 100,000,000` INR, `average_volume_30d_calc > 100,000` | Extracts matching stocks & industries sorted A–Z by `Industry`, summarizes each main catalyst (<100 words) via `gemini-3.5-flash-lite` + Google Search, upserts 3 columns per `DD/MM/YYYY` date (Row 1 = Date + `IST / CET` run time, Row 2 = `Symbol \| Industry \| Catalyst`), and removes Week 1 after Week 3's Friday entry. |
| `fetch_gap_ep_mom.py` | `IND-Gap-EP-MOM`, `_Funds_Cache` (hidden) | Google Sheets (`&ge;2` of `IND-EP-2B`, `IND-Gappers`, `IND-MOM-Bursts`), TradingView (`volume`), Gemini Search (`MF + FII/FPI` count) | Finds today's stocks appearing in at least 2 of 3 scans (`GAP+EP+MOM` sorted first), fetches live TradingView volumes in 1 batch call, looks up Total MF + FII/FPI count via `funds_helper.py` (cached 15 days in `_Funds_Cache`), and keeps only current ISO week rows with same-day upsert. |
| `fetch_weekly_calendar.py` | `Mobile` (`A37:B`) | Deterministic calendar rules + Gemini Search (`FOMC`, `RBI MPC`, `CPI`, `NFP`, `PCE/PPI`, `NSE F&O Expiry`, holidays) | Builds a mobile-friendly weekly US & India swing caution calendar below US Breadth (`A37:B`) with overall risk posture banner, color-coded event rows, and a Next Week Heads-Up preview. |
| `fetch_IND_RevBullish.py` | `IND-RevBullish`, `_Funds_Cache` (hidden) | TradingView India (`NSE`)<br>`close > 20` INR, `ADRP >= 2%`, `Perf.W` `-20%` to `-4.5%`, `change_from_open` `-1%` to `1%`, `close * average_volume_90d_calc > 100,000,000` INR, `market_cap_basic >= 10,000,000,000` INR | Extracts `Funds` counts for all matching setups first (via `funds_helper.py`), summarizes each pullback catalyst (`<= 50–70` words) via `gemini-3.5-flash-lite` + Google Search only where `Funds > 70` (leaving `Catalyst` blank for the rest), sorts by `Funds` descending, upserts 3 columns per `DD/MM/YYYY` date (`Symbol \| Funds \| Catalyst`), and keeps only the current ISO week. |
| `funds_helper.py` | `_Funds_Cache` (hidden) | Shared helper module | Implements 15-day `_Funds_Cache` read/write and `gemini-3.5-flash-lite` + Google Search MF + FII/FPI fund-count lookup shared by `fetch_gap_ep_mom.py` and `fetch_IND_RevBullish.py`. |
| `fetch_ind_10_percent.py` | `IND-Study-10Per` | TradingView India (`NSE`)<br>`close > 10` INR, `volume\|1W > 100,000`, `Perf.W > 10` (Up) / `Perf.W < -10` (Down) | Counts NSE stocks up/down >10% over 1W via `weekly_movers_helper.py`, upserts today's IST row in `A:E` (positive counts in `B:C`, `=-C` helper in `D`, `Run Time` in `E`), and maintains a diverging stacked column chart (green Up above 0, red Down below 0). |
| `fetch_us_20_percent.py` | `US-Study-20Per` | TradingView America (`NASDAQ`, `NYSE`, `AMEX` [NYSE Arca])<br>`close > 3` USD, `volume\|1W > 100,000`, `Perf.W > 20` (Up) / `Perf.W < -20` (Down) | Counts US stocks up/down >20% over 1W via `weekly_movers_helper.py`, upserts today's US Eastern (`UTC-5`) row in `A:E` (`=-C` helper in `D`, `Run Time` in `E`), and maintains a diverging stacked column chart (green Up above 0, red Down below 0). |
| `weekly_movers_helper.py` | `IND-Study-10Per`, `US-Study-20Per` | Shared helper module | Implements TradingView count queries, `A:E` row upsert + column `D` formula backfill, and diverging stacked column chart creation/upgrade (`SHOW_ALL`). |
| `time_utils.py` | All sheet logger tabs | Shared timestamp helper | Formats execution timestamps as `HH:MM:SS IST HH:MM:SS CET` (auto-adjusting `CET`/`CEST` via `Europe/Berlin`). |
| `send_watchlist_email.py` | Reads `IND-EP-2B`, `IND-Gappers`, `IND-MOM-Bursts`, `IND-RevBullish` | Google Sheets (`IND-EP-2B`, `IND-MOM-Bursts`, `IND-RevBullish` last 5 date columns; `IND-Gappers` last 5 unique dates) | Deduplicates bare tickers under tab headings (`IND-EP-2B`, `IND-Gappers`, `IND-MOM-Bursts`, `IND-RevBullish`) as comma-separated lists and emails them via Gmail SMTP (`smtp.gmail.com:465` / `587`). |
| `generate_docs.py` | `docs/index.html` (GitHub Pages) | Parses `fetch_*.py`, `send_watchlist_email.py`, and `.github/workflows/*.yml` | Extracts filter thresholds, AI model name, and cron expressions via regex and generates a static HTML dashboard at `docs/index.html`. |

### Breadth Metrics Logged (`fetch_breadth.py` & `fetch_us_breadth.py`)
Both breadth scripts write the following 11 columns (`A` through `K`) using `USER_ENTERED` formatting:
1. **Date** (`YYYY-MM-DD`)
2. **Universe** (all symbols matching base filters)
3. **Up 4%+** (`change > 4`)
4. **Down 4%+** (`change < -4`)
5. **Above 40 DMA** (`close > SMA40`)
6. **Above 20 EMA** (`close > EMA20`)
7. **Up 20%+ (1M)** (`Perf.1M > 20`)
8. **Down 20%+ (1M)** (`Perf.1M < -20`)
9. **Up 25%+ (3M)** (`Perf.3M > 25`)
10. **Down 25%+ (3M)** (`Perf.3M < -25`)
11. **Run Time (IST / CET)** (`HH:MM:SS IST HH:MM:SS CET` or `CEST`)

---

## Google Sheet Tabs

The target spreadsheet (`GSHEET_ID`) contains ten active tabs (plus hidden `_Funds_Cache`):

1. **`IND-Data`** — Daily end-of-day NSE market breadth time series (columns `A:K`, with `Run Time (IST / CET)` in `K`), written by `fetch_breadth.py`. Also monitored by an external Google Apps Script Missing-Entry Watchdog (16:30 IST, Mon–Fri) that sends an email alert if today's row is missing.
2. **`US-Data`** — Daily end-of-day NYSE/NASDAQ market breadth time series (columns `A:K`, with `Run Time (IST / CET)` in `K`), written by `fetch_us_breadth.py`.
3. **`IND-Gappers`** — Morning NSE gap-up log written by `fetch_gappers.py` with 8 columns: Date (IST), Symbol, Volume, Change %, Industry, 10-Day Relative Volume, Gemini AI Catalyst Summary, and `Run Time (IST / CET)` in `H`.
4. **`IND-EP-2B`** — Horizontal 3-column-per-date matrix (`Symbol | Industry | Catalyst`) of high-turnover NSE Episodic Pivot stocks written by `fetch_ep_2b.py`. Row 1 stores `YYYY-MM-DD`, `IST / CET` run time, and `Catalyst`; rows 2+ list matching tickers grouped alphabetically by `Industry` with concise (<80-word) Gemini catalyst summaries. Retains the latest 5 ISO weeks, highlights each week in a distinct light pastel color, and displays a horizontal Industry bar chart (highest to lowest occurrence with bar labels) underneath each week.
5. **`IND-MOM-Bursts`** — Horizontal 3-column-per-date log (`DD/MM/YYYY` + `IST / CET` run time in Row 1; `Symbol`, `Industry`, `Catalyst` in Row 2) of NSE stocks gaining 10%–20% over 1W, maintained by `fetch_IND_MOM_bursts.py` with <100-word Gemini catalyst summaries and 2-week rolling retention (pruning Week 1 after Week 3's Friday entry).
6. **`IND-Gap-EP-MOM`** — Multi-scan confluence watchlist (`Symbol`, `Scans`, `Volume`, `Funds`, `Run Time (IST / CET)`, `Date` in `A:F`) of stocks appearing on the same day in at least 2 of 3 tabs (`IND-EP-2B`, `IND-Gappers`, `IND-MOM-Bursts`), maintained by `fetch_gap_ep_mom.py` with 15-day cached MF + FII/FPI counts (`_Funds_Cache`) and current-week-only retention.
7. **`IND-RevBullish`** — Horizontal 3-column-per-date pullback watchlist (`DD/MM/YYYY` + `IST / CET` run time in Row 1; `Symbol`, `Funds`, `Catalyst` in Row 2, sorted by `Funds` descending) of liquid NSE pullback candidates (`-4.5%` to `-20%` 1W), maintained by `fetch_IND_RevBullish.py` with 15-day cached MF + FII/FPI counts (`_Funds_Cache`), `<= 50–70`-word Gemini catalyst summaries generated only when `Funds > 70` (`Catalyst` left blank otherwise), and **1-week-only retention** (previous week deleted when the new ISO week begins). All matching symbols are included in `send_watchlist_email.py`.
8. **`IND-Study-10Per`** — Daily NSE 1-week ±10% movers count (`Date`, `Up 10%+ (1W)`, `Down 10%+ (1W)` in `A:C`, `=-C` helper in `D`, `Run Time (IST / CET)` in `E`) and embedded diverging stacked column chart (green Up bars above 0, red Down bars below 0) maintained by `fetch_ind_10_percent.py`.
9. **`US-Study-20Per`** — Daily US (NASDAQ, NYSE, NYSE Arca) 1-week ±20% movers count (`Date`, `Up 20%+ (1W)`, `Down 20%+ (1W)` in `A:C`, `=-C` helper in `D`, `Run Time (IST / CET)` in `E`) and embedded diverging stacked column chart maintained by `fetch_us_20_percent.py`.
10. **`Mobile`** — Mobile-friendly summary, regime dashboard (`A1:B35` driven by formulas reading `IND-Data` and `US-Data`), and weekly US/India swing caution calendar (`A37:B...` written by `fetch_weekly_calendar.py`):
   - **Market Stages**: `WASHOUT` (20 EMA < 15%), `THRUST` (Up 4%+ >= 250 IN / 500 US), `BOUNCE` (20 EMA >= 30% & 40 DMA < 40%), `TREND` (40 DMA >= 50%), or `BREAKDOWN`.
   - **Chop / Regime Quality Detector**: Compares today vs. yesterday (`COUNTA - 1`) to flag Failed Follow-Through (strong Up 4%+ yesterday followed by falling 20 EMA % today), Ping-Pong Reversals, or Sideways Dead-Zones.
   - **Weekly Swing Calendar (`A37:B...`)**: Clears and rewrites rows `37..85` cleanly with a Weekly Risk Posture summary, this week's US/India caution dates, and a Next Week Heads-Up preview.

---

## Upsert Logic (Preventing Duplicate Entries)

Re-running workflows manually (`workflow_dispatch`) or re-triggering on the same trading day updates today's data in place rather than creating duplicate rows or columns:

- **Row-Based Upsert (`IND-Data` via `fetch_breadth.py`, `US-Data` via `fetch_us_breadth.py`, `IND-Study-10Per` via `fetch_ind_10_percent.py`, `US-Study-20Per` via `fetch_us_20_percent.py`)**:
  1. Reads all existing dates in column A (`sheet.col_values(1)`).
  2. If `today_str` is already present, locates its 1-based row index (`existing_dates.index(today_str) + 1`) and overwrites the row in place (`A{row_num}:K{row_num}` for `IND-Data`/`US-Data`; `A{row_num}:E{row_num}` for `IND-Study-10Per`/`US-Study-20Per`) via `sheet.update(...)`.
  3. Otherwise, appends a new row at the bottom via `sheet.append_row(...)`.

- **Column-Based Upsert & 5-Week Rolling Window (`IND-EP-2B` via `fetch_ep_2b.py`)**:
  1. Reads Row 1 (`sheet.row_values(1)`) to locate date columns (handles 3-column `Symbol | Industry | Catalyst` blocks as well as legacy 1-column and 2-column blocks).
  2. Prunes columns older than the latest 5 ISO weeks (`deleteDimension`).
  3. Reuses valid `<= 80`-word catalysts from today's `IND-EP-2B` block, recent `IND-Gappers`, and `IND-MOM-Bursts` before calling Gemini; if `today_str` exists, overwrites/expands its 3-column block (`Symbol | Industry | Catalyst` in rows `1..101`, clearing stale rows first); otherwise appends a new 3-column block to the right.
  4. Re-applies per-week light pastel fills, writes weekly Industry counts into helper rows `250+`, and rebuilds each week's horizontal bar chart (ordered highest to lowest with occurrence data labels) underneath its columns.

- **Column-Based Upsert & 2-Week Retention (`IND-MOM-Bursts` via `fetch_IND_MOM_bursts.py`)**:
  1. Reads Row 1 `DD/MM/YYYY` headers to locate 3-column (`Symbol | Industry | Catalyst`) blocks.
  2. Reuses cached catalysts from today's block on same-day re-runs and overwrites today's 3 columns in place (or appends to the right).
  3. After Friday's entry of Week 3 (or if a 4th week begins), deletes Week 1's columns via `deleteDimension`, keeping the latest 2 weeks.

- **Column-Based Upsert & 1-Week Retention (`IND-RevBullish` via `fetch_IND_RevBullish.py`)**:
  1. Reads Row 1 `DD/MM/YYYY` headers to locate 3-column (`Symbol | Funds | Catalyst`) blocks.
  2. Deletes any block whose ISO week differs from `today_date`'s ISO week (`deleteDimension`), pruning the previous week automatically on Monday's first run.
  3. Reuses cached pullback catalysts from today's block (and 15-day `_Funds_Cache` entries) on same-day re-runs and overwrites today's 3 columns in place (clearing stale trailing rows first), or appends a new 3-column block to the right.

- **Current-Week Upsert & Weekly Pruning (`IND-Gap-EP-MOM` via `fetch_gap_ep_mom.py`)**:
  1. Reads `A2:F` and filters out any rows matching today's date (for same-day replacement) or any ISO week older than the current ISO week (cross-week pruning is skipped when `TARGET_DATE` is explicitly supplied for manual past-date testing).
  2. Appends today's confluence matches `[Symbol, Scans, Volume, Funds, Run Time, Date]` (sorted with 3/3 matches first) and rewrites `A1:F` cleanly.

- **Row-Based Upsert & Latest-First Sorting (`IND-Gappers` via `fetch_gappers.py`)**:
  - Replaces today's earlier rows on same-day re-runs (reusing cached catalysts for repeated symbols), then sorts the entire `IND-Gappers` table by **Date descending** (latest date at Row 2) and **Volume descending**.

---

## GitHub Actions Workflows

| Workflow File | Name | Triggers | Runs | Required Secrets |
| :--- | :--- | :--- | :--- | :--- |
| `.github/workflows/weekly_calendar.yml` | Weekly Swing Calendar | `cron: '0 3 * * 1'` (03:00 UTC / 08:30 IST, Monday), `workflow_dispatch` (optional `target_date`) | `fetch_weekly_calendar.py` | `GSHEET_ID`, `GCP_CREDENTIALS`, `GEMINI_API_KEY` |
| `.github/workflows/morning_gappers.yml` | Morning India Pre-Market Gappers | `cron: '30 8 * * 1-5'` (08:30 UTC / 14:00 IST, Mon–Fri), `workflow_dispatch` | `fetch_gappers.py` | `GSHEET_ID`, `GCP_CREDENTIALS`, `GEMINI_API_KEY` |
| `.github/workflows/watchlist_email.yml` | Daily TradingView Watchlist Email | `cron: '45 9 * * 1-5'` (09:45 UTC / 15:15 IST, Mon–Fri), `workflow_dispatch` | `send_watchlist_email.py` | `GSHEET_ID`, `GCP_CREDENTIALS`, `GMAIL_USER`, `GMAIL_APP_PASSWORD` |
| `.github/workflows/ind_mom_bursts.yml` | Fetch IND MOM Bursts 10-20 Per | `cron: '30 9 * * 1-5'` (09:30 UTC / 15:00 IST, Mon–Fri), `workflow_dispatch` | `fetch_IND_MOM_bursts.py` | `GSHEET_ID`, `GCP_CREDENTIALS`, `GEMINI_API_KEY` |
| `.github/workflows/gap_ep_mom.yml` | IND Gap EP MOM Confluence | `cron: '35 9 * * 1-5'` (09:35 UTC / 15:05 IST, Mon–Fri), `workflow_dispatch` (optional `target_date`) | `fetch_gap_ep_mom.py` | `GSHEET_ID`, `GCP_CREDENTIALS`, `GEMINI_API_KEY` |
| `.github/workflows/ind_rev_bullish.yml` | Fetch IND RevBullish | `cron: '40 9 * * 1-5'` (09:40 UTC / 15:10 IST, Mon–Fri), `workflow_dispatch` | `fetch_IND_RevBullish.py` | `GSHEET_ID`, `GCP_CREDENTIALS`, `GEMINI_API_KEY` |
| `.github/workflows/daily_run.yml` | Daily TradingView Breadth Logger | `cron: '20 9 * * 1-5'` (09:20 UTC / 14:50 IST, Mon–Fri)<br>`cron: '15 10 * * 1-5'` (10:15 UTC / 15:45 IST, Mon–Fri)<br>`cron: '15 21 * * 1-5'` (21:15 UTC / 16:15 EST / 17:15 EDT, Mon–Fri)<br>`workflow_dispatch` | **09:20 UTC or manual:** `fetch_ep_2b.py`<br>**10:15 UTC or manual:** `fetch_breadth.py`, `fetch_ind_10_percent.py`<br>**21:15 UTC or manual:** `fetch_us_breadth.py`, `fetch_us_20_percent.py` | `GSHEET_ID`, `GCP_CREDENTIALS`, `GEMINI_API_KEY` |
| `.github/workflows/update_docs.yml` | Auto-Update GitHub Pages Documentation | `push` to `main` modifying `*.py`, `.github/workflows/*.yml`, or `generate_docs.py`; `workflow_dispatch` | `generate_docs.py` -> deploys `docs/` to GitHub Pages | GitHub Pages permissions (`pages: write`, `id-token: write`) |

---

## Documentation Sync Rule (`generate_docs.py`)

**Always keep `generate_docs.py` in sync whenever filters, models, scripts, or schedules change.**

`update_docs.yml` automatically regenerates `docs/index.html` on pushes to `main` by running `generate_docs.py`, which inspects the codebase with specific regex and positional assumptions:
- **Filter extraction (`extract_number`)** matches `"left": "<field_name>"` followed by `"right": <number>` in `fetch_breadth.py`, `fetch_us_breadth.py`, `fetch_gappers.py`, `fetch_ep_2b.py`, `fetch_ind_10_percent.py`, `fetch_us_20_percent.py`, `fetch_IND_MOM_bursts.py`, and `fetch_IND_RevBullish.py` (with `MIN_DOLLAR_VOL_90D` matched directly by constant name).
- **Model extraction (`extract_model`)** searches `fetch_gappers.py`, `funds_helper.py`, `fetch_IND_RevBullish.py`, and `fetch_weekly_calendar.py` for `model = "..."`. If you rename filter fields, change filter structure, or add new scanner criteria, `generate_docs.py` will fall back to stale defaults or omit the new filter unless updated.
- **Cron extraction (`extract_crons`)** indexes `morning_crons[0]`, `daily_crons[0]`, and `daily_crons[1]` in order, while the **Local Market Time** labels (e.g., `09:15 IST`, `15:45 IST`, `16:15 EST`), script descriptions, and `Mobile` tab regime rules are hardcoded in the HTML template inside `generate_docs.py`.

Whenever you modify scanner filters, add/rename scripts or tabs, or adjust workflow cron expressions, update `generate_docs.py` in the same commit so the generated GitHub Pages documentation never drifts from production behavior.
