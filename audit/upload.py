#!/usr/bin/env python3
"""upload.py — "Shrunk History uploader": uploads approved Shorts to the Shrunk History channel
through the YouTube Data API v3 (videos.insert, youtube.upload scope only). Stdlib only.

    python3 upload.py auth [--no-browser]          # one-time: browser consent -> refresh token
    python3 upload.py run runs/2026-12-01-arecibo [--publish-at 2026-12-01T17:00:00+01:00]

Setup: Google Cloud project -> enable "YouTube Data API v3" -> OAuth client (Desktop app)
-> save the JSON to ~/.config/diorama/client_secret.json (mode 600). Then `python3 upload.py auth`.
The refresh token is written to ~/.config/diorama/youtube-token.json (mode 600); delete it, or
revoke access in the Google Account, to end access.

Quota: an upload costs 1600 of the default 10,000 units/day (max 6/day).
Unverified API projects can only upload PRIVATE videos until the project passes Google's audit;
uploads therefore default to private, and `--publish-at` only takes effect after the audit.
Videos are flagged containsSyntheticMedia=false: the footage is stylized animation and the
narrator is a stock synthetic voice, not a real person, so YouTube's altered-content
disclosure (realistic people/places/events) does not apply. Revisit if a format ever gets realistic.
"""
import http.server, json, os, socketserver, sys, threading, urllib.parse, urllib.request, webbrowser

CFG = os.path.expanduser("~/.config/diorama")
SECRET = os.path.join(CFG, "client_secret.json")
TOKEN = os.path.join(CFG, "youtube-token.json")
SCOPE = "https://www.googleapis.com/auth/youtube.upload"


def client():
    d = json.load(open(SECRET))
    d = d.get("installed") or d.get("web") or d
    return d["client_id"], d["client_secret"]


def post_form(url, data):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def auth():
    cid, sec = client()
    code_box = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if "code" in q:
                code_box["code"] = q["code"][0]
            elif "error" in q:
                code_box["error"] = q["error"][0]
            self.send_response(200); self.end_headers()
            self.wfile.write(b"diorama: authorised, you can close this tab." if "code" in q else b"diorama: waiting")

        def log_message(self, *a):
            pass

    with socketserver.TCPServer(("127.0.0.1", 0), H) as srv:
        redirect = f"http://127.0.0.1:{srv.server_address[1]}"
        url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
            "client_id": cid, "redirect_uri": redirect, "response_type": "code", "scope": SCOPE,
            "access_type": "offline", "prompt": "consent"})
        print("consent URL:\n", url, flush=True)
        if "--no-browser" not in sys.argv:
            webbrowser.open(url)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        while "code" not in code_box and "error" not in code_box:
            threading.Event().wait(0.5)
        srv.shutdown()
    if "error" in code_box:
        sys.exit(f"consent refused: {code_box['error']}")
    tok = post_form("https://oauth2.googleapis.com/token", {"code": code_box["code"], "client_id": cid, "client_secret": sec,
                                                            "redirect_uri": redirect, "grant_type": "authorization_code"})
    os.makedirs(CFG, exist_ok=True)
    with os.fdopen(os.open(TOKEN, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump({"refresh_token": tok["refresh_token"]}, f)
    print("saved refresh token ->", TOKEN)


def access_token():
    cid, sec = client()
    rt = json.load(open(TOKEN))["refresh_token"]
    return post_form("https://oauth2.googleapis.com/token", {"refresh_token": rt, "client_id": cid, "client_secret": sec,
                                                             "grant_type": "refresh_token"})["access_token"]


def upload(video, title, description, tags, publish_at=None):
    status = {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": False}
    if publish_at:
        status["publishAt"] = publish_at
    meta = {"snippet": {"title": title[:100], "description": description[:4900], "tags": tags[:15], "categoryId": "27"}, "status": status}
    at = access_token()
    req = urllib.request.Request("https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
                                 data=json.dumps(meta).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {at}", "Content-Type": "application/json; charset=UTF-8",
                                          "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(os.path.getsize(video))})
    with urllib.request.urlopen(req, timeout=60) as r:
        loc = r.headers["Location"]
    with open(video, "rb") as f:
        put = urllib.request.Request(loc, data=f.read(), method="PUT", headers={"Authorization": f"Bearer {at}", "Content-Type": "video/mp4"})
    with urllib.request.urlopen(put, timeout=1800) as r:
        res = json.loads(r.read().decode())
    print("uploaded:", f"https://youtube.com/shorts/{res['id']}", "status:", res.get("status", {}).get("privacyStatus"))
    return res


def run(run_dir, publish_at=None):
    pkg_path = os.path.join(run_dir, "package.json")
    if not os.path.exists(pkg_path):
        raise SystemExit(f"{pkg_path} missing: the package step (title/description/tags) has not run")
    pkg = json.load(open(pkg_path))
    return upload(os.path.join(run_dir, "final.mp4"), pkg["title"], pkg["description"], pkg.get("tags", []), publish_at)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["auth"]:
        auth()
    elif a[:1] == ["run"] and len(a) >= 2:
        run(a[1], a[a.index("--publish-at") + 1] if "--publish-at" in a else None)
    else:
        raise SystemExit(__doc__)
