#!/usr/bin/env python3
"""Weekly analytics fetcher for Meme Games.

Pulls YouTube Analytics + YouTube Data API and App Store Connect
(Sales & Trends + Analytics Reports) and writes one JSON file.
Read-only except for one opt-in step: when ASC_CREATE_REQUESTS=1 it creates
an ONGOING Analytics Report Request for each app that has none (a one-time
setup Apple requires before analytics reports exist).

Every section is isolated: a failure is recorded under "errors" and the rest
still runs. Secrets are never printed.

Env:
  YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN
  ASC_KEY_ID, ASC_ISSUER_ID, ASC_PRIVATE_KEY (contents of the .p8), ASC_VENDOR_NUMBER
  OUT (default analytics.json), ASC_CREATE_REQUESTS (0/1)
"""
import csv
import datetime as dt
import gzip
import io
import json
import os
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict

TODAY = dt.date.today()
OUT = {"generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "errors": {}}


def http(method, url, headers=None, data=None, raw=False):
    req = urllib.request.Request(url, method=method, headers=headers or {}, data=data)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            body = r.read()
            return body if raw else json.loads(body or b"{}")
    except urllib.error.HTTPError as e:
        detail = e.read()[:500].decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {e.code} {method} {url.split('?')[0]}: {detail}") from None


def section(name):
    def wrap(fn):
        def run(*a, **k):
            try:
                return fn(*a, **k)
            except Exception as e:  # noqa: BLE001
                OUT["errors"][name] = f"{type(e).__name__}: {e}"
                print(f"[{name}] FAILED: {e}", file=sys.stderr)
                traceback.print_exc(limit=1)
        return run
    return wrap


# ---------------------------------------------------------------- YouTube
def yt_token():
    data = urllib.parse.urlencode({
        "client_id": os.environ["YT_CLIENT_ID"],
        "client_secret": os.environ["YT_CLIENT_SECRET"],
        "refresh_token": os.environ["YT_REFRESH_TOKEN"],
        "grant_type": "refresh_token",
    }).encode()
    return http("POST", "https://oauth2.googleapis.com/token", data=data,
                headers={"Content-Type": "application/x-www-form-urlencoded"})["access_token"]


def yt_report(tok, start, end, metrics, dimensions=None, sort=None, max_results=None, filters=None):
    q = {"ids": "channel==MINE", "startDate": str(start), "endDate": str(end), "metrics": metrics}
    if dimensions:
        q["dimensions"] = dimensions
    if sort:
        q["sort"] = sort
    if max_results:
        q["maxResults"] = max_results
    if filters:
        q["filters"] = filters
    url = "https://youtubeanalytics.googleapis.com/v2/reports?" + urllib.parse.urlencode(q)
    r = http("GET", url, headers={"Authorization": f"Bearer {tok}"})
    cols = [h["name"] for h in r.get("columnHeaders", [])]
    return [dict(zip(cols, row)) for row in r.get("rows", []) or []]


def yt_report_safe(tok, start, end, metrics, **kw):
    """engagedViews is newer; drop it if the API rejects it."""
    try:
        return yt_report(tok, start, end, metrics, **kw)
    except RuntimeError as e:
        if "engagedViews" in metrics and "HTTP 400" in str(e):
            m = ",".join(x for x in metrics.split(",") if x != "engagedViews")
            return yt_report(tok, start, end, m, **kw)
        raise


@section("youtube")
def youtube():
    if not os.environ.get("YT_REFRESH_TOKEN"):
        raise RuntimeError("YT_* secrets not set")
    tok = yt_token()
    end = TODAY
    windows = {
        "last_30d": (end - dt.timedelta(days=30), end),
        "this_week": (end - dt.timedelta(days=7), end - dt.timedelta(days=1)),
        "last_week": (end - dt.timedelta(days=14), end - dt.timedelta(days=8)),
    }
    vid_metrics = ("views,engagedViews,estimatedMinutesWatched,averageViewDuration,"
                   "averageViewPercentage,likes,shares,subscribersGained")
    y = {"windows": {k: [str(a), str(b)] for k, (a, b) in windows.items()}, "per_video": {}}
    for name, (a, b) in windows.items():
        y["per_video"][name] = yt_report_safe(tok, a, b, vid_metrics, dimensions="video",
                                              sort="-views", max_results=200)
    y["daily"] = yt_report_safe(tok, end - dt.timedelta(days=35), end,
                                "views,engagedViews,estimatedMinutesWatched,subscribersGained,subscribersLost",
                                dimensions="day", sort="day")
    y["country_this_week"] = yt_report(tok, *windows["this_week"], "views,estimatedMinutesWatched",
                                       dimensions="country", sort="-views", max_results=25)
    y["country_last_week"] = yt_report(tok, *windows["last_week"], "views,estimatedMinutesWatched",
                                       dimensions="country", sort="-views", max_results=25)
    y["last_date_with_data"] = max((r["day"] for r in y["daily"] if r.get("views")), default=None)

    auth = {"Authorization": f"Bearer {tok}"}
    ch = http("GET", "https://www.googleapis.com/youtube/v3/channels?part=statistics,snippet&mine=true",
              headers=auth)
    if ch.get("items"):
        it = ch["items"][0]
        y["channel"] = {"title": it["snippet"]["title"], **it["statistics"]}

    ids = sorted({r["video"] for rows in y["per_video"].values() for r in rows})
    meta = {}
    for i in range(0, len(ids), 50):
        url = ("https://www.googleapis.com/youtube/v3/videos?part=snippet,status,contentDetails&id="
               + ",".join(ids[i:i + 50]))
        for it in http("GET", url, headers=auth).get("items", []):
            s = it["snippet"]
            meta[it["id"]] = {
                "title": s.get("title"),
                "published_at": s.get("publishedAt"),
                "language": s.get("defaultAudioLanguage") or s.get("defaultLanguage"),
                "privacy_status": it.get("status", {}).get("privacyStatus"),
                "duration": it.get("contentDetails", {}).get("duration"),
            }
    y["videos"] = meta
    OUT["youtube"] = y
    print(f"[youtube] ok: {len(ids)} videos, {len(y['daily'])} days")


# ------------------------------------------------------- App Store Connect
ASC = "https://api.appstoreconnect.apple.com"


def asc_headers():
    import jwt  # PyJWT
    key = os.environ["ASC_PRIVATE_KEY"].replace("\\n", "\n")
    now = int(time.time())
    token = jwt.encode({"iss": os.environ["ASC_ISSUER_ID"], "iat": now, "exp": now + 1100,
                        "aud": "appstoreconnect-v1"}, key, algorithm="ES256",
                       headers={"kid": os.environ["ASC_KEY_ID"], "typ": "JWT"})
    return {"Authorization": f"Bearer {token}"}


def asc_get_all(path, params=None):
    url = ASC + path + ("?" + urllib.parse.urlencode(params) if params else "")
    out = []
    while url:
        r = http("GET", url, headers=asc_headers())
        out += r.get("data", [])
        url = r.get("links", {}).get("next")
    return out


def tsv_rows(blob):
    try:
        blob = gzip.decompress(blob)
    except OSError:
        pass
    return list(csv.DictReader(io.StringIO(blob.decode("utf-8", "replace")), delimiter="\t"))


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


@section("app_store_apps")
def asc_apps():
    apps = asc_get_all("/v1/apps", {"fields[apps]": "name,bundleId", "limit": 200})
    OUT["app_store_apps"] = {a["id"]: a["attributes"] for a in apps}
    return apps


@section("app_store_sales")
def asc_sales():
    """Daily Sales & Trends SUMMARY for the last 15 days (Apple lags ~1 day)."""
    vendor = os.environ["ASC_VENDOR_NUMBER"]
    agg = defaultdict(lambda: defaultdict(float))
    by_country = defaultdict(lambda: defaultdict(float))
    days_ok, days_missing = [], []
    for back in range(1, 16):
        d = TODAY - dt.timedelta(days=back)
        q = {"filter[frequency]": "DAILY", "filter[reportType]": "SALES",
             "filter[reportSubType]": "SUMMARY", "filter[vendorNumber]": vendor,
             "filter[reportDate]": str(d), "filter[version]": "1_1"}
        try:
            blob = http("GET", ASC + "/v1/salesReports?" + urllib.parse.urlencode(q),
                        headers={**asc_headers(), "Accept": "application/a-gzip"}, raw=True)
        except RuntimeError as e:
            if "HTTP 404" in str(e):  # no report (not ready, or zero activity)
                days_missing.append(str(d))
                continue
            raise
        days_ok.append(str(d))
        for r in tsv_rows(blob):
            pt = (r.get("Product Type Identifier") or "").strip()
            units = num(r.get("Units"))
            kind = ("download" if pt in ("1", "1F", "1T", "1E", "1EP", "1EU", "F1") else
                    "redownload" if pt in ("3", "3F", "3T", "F3") else
                    "update" if pt in ("7", "7F", "7T", "F7") else
                    "iap" if pt.startswith("IA") or pt in ("FI1",) else pt or "other")
            title = r.get("Parent Identifier") or r.get("Title") if kind == "iap" else r.get("Title")
            k = (str(d), title or "?", kind)
            agg[k]["units"] += units
            agg[k]["proceeds"] += num(r.get("Developer Proceeds")) * units
            if kind == "download":
                by_country[(r.get("Title") or "?", r.get("Country Code") or "?")][str(d)] += units
    OUT["app_store_sales"] = {
        "days_with_report": sorted(days_ok),
        "days_without_report": sorted(days_missing),
        "note": "proceeds are in each row's own currency summed naively; units are reliable",
        "daily": [{"date": k[0], "app": k[1], "type": k[2], **v} for k, v in sorted(agg.items())],
        "first_downloads_by_country": [{"app": k[0], "country": k[1], "by_date": dict(v),
                                        "total": sum(v.values())}
                                       for k, v in sorted(by_country.items(),
                                                          key=lambda kv: -sum(kv[1].values()))],
    }
    print(f"[sales] ok: {len(days_ok)} days")


WANTED_REPORTS = {
    "App Store Discovery and Engagement Standard",
    "App Downloads Standard",
    "App Store Installation and Deletion Standard",
    "App Sessions Standard",
}
GROUP_KEYS = ["Date", "App Name", "Event", "Download Type", "Source Type", "Page Type",
              "Source Info", "Device"]


@section("app_store_analytics")
def asc_analytics(apps):
    create = os.environ.get("ASC_CREATE_REQUESTS") == "1"
    since = TODAY - dt.timedelta(days=15)
    result = {"requests_created": [], "apps_without_request": [], "reports": {}}
    for app in apps or []:
        app_id, app_name = app["id"], app["attributes"]["name"]
        reqs = [r for r in asc_get_all(f"/v1/apps/{app_id}/analyticsReportRequests")
                if r["attributes"].get("accessType") == "ONGOING"
                and not r["attributes"].get("stoppedDueToInactivity")]
        if not reqs:
            if create:
                body = json.dumps({"data": {"type": "analyticsReportRequests",
                                            "attributes": {"accessType": "ONGOING"},
                                            "relationships": {"app": {"data": {"type": "apps", "id": app_id}}}}}).encode()
                http("POST", ASC + "/v1/analyticsReportRequests", data=body,
                     headers={**asc_headers(), "Content-Type": "application/json"})
                result["requests_created"].append(app_name)
            else:
                result["apps_without_request"].append(app_name)
            continue
        for rep in asc_get_all(f"/v1/analyticsReportRequests/{reqs[0]['id']}/reports"):
            rname = rep["attributes"].get("name")
            if rname not in WANTED_REPORTS:
                continue
            agg = defaultdict(lambda: defaultdict(float))
            terr = defaultdict(float)
            insts = asc_get_all(f"/v1/analyticsReports/{rep['id']}/instances",
                                {"filter[granularity]": "DAILY"})
            for inst in insts:
                pdate = inst["attributes"].get("processingDate")
                if not pdate or dt.date.fromisoformat(pdate) < since:
                    continue
                for seg in asc_get_all(f"/v1/analyticsReportInstances/{inst['id']}/segments"):
                    blob = http("GET", seg["attributes"]["url"], raw=True)  # pre-signed URL, no auth
                    for r in tsv_rows(blob):
                        if r.get("Date") and dt.date.fromisoformat(r["Date"][:10]) < since:
                            continue
                        key = tuple((g, r.get(g)) for g in GROUP_KEYS if r.get(g) not in (None, ""))
                        for m in ("Counts", "Unique Counts", "Sessions", "Total Session Duration",
                                  "Unique Devices"):
                            if m in r:
                                agg[key][m] += num(r[m])
                        if r.get("Territory"):
                            terr[r["Territory"] + " | " + (r.get("Event") or r.get("Download Type") or "")] += num(r.get("Counts"))
            result["reports"].setdefault(rname, {})[app_name] = {
                "rows": [{**dict(k), **v} for k, v in sorted(agg.items())],
                "top_territories": dict(sorted(terr.items(), key=lambda kv: -kv[1])[:40]),
            }
    OUT["app_store_analytics"] = result
    print(f"[analytics] ok: {sum(len(v) for v in result['reports'].values())} app-reports")


def main():
    youtube()
    if os.environ.get("ASC_KEY_ID"):
        apps = asc_apps()
        if os.environ.get("ASC_VENDOR_NUMBER"):
            asc_sales()
        else:
            OUT["errors"]["app_store_sales"] = "ASC_VENDOR_NUMBER not set"
        asc_analytics(apps)
    else:
        OUT["errors"]["app_store"] = "ASC_* secrets not set"
    path = os.environ.get("OUT", "analytics.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(OUT, f, ensure_ascii=False, indent=1)
    print(f"wrote {path}; errors: {list(OUT['errors'])}")


if __name__ == "__main__":
    main()
