#!/usr/bin/env python3
"""One-time Google Drive setup. Run this on YOUR computer (it opens your browser).

    cd backend
    uv run python scripts/gdrive_auth.py

It asks for the OAuth client ID and secret (Desktop app client from Google Cloud), signs you
in with the drive.file scope, creates the "nitya-policy-docs" folder in your Drive, and prints the
four values to paste into Railway. Standard library only; nothing is sent anywhere except Google.

Why the script creates the folder: with drive.file the app can only see files and folders it
created itself, so a folder made by hand in Drive would be invisible to it.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import http.server
import json
import os
import secrets
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 (a URL, not a secret)
FILES_URL = "https://www.googleapis.com/drive/v3/files"
SCOPE = "https://www.googleapis.com/auth/drive.file"


def post(url: str, data: bytes, headers: dict[str, str]) -> dict[str, object]:
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
            return json.loads(resp.read())  # type: ignore[no-any-return]
    except urllib.error.HTTPError as err:
        sys.exit(f"Google returned {err.code}: {err.read().decode(errors='replace')}")


def callback_server(state: str) -> tuple[http.server.HTTPServer, dict[str, str]]:
    """A one-shot local web server that catches Google's redirect (code goes into the dict)."""
    result: dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            ok = query.get("state", [""])[0] == state and "code" in query
            if ok:
                result["code"] = query["code"][0]
            else:
                result["error"] = query.get("error", ["state mismatch"])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            message = (
                "Done. You can close this tab." if ok else "Sign-in failed. Check the terminal."
            )
            self.wfile.write(f"<h2>Nitya Policy Docs: {message}</h2>".encode())
            threading.Thread(target=self.server.shutdown, daemon=True).start()

        def log_message(self, *args: object) -> None:  # keep the terminal clean
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    redirect_uri = f"http://127.0.0.1:{server.server_port}"
    result["redirect_uri"] = redirect_uri
    return server, result


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--folder-name", default="nitya-policy-docs")
    args = parser.parse_args()

    client_id = os.environ.get("GDRIVE_CLIENT_ID") or input("OAuth client ID: ").strip()
    client_secret = (
        os.environ.get("GDRIVE_CLIENT_SECRET")
        or getpass.getpass("OAuth client secret (hidden): ").strip()
    )

    state = secrets.token_urlsafe(16)
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")

    server, result = callback_server(state)
    redirect_uri = result["redirect_uri"]
    url = (
        AUTH_URL
        + "?"
        + urllib.parse.urlencode(
            {
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": SCOPE,
                "access_type": "offline",
                "prompt": "consent",  # always return a refresh token
                "state": state,
                "code_challenge": challenge.decode(),
                "code_challenge_method": "S256",
            }
        )
    )
    print("\nOpening your browser to sign in to Google...")
    print(f"If it doesn't open, paste this link into your browser:\n\n  {url}\n")
    webbrowser.open(url)
    server.serve_forever()
    if "code" not in result:
        sys.exit(f"Sign-in failed: {result.get('error')}")

    tokens = post(
        TOKEN_URL,
        urllib.parse.urlencode(
            {
                "client_id": client_id,
                "client_secret": client_secret,
                "code": result["code"],
                "code_verifier": verifier,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
            }
        ).encode(),
        {"Content-Type": "application/x-www-form-urlencoded"},
    )
    refresh_token = tokens.get("refresh_token")
    if not refresh_token:
        sys.exit(
            "Google didn't return a refresh token. Remove the app's access at "
            "https://myaccount.google.com/permissions and run this again."
        )

    folder = post(
        FILES_URL + "?fields=id,name",
        json.dumps(
            {"name": args.folder_name, "mimeType": "application/vnd.google-apps.folder"}
        ).encode(),
        {"Authorization": f"Bearer {tokens['access_token']}", "Content-Type": "application/json"},
    )

    print(f'Created the Drive folder "{folder["name"]}".\n')
    print("Paste these four variables into Railway (GitHub service -> Variables).")
    print("Keep them private: anyone with them can manage the files this app creates.\n")
    print(f"GDRIVE_CLIENT_ID={client_id}")
    print(f"GDRIVE_CLIENT_SECRET={client_secret}")
    print(f"GDRIVE_REFRESH_TOKEN={refresh_token}")
    print(f"GDRIVE_FOLDER_ID={folder['id']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
