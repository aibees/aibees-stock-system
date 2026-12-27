"""
router_account.py — 계정 삭제(회원 탈퇴). 비밀상회 판. 앱스토어 심사 필수 항목(앱 안에서 계정 삭제).

    DELETE /api/oauth/account   (Authorization 필요) — 로그인한 본인 계정과 연결 데이터를 지운다.

- user_id 는 JWT 에서만 읽는다(require_auth → g.current_user_id).
- 관리자(1)와 공용 KIS 조회 계정(web_shared KisEngine 의 _KIS_USER_ID)은 지울 수 없다(403) — 지우면 차트·AI 분석이 멈춘다.
- 자동매매가 도는 계정은 먼저 매매정지로 바꾸고 보유 종목·진행 중 주문이 없어야 한다(400, 화면에 사유 표시).
- **user_trade_mode 행은 지우지 않고 HALT 로 남긴다.** 매매 워커는 행이 없으면 기본 모드(RECO)로 매수를 재개한다
  (trade_worker/position_strategy.py DEFAULT_MODE). 개인정보는 없는 행이다.
  탈퇴한 사용자의 kis-userN 컨테이너는 운영자가 따로 내린다.
- 접속 기록(user_login_log, user_menu_access_log)과 AI 생성 횟수(stock_ai_gen_log)는 남긴다(법정 보관·남용 방지).
  user_login_log.login_key(이메일)만 비운다. stock_ai_job 은 다른 사람도 보는 공용 결과라 남긴다.
- Apple 로그인이 연결된 계정은 Apple 연결도 해지한다. 요청 형식은 양봉상회(py-yangbong-api router_account)와 같다.
    { "appleAuthorizationCode": "..." } 또는 { "skipAppleRevoke": true }(웹). 둘 다 없으면 409 → 앱이 재인증 후 다시 요청.
    해지가 실패해도 계정 삭제는 진행한다(로그만 남김).
"""
import logging

from flask import Blueprint, g, request
from sqlalchemy import text

from stock_shared import trade_mode
from web_shared.auth.decorators import require_auth
from web_shared.auth.service import AuthService
from web_shared.ext_services.kis.KisEngine import _KIS_USER_ID
from web_shared.http.response import ApiResponse

account_bp = Blueprint("account", __name__)
authServiceImpl = AuthService()

PROTECTED_USER_IDS = {1, _KIS_USER_ID}

# user_id 열로 지우는 테이블. user_master 는 마지막.
_ACCOUNT_DELETE_TABLES = (
    'user_notification', 'stock_ai_job_subscriber', 'device_push_token', 'user_refresh_token',
    'user_interest_groups', 'user_stock_search', 'user_persona', 'chart_ox_answer',
    'stock_sell_request', 'trade_sell_target_stock', 'trade_buy_target_priority', 'user_limit_order',
    'trade_worker_manual_buy', 'trade_worker_manual_sell', 'trade_worker_position', 'trade_worker_log',
    'trade_log', 'trade_mode_change_log', 'user_holdings', 'user_wallet',
    'user_option_etf_switch', 'user_option_reco', 'user_options',
    'user_consent', 'user_auth', 'user_login_type', 'user_detail', 'user_master',
)


def blocked_reason(session, user_id: int):
    """지금 탈퇴하면 안 되는 이유(없으면 None). 확인 뒤 모드가 바뀌지 않게 행을 잠근다."""
    row = session.execute(text(
        "SELECT active_mode FROM user_trade_mode WHERE user_id = :uid FOR UPDATE"), {"uid": user_id}).first()
    if row and trade_mode.normalize(row[0]) != trade_mode.HALT:
        return "자동매매가 켜져 있어요. 운용모드를 '매매정지'로 바꾼 뒤 다시 시도해 주세요."
    if session.execute(text(
            "SELECT 1 FROM trade_worker_position WHERE user_id = :uid AND status = 'HOLDING' LIMIT 1"),
            {"uid": user_id}).first():
        return "자동매매로 보유 중인 종목이 있어요. 모두 매도한 뒤 다시 시도해 주세요."
    if session.execute(text(
            "SELECT 1 FROM trade_worker_manual_buy "
            "WHERE user_id = :uid AND state IN ('REQUESTED', 'ORDERING', 'OPEN') LIMIT 1"),
            {"uid": user_id}).first():
        return "진행 중인 매수 주문이 있어요. 취소하거나 체결된 뒤 다시 시도해 주세요."
    return None


def delete_user_rows(session, user_id: int) -> dict:
    """본인 데이터 삭제. 이 DB 에 실제로 있는 테이블만 지운다. commit 은 호출측."""
    rows = session.execute(text(
        "SELECT table_name FROM information_schema.columns "
        "WHERE table_schema = DATABASE() AND column_name = 'user_id'"
    )).fetchall()
    present = {str(r[0]).lower() for r in rows}
    params = {"uid": user_id}
    deleted = {}
    # user_interest_stocks 는 user_id 가 없고 group_id 로만 묶인다 — 그룹보다 먼저 지운다
    if 'user_interest_groups' in present:
        deleted['user_interest_stocks'] = session.execute(text(
            "DELETE FROM user_interest_stocks "
            "WHERE group_id IN (SELECT group_id FROM user_interest_groups WHERE user_id = :uid)"), params).rowcount
    if 'user_login_log' in present:
        session.execute(text("UPDATE user_login_log SET login_key = NULL WHERE user_id = :uid"), params)
    for table in _ACCOUNT_DELETE_TABLES:
        if table in present:
            deleted[table] = session.execute(
                text(f"DELETE FROM `{table}` WHERE user_id = :uid"), params).rowcount
    return deleted


@account_bp.route("/account", methods=['DELETE'])
@require_auth
def delete_account():
    user_id = g.current_user_id
    if user_id in PROTECTED_USER_IDS:
        return ApiResponse.error("서비스 운영에 쓰는 계정이라 삭제할 수 없습니다.", status=403)

    body = request.get_json(silent=True) or {}
    try:
        reason = blocked_reason(g.db, user_id)
        if reason:
            g.db.rollback()
            return ApiResponse.error(reason, status=400)

        has_apple = g.db.execute(text(
            "SELECT 1 FROM user_login_type WHERE user_id = :uid AND login_type = 'APPLE'"), {"uid": user_id}).first()
        if has_apple:
            code = body.get('appleAuthorizationCode')
            if not code and not body.get('skipAppleRevoke'):
                g.db.rollback()
                return ApiResponse.error("Apple 계정 확인이 필요해요.", status=409)
            if code:
                try:
                    revoked = authServiceImpl.revokeAppleToken(g.db, code)
                except Exception as e:   # 키 형식 오류 등 — 해지 실패로 탈퇴를 막지 않는다
                    logging.exception(e)
                    revoked = False
                logging.warning(f"[account] Apple 연결 해지 user_id={user_id} revoked={revoked}")

        deleted = delete_user_rows(g.db, user_id)
        g.db.commit()
        logging.warning(f"[account] 계정 삭제 user_id={user_id} rows={deleted}")
        return ApiResponse.success(None)
    except Exception as e:
        g.db.rollback()
        logging.exception(e)
        return ApiResponse.error("계정 삭제에 실패했습니다. 잠시 후 다시 시도해 주세요.")
