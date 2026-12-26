"""
계정 삭제 검증 — 메모리 SQLite 로 실제 쿼리를 돌린다(운영 DB 불필요).

실행
    cd py-project/py-secret-api
    PYTHONPATH=. python -m app.test.test_account_delete_unit
"""
from sqlalchemy import create_engine, event, text
from sqlalchemy.pool import StaticPool

from app.flask_app.routers.router_account import (
    _ACCOUNT_DELETE_TABLES, PROTECTED_USER_IDS, blocked_reason, delete_user_rows)

ME, OTHER = 7, 8
KEEP = {'user_trade_mode', 'user_login_log'}


def make_conn():
    engine = create_engine('sqlite://', poolclass=StaticPool)

    @event.listens_for(engine, 'connect')
    def _connect(dbapi, _):
        dbapi.create_function('DATABASE', 0, lambda: 'stock')
        dbapi.execute("ATTACH ':memory:' AS information_schema")

    @event.listens_for(engine, 'before_cursor_execute', retval=True)
    def _strip(conn, cur, stmt, params, ctx, many):
        return stmt.replace(' FOR UPDATE', ''), params   # SQLite 에는 없는 문법

    conn = engine.connect()
    conn.execute(text("CREATE TABLE information_schema.columns (table_schema TEXT, table_name TEXT, column_name TEXT)"))
    extra = {'user_trade_mode': 'active_mode TEXT', 'trade_worker_position': 'status TEXT',
             'trade_worker_manual_buy': 'state TEXT', 'user_login_log': 'login_key TEXT',
             'user_interest_groups': 'group_id INT'}
    for t in (*_ACCOUNT_DELETE_TABLES, *KEEP):
        if t == 'user_persona':   # 비밀상회 DB 에 없는 테이블 — 건너뛰어야 한다
            continue
        conn.execute(text(f"CREATE TABLE {t} (user_id INT{', ' + extra[t] if t in extra else ''})"))
        conn.execute(text("INSERT INTO information_schema.columns VALUES ('stock', :t, 'user_id')"), {'t': t})
        for uid in (ME, OTHER):
            conn.execute(text(f"INSERT INTO {t} (user_id) VALUES ({uid})"))
    conn.execute(text("CREATE TABLE user_interest_stocks (group_id INT)"))
    conn.execute(text("INSERT INTO user_interest_stocks VALUES (70), (80)"))
    conn.execute(text("UPDATE user_interest_groups SET group_id = user_id * 10"))
    conn.execute(text("UPDATE user_login_log SET login_key = 'a@b.c'"))
    conn.execute(text("UPDATE user_trade_mode SET active_mode = 'HALT'"))
    return conn


def test_blocked():
    conn = make_conn()
    assert blocked_reason(conn, ME) is None
    assert blocked_reason(conn, 999) is None          # 매매를 안 쓰는 일반 회원
    conn.execute(text("UPDATE user_trade_mode SET active_mode = 'RECO'"))
    assert '매매정지' in blocked_reason(conn, ME)
    conn.execute(text("UPDATE user_trade_mode SET active_mode = 'HALT'"))
    conn.execute(text("UPDATE trade_worker_position SET status = 'HOLDING'"))
    assert '보유' in blocked_reason(conn, ME)
    conn.execute(text("UPDATE trade_worker_position SET status = 'SOLD'"))
    conn.execute(text("UPDATE trade_worker_manual_buy SET state = 'OPEN'"))
    assert '주문' in blocked_reason(conn, ME)
    conn.execute(text("UPDATE trade_worker_manual_buy SET state = 'FILLED'"))
    assert blocked_reason(conn, ME) is None


def test_delete():
    conn = make_conn()
    deleted = delete_user_rows(conn, ME)
    assert 'user_persona' not in deleted
    count = lambda t, uid: conn.execute(text(f"SELECT COUNT(*) FROM {t} WHERE user_id = {uid}")).scalar()
    for t in deleted:
        if t != 'user_interest_stocks':
            assert (count(t, ME), count(t, OTHER)) == (0, 1), t
    assert [r[0] for r in conn.execute(text("SELECT group_id FROM user_interest_stocks"))] == [80]
    # 매매정지 행이 남아야 워커가 기본 모드로 매수를 재개하지 않는다
    assert conn.execute(text(f"SELECT active_mode FROM user_trade_mode WHERE user_id = {ME}")).scalar() == 'HALT'
    keys = dict(conn.execute(text("SELECT user_id, login_key FROM user_login_log")).fetchall())
    assert keys == {ME: None, OTHER: 'a@b.c'}


if __name__ == '__main__':
    test_blocked()
    test_delete()
    assert {1, 5} <= PROTECTED_USER_IDS
    print('OK')
