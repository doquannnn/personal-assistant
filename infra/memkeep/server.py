#!/usr/bin/env python3
"""memkeep: API /_memories của màn hình Ký ức và job dọn ký ức (chỉ đề xuất).

Caddy chuyển /_memories* vào đây; mọi request phải có Bearer API key của app. Không publish cổng.

  GET    /_memories?q=                     danh sách / tìm kiếm
  DELETE /_memories/items/<id>?hash=<h>    xoá mềm đúng phiên bản đang thấy
  GET    /_memories/trash                  thùng rác
  POST   /_memories/trash/<id>/restore     khôi phục (mục của một lần gộp: hoàn tác cả lần gộp)
  GET    /_memories/proposals              hàng chờ duyệt
  POST   /_memories/proposals/<id>/approve {"fingerprint", "keep_id"?}
  POST   /_memories/proposals/<id>/dismiss {"fingerprint"}
  GET    /_memories/status                 số đề xuất, lần quét gần nhất
  POST   /_memories/scan                   quét sớm (vẫn chờ chat rảnh)

Log chỉ có id và số đếm, không có nội dung ký ức. Chỉ stdlib.
"""
import hmac
import json
import os
import pathlib
import re
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from keeper import BadRequest, Embedder, Gone, Keeper, Qdrant, SnapshotFailed, Stale
from scan import Llm, Scanner

MAX_BODY = 16 * 1024
ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
TICK = 20


def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S ") + msg, flush=True)


def make_handler(keeper, scanner, keys):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _reply(self, code, obj=None):
            body = json.dumps(obj, ensure_ascii=False).encode() if obj is not None else b""
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            if body:
                self.send_header("Content-Type", "application/json")
            self.end_headers()
            if body:
                self.wfile.write(body)

        def _authorized(self):
            auth = self.headers.get("Authorization", "")
            token = auth[7:].strip().encode() if auth.startswith("Bearer ") else b""
            return bool(token) and any(hmac.compare_digest(token, k.encode()) for k in keys() if k)

        def _body(self):
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                raise BadRequest("length") from None
            if n < 0 or n > MAX_BODY:
                raise BadRequest("length")
            try:
                d = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                raise BadRequest("json") from None
            if not isinstance(d, dict):
                raise BadRequest("json")
            return d

        def _route(self):
            url = urllib.parse.urlsplit(self.path)
            query = urllib.parse.parse_qs(url.query)
            parts = [urllib.parse.unquote(p) for p in url.path.strip("/").split("/")]
            if parts[0] != "_memories":
                return 404, None
            rest, verb = parts[1:], self.command
            if any(not ID.fullmatch(p) for p in rest):
                return 400, None
            match (verb, rest):
                case ("GET", []):
                    return 200, {"items": keeper.list_memories(query.get("q", [""])[0][:200])}
                case ("GET", ["status"]):
                    return 200, keeper.status()
                case ("GET", ["trash"]):
                    return 200, {"items": keeper.list_trash()}
                case ("GET", ["proposals"]):
                    return 200, {"items": keeper.list_proposals()}
                case ("DELETE", ["items", mid]):
                    return 200, {"op": keeper.delete_memory(mid, query.get("hash", [""])[0])}
                case ("POST", ["trash", tid, "restore"]):
                    return 200, {"op": keeper.restore(tid)}
                case ("POST", ["proposals", pid, "approve"]):
                    d = self._body()
                    return 200, {"op": keeper.approve(pid, str(d.get("fingerprint")), d.get("keep_id"))}
                case ("POST", ["proposals", pid, "dismiss"]):
                    keeper.dismiss(pid, str(self._body().get("fingerprint")))
                    return 200, {"ok": True}
                case ("POST", ["scan"]):
                    scanner.request()
                    return 202, {"ok": True}
            return 404, None

        def _handle(self):
            if not self._authorized():
                return self._reply(401)
            try:
                self._reply(*self._route())
            except Stale:
                self._reply(409, {"error": "stale"})
            except Gone:
                self._reply(404, {"error": "gone"})
            except BadRequest:
                self._reply(400, {"error": "bad_request"})
            except SnapshotFailed:
                self._reply(503, {"error": "snapshot_failed"})
            except OSError as e:
                log(f"backend error: {type(e).__name__}")
                self._reply(502, {"error": "backend"})

        do_GET = do_POST = do_DELETE = _handle

    return Handler


def background(keeper, scanner):
    """Việc nền: chạy tiếp op dở, nhận spool của trợ lý, xoá hẳn mục quá hạn, quét khi tới lúc."""
    last_purge = 0.0
    time.sleep(float(os.environ.get("PA_MEMKEEP_START_DELAY", "120")))  # nhường llm-warmup
    while True:
        try:
            keeper.recover()
            keeper.ingest_spool()
            keeper.reconcile_assistant()
            if time.time() - last_purge > 3600:
                keeper.purge()
                last_purge = time.time()
            result = scanner.tick()
            if result:
                log(f"scan: {result}")
        except Exception as e:  # noqa: BLE001  job nền không được làm chết API
            log(f"background error: {type(e).__name__}")
        time.sleep(TICK)


def main():
    env = os.environ.get
    key_file = pathlib.Path(env("PA_API_KEY_FILE", "/conf/api_key"))
    def keys():
        try:
            return [key_file.read_text().strip()]
        except OSError:
            return []
    keeper = Keeper(env("PA_MEMKEEP_DATA", "/data"),
                    Qdrant(env("PA_QDRANT", "http://qdrant:6333"), env("PA_MEM0_COLLECTION", "hermes")),
                    Embedder(env("PA_EMBED", "http://embed:8091")))
    scanner = Scanner(keeper, Llm(env("PA_LLM", "http://agent:8080")))
    keeper.recover()
    threading.Thread(target=background, args=(keeper, scanner), daemon=True).start()
    host, port = env("PA_MEMKEEP_HOST", "0.0.0.0"), int(env("PA_MEMKEEP_PORT", "8750"))
    log(f"memkeep on {host}:{port}")
    ThreadingHTTPServer((host, port), make_handler(keeper, scanner, keys)).serve_forever()


if __name__ == "__main__":
    main()
