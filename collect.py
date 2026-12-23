"""Reads fresh numbers on GitHub and builds the online page in the folder "site".

GitHub shows this program's messages to everyone, so it prints counts only:
never a name, a number from an account, or an error's own words.
"""
import contextlib
import datetime as dt
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

import app

HERE = os.path.dirname(os.path.abspath(__file__))


def collect(keys):
    app.DATA = tempfile.mkdtemp()
    app.init_storage()
    app.save_settings(google_client_id=keys["google_client_id"], google_client_secret=keys["google_client_secret"])
    for a in keys["accounts"]:
        app.save_account(a["id"], a["platform"], a["name"], 0, a["token"])
    app.sync_all()
    if app.query("SELECT 1 FROM accounts WHERE error IS NOT NULL AND reconnect=0"):
        time.sleep(30)  # a short outage is often over by now
        app.sync_all()
    out = app.state()
    out["last_sync"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    out["facebook_app_id"] = ""
    shutil.rmtree(app.DATA, ignore_errors=True)
    return out


def build(state, password, site):
    shutil.rmtree(site, ignore_errors=True)
    shutil.copytree(os.path.join(HERE, "static"), site)
    path = os.path.join(site, "index.html")
    with open(path, encoding="utf-8") as f:
        page = f.read()
    page = page.replace('<html lang="en">', '<html lang="en" data-online="1">').replace(
        '<meta charset="utf-8">', '<meta charset="utf-8"><meta name="robots" content="noindex,nofollow">'
        '<meta name="referrer" content="no-referrer"><meta http-equiv="Content-Security-Policy" '
        'content="default-src \'self\'; style-src \'self\' \'unsafe-inline\'; form-action \'self\'">')
    for name in ("style.css", "d3.min.js", "app.js"):
        page = page.replace('"/%s"' % name, '"%s"' % name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
    locked = subprocess.run(["node", os.path.join(HERE, "encrypt.mjs")], input=json.dumps(state).encode(),
                            env={**os.environ, "DASHBOARD_PASSWORD": password}, stdout=subprocess.PIPE, check=True).stdout
    with open(os.path.join(site, "data.json"), "wb") as f:
        f.write(locked)


def main():
    try:
        keys = json.loads(os.environ.get("DASHBOARD_KEYS") or "")
        accounts = len(keys["accounts"])
    except (ValueError, KeyError, TypeError):
        sys.exit("The secret DASHBOARD_KEYS is missing or was not pasted whole.")
    password = os.environ.get("DASHBOARD_PASSWORD") or ""
    if len(password) < 14:
        sys.exit("The secret DASHBOARD_PASSWORD is missing or shorter than 14 characters.")
    try:
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            state = collect(keys)
    except Exception as e:
        sys.exit("Reading the numbers failed (%s)." % type(e).__name__)
    bad = sum(1 for a in state["accounts"] if a["error"])
    again = sum(1 for a in state["accounts"] if a["reconnect"])
    print("Read %d of %d accounts without a problem." % (accounts - bad, accounts))
    if not accounts or not state["daily"]:
        sys.exit("No numbers were read, so the page was left as it was.")
    build(state, password, os.path.join(HERE, "site"))
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write("reconnect=%d\n" % again)


if __name__ == "__main__":
    main()
