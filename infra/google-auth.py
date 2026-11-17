#!/usr/bin/env python3
"""Đăng nhập Google một lần cho các MCP server Google (Gmail + Calendar + Tasks, mcp_servers/google/).

Luồng OAuth loopback + PKCE, access_type=offline để Google cấp refresh token. Ghi
`~/.config/personal-assistant/google/token.json` (quyền 600); container `mcp` mount thư mục
này chỉ đọc và tự đọc lại token khi file đổi, không cần restart.

Client OAuth: `credentials.json` (loại Desktop app) trong cùng thư mục. Chưa có thì script chép
từ `../google-tasks/credentials.json` nếu có (cùng project Google Cloud, infra/README.md mục 4e).

    python3 infra/google-auth.py            # đăng nhập
    python3 infra/google-auth.py --check    # 0 = đã kết nối, 2 = cần đăng nhập (lại), 3 = thiếu credentials.json,
                                            # 1 = không kiểm tra được (mất mạng…). Hỏi Google thật (đổi refresh token).
"""
import base64
import hashlib
import http.server
import json
import os
import secrets
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DIR = Path.home() / ".config/personal-assistant/google"
SCOPES = [  # giữ khớp mcp_servers/google/google_api.py
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",  # nháp + gửi
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.calendarlist.readonly",
    "https://www.googleapis.com/auth/tasks",
]
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"


def credentials():
    f = DIR / "credentials.json"
    if not f.exists():
        old = DIR.parent / "google-tasks" / "credentials.json"
        if not old.exists():
            return None
        DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        shutil.copy2(old, f)
        f.chmod(0o600)
        print(f"Đã chép client OAuth từ {old}")
    c = json.loads(f.read_text())
    return c.get("installed") or c.get("web")


def check() -> int:
    if not (DIR / "credentials.json").exists():
        print(f"Thiếu {DIR / 'credentials.json'} (client OAuth Desktop app).")
        return 3
    if not (DIR / "token.json").exists():
        print("Chưa đăng nhập Google. Chạy: python3 infra/google-auth.py")
        return 2
    tok = json.loads((DIR / "token.json").read_text())
    lacking = [s.rsplit("/", 1)[-1] for s in SCOPES if s not in set((tok.get("scope") or "").split())]
    if lacking:
        print(f"Đăng nhập Google hiện tại thiếu quyền {', '.join(lacking)}. Chạy lại: python3 infra/google-auth.py")
        return 2
    c = credentials()
    body = urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
                                   "client_id": c["client_id"], "client_secret": c["client_secret"]}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(TOKEN_URL, data=body), timeout=15):
            pass
    except urllib.error.HTTPError as e:
        if e.code in (400, 401):   # invalid_grant: token hết hạn (app Testing: 7 ngày) hoặc bị thu hồi
            print("Đăng nhập Google đã hết hạn. Chạy lại: python3 infra/google-auth.py")
            return 2
        print(f"Không kiểm tra được đăng nhập Google (HTTP {e.code}).")
        return 1
    except OSError as e:
        print(f"Không kiểm tra được đăng nhập Google ({e}).")
        return 1
    print("Đã kết nối Google (Gmail + Calendar + Tasks).")
    return 0


def login() -> int:
    c = credentials()
    if not c:
        print(f"Thiếu {DIR / 'credentials.json'}: tải client OAuth loại Desktop app từ Google Cloud Console.")
        return 3
    client_id, client_secret = c["client_id"], c["client_secret"]

    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_hex(16)
    result: dict[str, str] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
            if urllib.parse.urlsplit(self.path).path != "/callback":
                self.send_response(404)
                self.end_headers()
                return
            ok = q.get("state") == state and "code" in q
            result.update(q if ok else {"error": q.get("error", "state mismatch")})
            self.send_response(200 if ok else 400)
            self.send_header("content-type", "text/html; charset=utf-8")
            self.end_headers()
            msg = "✅ Đã kết nối Gmail + Calendar + Tasks. Có thể đóng tab này." if ok else f"Lỗi: {result['error']}"
            self.wfile.write(f"<h3>{msg}</h3>".encode())

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    redirect = f"http://127.0.0.1:{srv.server_port}/callback"
    scopes = SCOPES
    url = AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": client_id, "redirect_uri": redirect, "response_type": "code",
        "scope": " ".join(scopes), "state": state, "code_challenge": challenge,
        "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent",
    })
    print("Mở link này trong trình duyệt TRÊN MÁY NÀY rồi đồng ý quyền:\n\n" + url + "\n")
    while not result:
        srv.handle_request()
    srv.server_close()
    if "code" not in result:
        print("Đăng nhập thất bại:", result.get("error"))
        return 1

    body = urllib.parse.urlencode({
        "code": result["code"], "client_id": client_id, "client_secret": client_secret,
        "redirect_uri": redirect, "grant_type": "authorization_code", "code_verifier": verifier,
    }).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(TOKEN_URL, data=body), timeout=30) as r:
            tok = json.load(r)
    except urllib.error.HTTPError as e:
        print("Đổi code lấy token thất bại:", e.read().decode()[:500])
        return 1
    if not tok.get("refresh_token"):
        print("Google không trả refresh token (cần access_type=offline + prompt=consent).")
        return 1

    lacking = [x for x in SCOPES if x not in set(tok.get("scope", "").split())]
    if lacking:
        print(f"⚠ Thiếu quyền {lacking} (bỏ tick lúc đồng ý?). Chạy lại và tick đủ.")
    DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    p = DIR / "token.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"refresh_token": tok["refresh_token"], "scope": tok.get("scope"),
                               "created": time.strftime("%Y-%m-%dT%H:%M:%S%z")}, indent=2))
    tmp.chmod(0o600)
    tmp.replace(p)
    print(f"✅ Đã lưu {p}. Các MCP server Google tự nạp token mới.")
    return 0


if __name__ == "__main__":
    sys.exit(check() if "--check" in sys.argv else login())
