"""Social media dashboard that runs on your own computer.

Start it with start.bat (Windows) or: python app.py
It needs Python 3.8 or newer and nothing else. It listens only on this
computer, and talks only to Google and Facebook.
"""
import base64
import datetime as dt
import hashlib
import json
import os
import random
import re
import secrets
import sqlite3
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
STATIC = os.path.join(HERE, "static")
PORT = 8765
HISTORY_DAYS = 365
SYNC_EVERY = 6 * 3600

URLS = {
    "google_auth": "https://accounts.google.com/o/oauth2/v2/auth",
    "google_token": "https://oauth2.googleapis.com/token",
    "youtube": "https://www.googleapis.com/youtube/v3",
    "youtube_analytics": "https://youtubeanalytics.googleapis.com/v2/reports",
    "facebook": "https://graph.facebook.com/v26.0",
}
SCOPES = ("https://www.googleapis.com/auth/youtube.readonly "
          "https://www.googleapis.com/auth/yt-analytics.readonly")

lock = threading.RLock()
sync_lock = threading.Lock()
status = {"syncing": False, "last_sync": None}
pending = {}  # OAuth state -> (verifier, created)


class ApiError(Exception):
    def __init__(self, message, reconnect=False):
        super().__init__(message)
        self.reconnect = reconnect


# ---------- storage ----------

def settings_path():
    return os.path.join(DATA, "settings.json")


def load_settings():
    with lock:
        try:
            with open(settings_path(), encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return {}


def save_settings(**changes):
    with lock:
        s = load_settings()
        s.update(changes)
        tmp = settings_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=1)
        os.replace(tmp, settings_path())


def query(sql, args=(), many=False):
    with lock:
        con = sqlite3.connect(os.path.join(DATA, "history.sqlite"))
        con.row_factory = sqlite3.Row
        try:
            with con:
                cur = con.executemany(sql, args) if many else con.execute(sql, args)
                return [dict(r) for r in cur.fetchall()]
        finally:
            con.close()


def init_storage():
    os.makedirs(DATA, exist_ok=True)
    query("""CREATE TABLE IF NOT EXISTS accounts (id TEXT PRIMARY KEY, platform TEXT, name TEXT,
             followers INTEGER, token TEXT, error TEXT, reconnect INTEGER DEFAULT 0, synced TEXT)""")
    query("""CREATE TABLE IF NOT EXISTS daily (account_id TEXT, date TEXT, views INTEGER, engagements INTEGER,
             new_followers INTEGER, watch_hours REAL, PRIMARY KEY (account_id, date))""")
    query("""CREATE TABLE IF NOT EXISTS posts (id TEXT PRIMARY KEY, account_id TEXT, title TEXT, published TEXT,
             url TEXT, views INTEGER, engagements INTEGER)""")
    status["last_sync"] = load_settings().get("last_sync")


def save_account(id_, platform, name, followers, token):
    query("""INSERT INTO accounts (id, platform, name, followers, token) VALUES (?,?,?,?,?)
             ON CONFLICT(id) DO UPDATE SET name=excluded.name, followers=excluded.followers,
             token=excluded.token, error=NULL, reconnect=0""", (id_, platform, name, followers, token))


# ---------- web calls ----------

def http_json(url, params=None, form=None, bearer=None):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    body = urllib.parse.urlencode(form).encode() if form is not None else None
    req = urllib.request.Request(url, data=body)
    if bearer:
        req.add_header("Authorization", "Bearer " + bearer)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            data = json.loads(raw)
        except ValueError:
            data = {}
        err = data.get("error") if isinstance(data, dict) else None
        if isinstance(err, dict):
            # Facebook code 190: the token no longer works.
            raise ApiError(err.get("message") or "Error %d" % e.code, err.get("code") in (190, 401))
        if err:
            raise ApiError(data.get("error_description") or str(err), err == "invalid_grant")
        raise ApiError("The service answered with error %d." % e.code)
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        raise ApiError("Could not reach the internet service (%s)." % getattr(e, "reason", e))


# ---------- YouTube ----------

def redirect_uri():
    return "http://127.0.0.1:%d/oauth/callback" % PORT


def google_login_url():
    s = load_settings()
    if not s.get("google_client_id"):
        raise ApiError("Save your Google client ID and secret first.")
    verifier = secrets.token_urlsafe(64)
    state = secrets.token_urlsafe(24)
    now = time.time()
    for k in [k for k, v in pending.items() if now - v[1] > 1800]:
        pending.pop(k, None)
    pending[state] = (verifier, now)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return URLS["google_auth"] + "?" + urllib.parse.urlencode({
        "client_id": s["google_client_id"], "redirect_uri": redirect_uri(), "response_type": "code",
        "scope": SCOPES, "access_type": "offline", "prompt": "consent select_account", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"})


def google_finish(code, state):
    found = pending.pop(state, None)
    if not found:
        raise ApiError("That sign-in expired. Please press Connect again.")
    s = load_settings()
    tok = http_json(URLS["google_token"], form={
        "code": code, "client_id": s["google_client_id"], "client_secret": s["google_client_secret"],
        "redirect_uri": redirect_uri(), "grant_type": "authorization_code", "code_verifier": found[0]})
    if not tok.get("refresh_token"):
        raise ApiError("Google did not give lasting access. Please press Connect again.")
    items = http_json(URLS["youtube"] + "/channels", {"part": "snippet,statistics", "mine": "true"},
                      bearer=tok["access_token"]).get("items", [])
    if not items:
        raise ApiError("That Google login has no YouTube channel. Pick the channel's own name on Google's screen.")
    for c in items:
        save_account("yt:" + c["id"], "YouTube", c["snippet"]["title"],
                     int(c["statistics"].get("subscriberCount", 0)), tok["refresh_token"])
    return [c["snippet"]["title"] for c in items]


def sync_youtube(acc):
    s = load_settings()
    token = http_json(URLS["google_token"], form={
        "refresh_token": acc["token"], "client_id": s["google_client_id"],
        "client_secret": s["google_client_secret"], "grant_type": "refresh_token"})["access_token"]
    cid = acc["id"][3:]
    chan = http_json(URLS["youtube"] + "/channels", {"part": "snippet,statistics,contentDetails", "id": cid},
                     bearer=token).get("items", [])
    if not chan:
        raise ApiError("YouTube no longer shows this channel.")
    chan = chan[0]
    query("UPDATE accounts SET name=?, followers=? WHERE id=?",
          (chan["snippet"]["title"], int(chan["statistics"].get("subscriberCount", 0)), acc["id"]))
    start, end = sync_window(acc["id"])
    rep = http_json(URLS["youtube_analytics"], {
        "ids": "channel==" + cid, "startDate": str(start), "endDate": str(end), "dimensions": "day", "sort": "day",
        "metrics": "views,likes,comments,shares,estimatedMinutesWatched,subscribersGained,subscribersLost"},
        bearer=token)
    cols = [h["name"] for h in rep.get("columnHeaders", [])]
    rows = []
    for r in rep.get("rows") or []:
        d = dict(zip(cols, r))
        rows.append((acc["id"], d["day"], d["views"], d["likes"] + d["comments"] + d["shares"],
                     d["subscribersGained"] - d["subscribersLost"], d["estimatedMinutesWatched"] / 60))
    save_daily(rows)

    uploads = chan.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")
    ids, page = [], None
    while uploads and len(ids) < 200:
        p = {"part": "contentDetails", "playlistId": uploads, "maxResults": 50}
        if page:
            p["pageToken"] = page
        try:
            res = http_json(URLS["youtube"] + "/playlistItems", p, bearer=token)
        except ApiError:
            if ids:
                raise
            break  # a channel with no videos has no uploads list
        ids += [i["contentDetails"]["videoId"] for i in res.get("items", [])]
        page = res.get("nextPageToken")
        if not page:
            break
    posts = []
    for i in range(0, len(ids), 50):
        for v in http_json(URLS["youtube"] + "/videos", {"part": "snippet,statistics", "id": ",".join(ids[i:i + 50])},
                           bearer=token).get("items", []):
            st = v.get("statistics", {})
            posts.append(("yt:" + v["id"], acc["id"], v["snippet"]["title"], v["snippet"]["publishedAt"][:10],
                          "https://www.youtube.com/watch?v=" + v["id"], int(st.get("viewCount", 0)),
                          int(st.get("likeCount", 0)) + int(st.get("commentCount", 0))))
    save_posts(posts)


# ---------- Facebook ----------

def facebook_connect(app_id, app_secret, short_token):
    long = http_json(URLS["facebook"] + "/oauth/access_token", {
        "grant_type": "fb_exchange_token", "client_id": app_id, "client_secret": app_secret,
        "fb_exchange_token": short_token})["access_token"]
    pages, url = [], URLS["facebook"] + "/me/accounts?" + urllib.parse.urlencode(
        {"fields": "id,name,access_token,followers_count", "limit": 100, "access_token": long})
    while url:
        res = http_json(url)
        pages += res.get("data", [])
        url = res.get("paging", {}).get("next")
    pages = [p for p in pages if p.get("access_token")]
    if not pages:
        raise ApiError("Facebook gave no pages. Generate the token again and tick every page you want.")
    for p in pages:
        save_account("fb:" + p["id"], "Facebook", p["name"], p.get("followers_count") or 0, p["access_token"])
    return [p["name"] for p in pages]


def facebook_metric(pid, token, metric, start, end):
    """Daily values by date. Facebook allows at most 90 days in a request."""
    out, a = {}, start
    while a <= end:
        b = min(a + dt.timedelta(days=85), end)
        res = http_json(URLS["facebook"] + "/%s/insights" % pid, {
            "metric": metric, "period": "day", "since": str(a), "until": str(b + dt.timedelta(days=2)),
            "access_token": token})
        for m in res.get("data", []):
            for v in m.get("values", []):
                # end_time is the morning after the day that was counted.
                day = dt.date.fromisoformat(v["end_time"][:10]) - dt.timedelta(days=1)
                if start <= day <= end and isinstance(v.get("value"), (int, float)):
                    out[str(day)] = v["value"]
        a = b + dt.timedelta(days=1)
    return out


def sync_facebook(acc):
    pid, token = acc["id"][3:], acc["token"]
    info = http_json(URLS["facebook"] + "/" + pid, {"fields": "name,followers_count", "access_token": token})
    query("UPDATE accounts SET name=?, followers=? WHERE id=?",
          (info["name"], info.get("followers_count") or 0, acc["id"]))
    start, end = sync_window(acc["id"])
    got, problems = {}, []
    for metric in ("page_media_view", "page_post_engagements", "page_daily_follows_unique", "page_daily_unfollows_unique"):
        try:
            got[metric] = facebook_metric(pid, token, metric, start, end)
        except ApiError as e:
            if e.reconnect:
                raise
            got[metric] = {}
            problems.append("%s: %s" % (metric, e))
    rows = []
    for day in sorted(set().union(*got.values())):
        f, u = got["page_daily_follows_unique"].get(day), got["page_daily_unfollows_unique"].get(day)
        rows.append((acc["id"], day, got["page_media_view"].get(day), got["page_post_engagements"].get(day),
                     None if f is None or u is None else f - u, None))
    save_daily(rows)

    base = "id,message,created_time,permalink_url"
    likes = ",shares,reactions.summary(total_count).limit(0)"
    counts, views = likes + ",comments.summary(total_count).limit(0)", ",insights.metric(post_media_view)"
    seen, last = None, None
    for fields in (base + counts + views, base + likes + views, base + views, base + counts, base + likes, base):
        try:
            seen = http_json(URLS["facebook"] + "/%s/published_posts" % pid,
                             {"fields": fields, "limit": 50, "access_token": token})
            break
        except ApiError as e:
            if e.reconnect:
                raise
            last = e
    if seen is None:
        problems.append("posts: %s" % last)
        seen = {}
    posts = []
    for _ in range(4):
        for p in seen.get("data", []):
            views = None
            for m in p.get("insights", {}).get("data", []):
                if m.get("values"):
                    views = m["values"][0].get("value")
            eng = None
            if "reactions" in p or "comments" in p:
                eng = (p.get("reactions", {}).get("summary", {}).get("total_count", 0)
                       + p.get("comments", {}).get("summary", {}).get("total_count", 0)
                       + p.get("shares", {}).get("count", 0))
            title = " ".join((p.get("message") or "Post without text").split())[:140]
            posts.append(("fb:" + p["id"], acc["id"], title, p["created_time"][:10], p.get("permalink_url") or "", views, eng))
        nxt = seen.get("paging", {}).get("next")
        if not nxt:
            break
        seen = http_json(nxt)
    save_posts(posts)
    if problems:
        raise ApiError("Some numbers are missing. " + " | ".join(problems))
    if not rows:
        raise ApiError("Facebook gave no daily numbers. It may leave them out for pages with few likes.")


# ---------- sync ----------

def sync_window(account_id):
    end = dt.date.today() - dt.timedelta(days=1)
    last = query("SELECT MAX(date) d FROM daily WHERE account_id=?", (account_id,))[0]["d"]
    if last:  # recent days are still being corrected, so read them again
        return min(dt.date.fromisoformat(last), end) - dt.timedelta(days=30), end
    return end - dt.timedelta(days=HISTORY_DAYS - 1), end


def save_daily(rows):
    query("INSERT OR REPLACE INTO daily VALUES (?,?,?,?,?,?)", rows, many=True)


def save_posts(rows):
    query("INSERT OR REPLACE INTO posts VALUES (?,?,?,?,?,?,?)", rows, many=True)


def sync_all():
    # Waits for a sync that is already running, so an account added meanwhile is read too.
    sync_lock.acquire()
    status["syncing"] = True
    try:
        for acc in query("SELECT * FROM accounts"):
            error, reconnect = None, 0
            try:
                (sync_youtube if acc["platform"] == "YouTube" else sync_facebook)(acc)
            except ApiError as e:
                error, reconnect = str(e), int(e.reconnect)
            except Exception:
                traceback.print_exc()
                error = "Something unexpected went wrong. Details are in the black window."
            now = dt.datetime.now().isoformat(timespec="seconds")
            query("UPDATE accounts SET error=?, reconnect=?, synced=CASE WHEN ? IS NULL THEN ? ELSE synced END WHERE id=?",
                  (error, reconnect, error, now, acc["id"]))
        status["last_sync"] = dt.datetime.now().isoformat(timespec="seconds")
        save_settings(last_sync=status["last_sync"])
    finally:
        status["syncing"] = False
        sync_lock.release()


def start_sync():
    status["syncing"] = True
    threading.Thread(target=sync_all, daemon=True).start()


def scheduler():
    while True:
        last = status["last_sync"]
        age = (dt.datetime.now() - dt.datetime.fromisoformat(last)).total_seconds() if last else SYNC_EVERY + 1
        if age > SYNC_EVERY and query("SELECT 1 FROM accounts LIMIT 1"):
            sync_all()
        time.sleep(300)


# ---------- sample numbers, shown until an account is connected ----------

def sample():
    rnd = random.Random(7)
    end = dt.date.today() - dt.timedelta(days=1)
    setup = [("YouTube channel 1", "YouTube", 48200, 9200, .045, 55), ("YouTube channel 2", "YouTube", 15600, 3900, .052, 24),
             ("Facebook page 1", "Facebook", 82500, 7400, .031, 30), ("Facebook page 2", "Facebook", 27100, 3100, .027, 8)]
    accounts, daily, posts = [], [], []
    for k, (name, platform, followers, v, e, g) in enumerate(setup):
        aid = "sample:%d" % k
        accounts.append({"id": aid, "platform": platform, "name": name, "followers": followers, "error": None, "reconnect": 0, "synced": None})
        for i in range(180):
            day = end - dt.timedelta(days=179 - i)
            x = int(v * (1 + .3 * i / 180) * rnd.gauss(1, .13))
            daily.append({"account_id": aid, "date": str(day), "views": x, "engagements": int(x * e),
                          "new_followers": round(g * rnd.gauss(1, .35)), "watch_hours": round(x * .052, 1) if platform == "YouTube" else None})
        for n in range(20):
            w = int(v * rnd.lognormvariate(.6, .7))
            posts.append({"id": "%s:%d" % (aid, n), "account_id": aid, "title": "Sample post %d" % (20 - n),
                          "published": str(end - dt.timedelta(days=n * 7 + rnd.randint(0, 6))), "url": "", "views": w, "engagements": int(w * e)})
    return accounts, daily, posts


def state():
    s = load_settings()
    accounts = query("SELECT id, platform, name, followers, error, reconnect, synced FROM accounts ORDER BY platform DESC, name")
    if accounts:
        daily, posts = query("SELECT * FROM daily"), query("SELECT * FROM posts")
    else:
        accounts, daily, posts = sample()
    return {"sample": accounts[0]["id"].startswith("sample:"), "accounts": accounts, "daily": daily, "posts": posts,
            "google_ready": bool(s.get("google_client_id")), "facebook_app_id": s.get("facebook_app_id", ""), **status}


# ---------- web server ----------

FILES = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
         "/style.css": ("style.css", "text/css"), "/d3.min.js": ("d3.min.js", "text/javascript")}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def local(self):
        # Stops other websites from reaching this server through the browser.
        return self.headers.get("Host") in ("127.0.0.1:%d" % PORT, "localhost:%d" % PORT)

    def send(self, code, body, kind="application/json", extra=None):
        raw = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def go(self, **params):
        self.send(302, "", "text/plain", {"Location": "/?" + urllib.parse.urlencode(params) + "#accounts"})

    def do_GET(self):
        if not self.local():
            return self.send(403, "{}")
        url = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
        if url.path in FILES:
            name, kind = FILES[url.path]
            with open(os.path.join(STATIC, name), "rb") as f:
                return self.send(200, f.read(), kind)
        if url.path == "/api/ping":
            return self.send(200, json.dumps({"app": "social-dashboard"}))
        if url.path == "/api/status":
            return self.send(200, json.dumps(status))
        if url.path == "/api/state":
            return self.send(200, json.dumps(state()))
        if url.path == "/oauth/callback":
            try:
                if "code" not in q:
                    raise ApiError("Google sign-in was not finished (%s)." % q.get("error", "no code"))
                names = google_finish(q["code"], q.get("state", ""))
                start_sync()
                return self.go(ok="Connected " + ", ".join(names))
            except ApiError as e:
                return self.go(error=str(e))
        self.send(404, "{}")

    def do_POST(self):
        # The custom header can't be sent by another website.
        if not self.local() or self.headers.get("X-Dashboard") != "1":
            return self.send(403, "{}")
        try:
            size = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(min(size, 100000)) or b"{}")
            get = lambda k: str(body.get(k) or "").strip()
            out = {}
            if self.path == "/api/google":
                if not get("client_id").endswith(".apps.googleusercontent.com") or not get("client_secret"):
                    raise ApiError("The client ID should end in .apps.googleusercontent.com, and the secret is needed too.")
                save_settings(google_client_id=get("client_id"), google_client_secret=get("client_secret"))
            elif self.path == "/api/youtube/login":
                out["url"] = google_login_url()
            elif self.path == "/api/facebook":
                s = load_settings()
                app_id, secret = get("app_id") or s.get("facebook_app_id"), get("app_secret") or s.get("facebook_app_secret")
                if not (app_id and re.fullmatch(r"\d+", app_id) and secret and get("token")):
                    raise ApiError("Fill in the app ID (numbers only), the app secret and the token.")
                out["pages"] = facebook_connect(app_id, secret, get("token"))
                save_settings(facebook_app_id=app_id, facebook_app_secret=secret)
                start_sync()
            elif self.path == "/api/sync":
                start_sync()
            elif self.path == "/api/remove":
                for table, col in (("daily", "account_id"), ("posts", "account_id"), ("accounts", "id")):
                    query("DELETE FROM %s WHERE %s=?" % (table, col), (get("id"),))
            else:
                return self.send(404, "{}")
            self.send(200, json.dumps(out))
        except ApiError as e:
            self.send(400, json.dumps({"error": str(e)}))
        except ValueError:
            self.send(400, json.dumps({"error": "That could not be read."}))


def main():
    home = "http://127.0.0.1:%d/" % PORT
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(home + "api/ping", timeout=2) as r:
            if json.loads(r.read()).get("app") == "social-dashboard":
                print("The dashboard is already running. Opening it.")
                webbrowser.open(home)
                return
    except (OSError, ValueError):
        pass
    init_storage()
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=scheduler, daemon=True).start()
    print("Your dashboard is running at " + home)
    print("Keep this window open while you use it. Close it to stop.")
    threading.Timer(1, webbrowser.open, (home,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
