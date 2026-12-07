"""KIS 접속 토큰을 DB(kis_access_token)에 두고 여러 프로세스·컨테이너가 같이 쓴다 (2026-12-07).

왜: KIS 는 같은 앱키로 토큰 발급을 1분 1회로 제한한다(EGW00133). 예전엔 pykis 파일 캐시(~/.pykis/cache)만 써서
    컨테이너(비밀 API·비밀 AI 워커·배치·매매 워커 …)마다 따로 발급했다. 같은 1번 사용자 키를 쓰는 곳이 늘면서
    서로 부딪혀 EGW00133 이 났다. 이제 한 번 발급한 토큰을 DB 에 두고 모두 그걸 쓴다.

흐름(DbTokenPyKis.token):
  1. 메모리에 든 토큰이 10분 넘게 남았으면 그대로.
  2. DB 에서 읽어 10분 넘게 남았으면 그걸 쓴다.
  3. 아니면 DB 잠금(GET_LOCK, 앱키별)을 잡고 → DB 를 다시 본다(그 사이 다른 프로세스가 발급했을 수 있다)
     → 마지막 발급 시도가 61초 안이면 남은 시간만큼 기다린다 → 발급 → DB 에 저장.
  DB 를 못 쓰면(표 없음·연결 실패) 예전처럼 직접 발급한다 — 토큰 저장소 때문에 매매·조회가 멈추면 안 된다.

토큰 키: sha256(appkey + secretkey + domain). 앱키·시크릿은 DB 에 남기지 않는다. 토큰 값 자체는 저장한다
  (KIS 앱키가 이미 user_detail 에 있는 DB 다). 표: sql/stock/007_kis_access_token.sql · sql/yangbong/017_kis_access_token.sql
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import socket
import time
from datetime import datetime, timedelta
from threading import Lock

log = logging.getLogger(__name__)

#: 남은 시간이 이보다 적으면 새로 받는다(pykis 기본과 같다).
MIN_REMAINING = timedelta(minutes=10)
#: KIS 발급 제한 1분 1회 — 마지막 시도 뒤 이만큼은 다시 부르지 않는다.
ISSUE_INTERVAL_SECONDS = 61
#: 다른 프로세스가 발급하는 동안 기다리는 최대 시간(발급 간격 대기 포함).
LOCK_WAIT_SECONDS = 90
#: DB 가 안 될 때 매번 다시 붙어 보지 않도록 쉬는 시간.
DB_RETRY_SECONDS = 300

_TABLE = "kis_access_token"


def token_key(appkey: str, secretkey: str, domain: str) -> str:
    return hashlib.sha256(f"kis-token|{appkey}|{secretkey}|{domain}".encode()).hexdigest()


def _owner() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"[:100]


def _naive_kst(dt: datetime) -> datetime:
    """pykis 의 expired_at 은 KST aware — DB DATETIME 에는 KST naive 로 넣는다."""
    from pykis.utils.timezone import TIMEZONE
    if dt.tzinfo is not None:
        dt = dt.astimezone(TIMEZONE).replace(tzinfo=None)
    return dt


def _now_kst() -> datetime:
    from pykis.utils.timezone import TIMEZONE
    return datetime.now(TIMEZONE).replace(tzinfo=None)


def _to_token(raw_json: str):
    from pykis.api.auth.token import KisAccessToken
    from pykis.responses.dynamic import KisObject
    return KisObject.transform_(json.loads(raw_json), KisAccessToken)


def _make_db_token_pykis():
    """pykis 는 지연 import — 이 모듈을 import 하는 것만으로는 python-kis 가 필요 없다."""
    from pykis import PyKis
    from sqlalchemy import text

    class DbTokenPyKis(PyKis):
        """실전 도메인 토큰을 DB 공용 저장소에서 가져오는 PyKis. 모의 도메인 토큰은 pykis 기본(파일 캐시) 그대로."""

        _db_lock = Lock()
        _db_off_until = 0.0     # 클래스 공용: DB 가 안 되면 잠시 파일 캐시 방식으로만

        @property
        def token(self):
            with self._token_store_lock():
                cur = self._token
                if cur is not None and cur.remaining >= MIN_REMAINING:
                    return cur
                # pykis 는 KIS 가 만료(EGW00123)로 거절하면 _token 을 None 으로 비운다 — 그때 DB 에 같은 토큰이 있으면 새로 받아야 한다.
                tok = self._db_token(rejected=cur or self.__dict__.get("_last_db_token"))
                if tok is None:
                    # DB 를 못 씀 → 예전처럼 직접 발급(파일 캐시에도 저장)
                    from pykis.api.auth.token import token_issue
                    tok = token_issue(self, domain="real")
                    if self._keep_token:
                        self._token = tok
                        self._save_cached_token(self._keep_token, domain="real", force=False)
                self._token = tok
                self.__dict__["_last_db_token"] = tok
                return tok

        @token.setter
        def token(self, token):
            self._token = token

        def _token_store_lock(self):
            lock = self.__dict__.get("_tsl")
            if lock is None:
                with DbTokenPyKis._db_lock:
                    lock = self.__dict__.setdefault("_tsl", Lock())
            return lock

        # ── DB ──────────────────────────────────────────────
        def _db_token(self, rejected=None):
            """DB 공용 토큰. DB 를 못 쓰면 None. rejected: KIS 가 만료로 거절한(또는 다 된) 토큰 — DB 에 같은 게 있으면 새로 받는다."""
            if time.monotonic() < DbTokenPyKis._db_off_until:
                return None
            appkey = self.appkey
            key = token_key(appkey.appkey, appkey.secretkey, "real")
            try:
                from stock_shared.db.database import dbConn
                engine = dbConn.engine
                tok = self._read(engine, key, rejected)
                if tok is not None:
                    return tok
                return self._issue_locked(engine, key, rejected)
            except _IssueError as e:
                raise e.cause
            except Exception as e:  # noqa: BLE001 — 표 없음·연결 실패 등
                DbTokenPyKis._db_off_until = time.monotonic() + DB_RETRY_SECONDS
                log.warning(f"KIS 토큰 DB 저장소를 쓸 수 없어 직접 발급합니다({DB_RETRY_SECONDS}초 동안): {e}")
                return None

        @staticmethod
        def _usable(row, rejected):
            if row is None or not row.token_json or row.expired_at is None:
                return None
            if row.expired_at - _now_kst() < MIN_REMAINING:
                return None
            tok = _to_token(row.token_json)
            if rejected is not None and tok.token == rejected.token:
                return None
            return tok

        def _read(self, engine, key, rejected):
            with engine.connect() as conn:
                row = conn.execute(
                    text(f"SELECT token_json, expired_at FROM {_TABLE} WHERE token_key = :k"), {"k": key}
                ).first()
                conn.rollback()
            return self._usable(row, rejected)

        def _issue_locked(self, engine, key, rejected):
            from pykis.api.auth.token import token_issue
            lock_name = f"kis_token:{key[:40]}"
            with engine.connect() as conn:
                got = conn.execute(text("SELECT GET_LOCK(:n, :t)"), {"n": lock_name, "t": LOCK_WAIT_SECONDS}).scalar()
                if got != 1:
                    raise RuntimeError(f"KIS 토큰 DB 잠금을 {LOCK_WAIT_SECONDS}초 안에 못 잡았습니다")
                try:
                    row = conn.execute(
                        text(f"SELECT token_json, expired_at, last_attempt_at FROM {_TABLE} WHERE token_key = :k"),
                        {"k": key},
                    ).first()
                    conn.commit()
                    tok = self._usable(row, rejected)
                    if tok is not None:
                        return tok      # 잠금을 기다리는 동안 다른 프로세스가 발급했다

                    if row is not None and row.last_attempt_at is not None:
                        wait = ISSUE_INTERVAL_SECONDS - (_now_kst() - row.last_attempt_at).total_seconds()
                        if wait > 0:
                            log.info(f"KIS 토큰: 직전 발급 시도와 1분 간격을 두려고 {wait:.0f}초 기다립니다")
                            time.sleep(wait)

                    attempt_at = _now_kst()
                    try:
                        tok = token_issue(self, domain="real")
                    except Exception as e:  # noqa: BLE001
                        self._save(conn, key, attempt_at, error=str(e)[:500])
                        raise _IssueError(e)
                    self._save(conn, key, attempt_at, tok=tok)
                    log.info(f"KIS 토큰 새로 발급 → DB 저장 (만료 {tok.expired_at:%Y-%m-%d %H:%M})")
                    return tok
                finally:
                    conn.execute(text("SELECT RELEASE_LOCK(:n)"), {"n": lock_name})
                    conn.commit()

        def _save(self, conn, key, attempt_at, tok=None, error=None):
            try:
                if tok is not None:
                    conn.execute(text(
                        f"INSERT INTO {_TABLE} (token_key, domain, kis_id, token_json, expired_at, issued_at, issued_by,"
                        f" last_attempt_at, last_error) VALUES (:k, 'real', :id, :j, :exp, :at, :by, :at, NULL)"
                        f" ON DUPLICATE KEY UPDATE kis_id = VALUES(kis_id), token_json = VALUES(token_json),"
                        f" expired_at = VALUES(expired_at), issued_at = VALUES(issued_at), issued_by = VALUES(issued_by),"
                        f" last_attempt_at = VALUES(last_attempt_at), last_error = NULL"
                    ), {"k": key, "id": (self.appkey.id or "")[:50], "j": json.dumps(tok.raw()),
                        "exp": _naive_kst(tok.expired_at), "at": attempt_at, "by": _owner()})
                else:
                    conn.execute(text(
                        f"INSERT INTO {_TABLE} (token_key, domain, kis_id, last_attempt_at, last_error)"
                        f" VALUES (:k, 'real', :id, :at, :err)"
                        f" ON DUPLICATE KEY UPDATE last_attempt_at = VALUES(last_attempt_at), last_error = VALUES(last_error)"
                    ), {"k": key, "id": (self.appkey.id or "")[:50], "at": attempt_at, "err": error})
                conn.commit()
            except Exception as e:  # noqa: BLE001 — 저장 실패해도 받은 토큰은 쓴다
                conn.rollback()
                log.warning(f"KIS 토큰 DB 저장 실패: {e}")

    return DbTokenPyKis


class _IssueError(Exception):
    """KIS 발급 자체가 실패(EGW00133 등) — DB 문제가 아니므로 그대로 올린다."""

    def __init__(self, cause: Exception):
        super().__init__(str(cause))
        self.cause = cause


_cls = None


def db_token_pykis_class():
    global _cls
    if _cls is None:
        _cls = _make_db_token_pykis()
    return _cls
