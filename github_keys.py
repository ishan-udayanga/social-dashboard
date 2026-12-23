"""Copies the sign-in keys that the online dashboard needs to the clipboard.

Paste them into the GitHub secret DASHBOARD_KEYS and nowhere else.
"""
import json
import subprocess
import sys

import app


def keys():
    s = app.load_settings()
    accounts = app.query("SELECT id, platform, name, token FROM accounts")
    return json.dumps({"google_client_id": s.get("google_client_id", ""), "google_client_secret": s.get("google_client_secret", ""),
                       "accounts": accounts})


if __name__ == "__main__":
    try:
        text = keys()
        count = len(json.loads(text)["accounts"])
    except Exception:
        sys.exit("No saved accounts were found. Connect your channels and pages in the dashboard first.")
    if not count:
        sys.exit("No accounts are connected yet.")
    subprocess.run(["clip"], input=text.encode("ascii"), check=True)
    print("Copied the keys of %d channels and pages." % count)
    print("Paste them into the GitHub secret DASHBOARD_KEYS. Do not paste them anywhere else.")
