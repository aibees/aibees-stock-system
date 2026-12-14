"""
비밀상회 종목 라우트 — 공용 경로는 web_shared.routers.router_stocks, 여기는 비밀상회 전용만(2026-11-19).

    GET /api/v1/stocks/id/<stock_code>/finance   개별종목 재무지표 — API 는 KIS 를 부르지 않는다(2026-12-07). AI 워커가 채운 캐시
                                                  (stock_finance_snapshot)를 읽고, 없거나 10분 지났으면 finance 작업을 넣는다.
    GET /api/v1/stocks/buy-target/table?source=basic|premium|wave2&ymd=   매수추천을 테이블 하나에서만(베이직·프리미엄·눌림목 탭)
시세 출처는 KIS(장중 봉 포함, KIS_ENABLED=false·키 없음이면 DB 일봉) — KisBarSource.
최우선타겟(/buy-target/priority)은 router_priority_target.
"""
import logging
import traceback

from flask import g, request

from web_shared.auth.decorators import require_auth
from web_shared.auth.features import with_extra_features
from web_shared.constants.Literal import Literal
from web_shared.dao.roleMenuDao import RoleMenuDao
from web_shared.services.stocks import RecoLevel
from web_shared.http.response import ApiResponse
from web_shared.routers.router_stocks import create_stocks_blueprint
from web_shared.services.stocks.StockService import StockService
from app.flask_app.routers.router_ai_job import aiJobServiceImpl
from app.services.stocks.kisBarSource import KisBarSource

stockServiceImpl = StockService(bar_source=KisBarSource())

stocks_bp = create_stocks_blueprint(stockServiceImpl)


# 개별종목 재무지표 (재무 탭) — 양봉과 같다(2026-12-07 큐 전환).
#   GET /id/<code>/finance → data {per, pbr, eps, bps, roe, peg, …}(캐시 없으면 null), 최상위 fetched_at·stale·finance_job.
#   캐시가 없거나 10분 지났으면 finance 작업을 넣는다 → 화면이 finance_job 을 폴링해 다 되면 다시 부른다.
@stocks_bp.route("/id/<stock_code>/finance")
@require_auth
def select_stock_finance(stock_code):
    if not (len(stock_code) == 6 and stock_code.isalnum()):
        return ApiResponse.error("종목코드 형식이 아닙니다.")
    try:
        res = aiJobServiceImpl.finance(g.db, stock_code)
        return ApiResponse.success(res["data"], extra={
            "fetched_at": res["fetched_at"], "stale": res["stale"], "finance_job": res["job"]})
    except Exception as e:  # noqa: BLE001
        logging.error(f"[stocks/finance] {stock_code}: {e}")
        return ApiResponse.error("재무 지표를 불러오지 못했습니다.")


# 매수추천 — 테이블 하나에서만(비밀상회 매수추천 화면의 베이직·프리미엄 탭, 2026-11-25)
#   GET /buy-target/table?source=basic|premium&ymd=YYYYMMDD
#     basic   → trade_buy_target_basic(기본 알고리즘)
#     premium → trade_buy_target_stock(2파 종합순위 — 워커가 사는 목록. 테이블 그대로, 고급 단계의 shape 하한은 걸지 않는다)
#     wave2   → trade_buy_target_wave2(눌림목 구간종목 — 2파 신호 전체 + 실전 게이트 결과, 2026-12-14). 프리미엄과 같은 열람 단계
#   공용 /buy-target 과 같은 열람 규칙: 프리미엄은 고급 단계(RECO_ADVANCED·WORKER_USER) 이상만,
#   기본 단계 사용자에게는 고급 전용 필드(RecoLevel.ADVANCED_ONLY_FIELDS)를 지운다.
_roleMenuDao = RoleMenuDao()


@stocks_bp.route('/buy-target/table')
@require_auth
def select_buy_target_by_table():
    source = request.args.get('source')
    if source not in ('basic', 'premium', 'wave2'):
        return ApiResponse.error("source 는 basic·premium·wave2 중 하나여야 합니다.", status=400)
    lite = request.args.get("lite") in ("1", "true", "Y")
    try:
        auth_ids = _roleMenuDao.select_user_auth_ids(g.db, g.current_user_id)
        features = with_extra_features(g.db, g.current_user_id, _roleMenuDao.select_features_for_user(g.db, auth_ids))
        level = RecoLevel.user_level(auth_ids, features)
        if source in ('premium', 'wave2') and level < RecoLevel.LEVEL_ADVANCED:
            return ApiResponse.error("프리미엄 추천을 볼 권한이 없습니다.", status=403)

        rows = stockServiceImpl.get_buy_target_stock_list(
            g.db, {Literal.YMD: request.args.get(Literal.YMD)}, lite=lite, source=source)
        if level < RecoLevel.LEVEL_ADVANCED:
            for it in rows:
                for k in RecoLevel.ADVANCED_ONLY_FIELDS:
                    it.pop(k, None)
        return ApiResponse.success(rows)
    except Exception as e:
        logging.error(f"[stocks/buy-target/table] {source}: {e}")
        traceback.print_exc()
        return ApiResponse.error("매수추천을 불러오지 못했습니다.")
