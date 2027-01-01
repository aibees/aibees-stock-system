"""KIS 조회 타임아웃 단위 테스트 — 응답이 늦는 로컬 서버에 실제 pykis 로 요청한다.
실행: python -m app.test.test_kis_timeout_unit"""
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pykis.kis as pk
import requests
from pykis import PyKis

from app.trade_worker import kis_timeout

DELAY = 1.5
FAIL = []


class Slow(BaseHTTPRequestHandler):
    def _reply(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        time.sleep(DELAY)
        try:
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")
        except OSError:
            pass        # 클라이언트가 먼저 끊음(타임아웃)

    do_GET = do_POST = _reply

    def log_message(self, *a):
        pass


def check(name, ok):
    print(f"  {'PASS' if ok else 'FAIL'} {name}")
    if not ok:
        FAIL.append(name)


def timed_out(kis, method, path):
    try:
        kis.request(path, method=method, auth=False)
        return False
    except requests.exceptions.Timeout:
        return True


srv = ThreadingHTTPServer(("127.0.0.1", 0), Slow)
threading.Thread(target=srv.serve_forever, daemon=True).start()
pk.REAL_DOMAIN = f"http://127.0.0.1:{srv.server_port}"
kis_timeout.READ_TIMEOUT_SEC = 0.3

kis = PyKis(id="t", account="00000000-01", appkey="a" * 36, secretkey="b" * 180, keep_token=False)
check("적용 전에는 조회도 끝까지 기다림", not timed_out(kis, "GET", "/uapi/x"))
kis_timeout.apply_query_timeout(kis)
check("조회(GET) 는 타임아웃", timed_out(kis, "GET", "/uapi/domestic-stock/v1/trading/inquire-balance"))
check("토큰 발급은 타임아웃", timed_out(kis, "POST", "/oauth2/tokenP"))
check("주문(POST) 은 응답까지 기다림", not timed_out(kis, "POST", "/uapi/domestic-stock/v1/trading/order-cash"))
check("취소(POST) 도 응답까지 기다림", not timed_out(kis, "POST", "/uapi/domestic-stock/v1/trading/order-rvsecncl"))
srv.shutdown()

if FAIL:
    sys.exit(1)
print("ALL PASS")
