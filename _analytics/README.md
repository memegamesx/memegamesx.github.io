# Weekly analytics fetch

`.github/workflows/weekly-analytics.yml` runs `fetch.py` every Sunday at 09:17 Riyadh
(and on demand from the Actions tab). It writes `analytics.json` as the
`weekly-analytics` workflow artifact (kept 8 days). The Sunday social report
downloads that artifact. Instagram still comes from Windsor.ai.

Folders starting with `_` are not published by GitHub Pages.

## Secrets (Settings → Secrets and variables → Actions)

| Secret | Where it comes from |
|---|---|
| `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN` | Run `python3 _analytics/youtube_auth.py <client_secret.json>` on the Mac, sign in with the channel's Brand Account. The OAuth app must be **In production**, or the token dies after 7 days. Scopes are read-only. |
| `ASC_KEY_ID`, `ASC_ISSUER_ID` | App Store Connect → Users and Access → Integrations → App Store Connect API → Team Keys. Use a key with **Admin** access for the one-time setup run; later runs only read. |
| `ASC_PRIVATE_KEY` | Full contents of the downloaded `AuthKey_XXXX.p8`, including the BEGIN/END lines. |
| `ASC_VENDOR_NUMBER` | App Store Connect → Payments and Financial Reports (top-left number). |

## First run

Actions → Weekly analytics fetch → Run workflow → tick **create_asc_requests**.
That creates Apple's ONGOING analytics report request for each app (Apple
needs this once; first data arrives 1–2 days later). Sales & Trends downloads
work immediately.

## What's in analytics.json

- `youtube`: per-video stats for last 30 days / this week / last week, daily channel
  totals, views by country, channel snapshot, titles + publish times + language.
- `app_store_sales`: daily first-time downloads, redownloads, updates, IAP per app;
  first downloads by country.
- `app_store_analytics`: impressions, product page views, downloads by source,
  installs/deletions, sessions (once Apple starts producing them).
- `errors`: any section that failed, with the reason.
