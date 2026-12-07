"""
비밀상회 AI 분석 라우트 — 공용 경로는 web_shared.routers.router_anthropic, 여기는 **작업 큐로 넘기는** 경로.
2026-12-07 양봉상회와 같은 큐 방식으로 바꿨다(그 전엔 요청 안에서 바로 생성했다).

    POST /stock-analysis/overview|theme   (로그인) 작업 접수 202 → 비밀 AI 워커가 만들고 요청한 사람에게 알린다
                                          body {force} — 관리자(user_id=1)만 1시간 제한 우회
    GET  /stock-analysis/news             (로그인) 저장된 것(data) + 2시간 지났으면 작업 접수(news_job·stale)
섹션별 갱신 규칙(접수할 때 바로 검사한다 — AiJobService)
  - overview(기업개요+재무현황), theme(현재테마): 버튼(수동) 갱신, 최소 재호출 간격 1시간
    · overview는 실적발표월(2·5·8·11월)에만 갱신 가능 (전 사용자 공통, 예외 없음)
  - news(최근 공시·뉴스): 버튼 없이 조회 시 자동(구독자 없음 → 알림 없음).
API 는 Anthropic·KIS 를 부르지 않는다. 생성은 app.workers.ai_job_worker 가 한다.
"""
import logging

from flask import g

from web_shared.auth.decorators import require_auth
from web_shared.http.response import ApiResponse
from web_shared.routers.router_anthropic import create_anthropic_blueprint, unknown_stock, get_stock_code
from app.flask_app.routers.router_ai_job import aiJobServiceImpl, request_job
from app.services.anthropic.content import secret_content_service

logger = logging.getLogger(__name__)

anthropic_bp = create_anthropic_blueprint(secret_content_service())


# POST /api/v1/anthropic/stock-analysis/overview?stock_code=005930  (로그인 필요) — 작업 접수
@anthropic_bp.route("/stock-analysis/overview", methods=["POST"])
@require_auth
def refresh_overview():
    stock_code = get_stock_code()
    if not stock_code:
        return ApiResponse.error("stock_code 파라미터가 필요합니다.")
    if (bad := unknown_stock(stock_code)):
        return bad
    return request_job("overview", stock_code)


# POST /api/v1/anthropic/stock-analysis/theme?stock_code=005930  (로그인 필요) — 작업 접수
@anthropic_bp.route("/stock-analysis/theme", methods=["POST"])
@require_auth
def refresh_theme():
    stock_code = get_stock_code()
    if not stock_code:
        return ApiResponse.error("stock_code 파라미터가 필요합니다.")
    if (bad := unknown_stock(stock_code)):
        return bad
    return request_job("theme", stock_code)


# GET /api/v1/anthropic/stock-analysis/news?stock_code=005930  (로그인 필요)
#   data 는 예전처럼 저장된 내용(없으면 null), 작업 정보는 최상위 news_job·stale 로 붙인다.
@anthropic_bp.route("/stock-analysis/news", methods=["GET"])
@require_auth
def get_news():
    stock_code = get_stock_code()
    if not stock_code:
        return ApiResponse.error("stock_code 파라미터가 필요합니다.")
    if (bad := unknown_stock(stock_code)):
        return bad
    try:
        res = aiJobServiceImpl.news(g.db, stock_code)
        return ApiResponse.success(res["data"], extra={"stale": res["stale"], "news_job": res["job"]})
    except Exception as e:  # noqa: BLE001
        logger.error(e, exc_info=True)
        return ApiResponse.error("뉴스 요약을 불러오지 못했어요.", status=500)
