#!/usr/bin/env python3
"""One-time: get a YouTube refresh token with READ-ONLY analytics scopes.

Run on your Mac (not in CI):
    python3 youtube_auth.py ~/Documents/youtube-api/client_secret.json

It opens a browser, you sign in with the channel's Brand Account, and it
prints YT_CLIENT_ID / YT_CLIENT_SECRET / YT_REFRESH_TOKEN to paste into
GitHub > Settings > Secrets and variables > Actions. Nothing is saved.

Important: in Google Cloud Console > OAuth consent screen, the app must be
"In production" (not "Testing"), otherwise the refresh token expires after 7 days.
"""
import http.server
import json
import secrets
import sys
import threading
import urllib.parse
import urllib.request
import webbrowser

SCOPES = ("https://www.googleapis.com/auth/yt-analytics.readonly "
          "https://www.googleapis.com/auth/youtube.readonly")


def main(path):
    cfg = json.load(open(path))
    cfg = cfg.get("installed") or cfg.get("web")
    cid, csec = cfg["client_id"], cfg["client_secret"]
    state = secrets.token_urlsafe(16)
    got = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if q.get("state", [""])[0] == state and "code" in q:
                got["code"] = q["code"][0]
                msg = "Done. You can close this tab."
            else:
                msg = "Missing code or wrong state."
            self.send_response(200)
            self.end_headers()
            self.wfile.write(msg.encode())

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    redirect = f"http://127.0.0.1:{srv.server_port}"
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": cid, "redirect_uri": redirect, "response_type": "code",
        "scope": SCOPES, "access_type": "offline", "prompt": "consent", "state": state})
    t = threading.Thread(target=srv.handle_request)
    t.start()
    print("Opening browser… if it doesn't open, visit:\n" + url)
    webbrowser.open(url)
    t.join()
    if "code" not in got:
        sys.exit("No authorization code received.")
    data = urllib.parse.urlencode({"code": got["code"], "client_id": cid, "client_secret": csec,
                                   "redirect_uri": redirect, "grant_type": "authorization_code"}).encode()
    tok = json.load(urllib.request.urlopen("https://oauth2.googleapis.com/token", data=data))
    if "refresh_token" not in tok:
        sys.exit("No refresh_token returned. Remove the app's access at "
                 "myaccount.google.com/permissions and run again.")
    print("\nAdd these three as GitHub Actions secrets:\n")
    print("YT_CLIENT_ID     =", cid)
    print("YT_CLIENT_SECRET =", csec)
    print("YT_REFRESH_TOKEN =", tok["refresh_token"])


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
