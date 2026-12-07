"""
AI 분석 생성 작업 — 비밀상회 (url_prefix = /api/v1/anthropic/stock-analysis), 2026-12-07 큐 전환.
경로·동작은 web_shared.routers.router_ai_job(양봉과 공용). 여기서는 비밀 한도로 만든 서비스를 넣는다.
router_anthropic(옛 POST /stock-analysis/<section>)·router_stocks(재무)가 aiJobServiceImpl·request_job 을 같이 쓴다.
"""
from web_shared.routers.router_ai_job import create_ai_job_blueprint
from web_shared.services.anthropic.aiJobService import AiJobService
from app.services.anthropic.content import secret_content_service

aiJobServiceImpl = AiJobService(secret_content_service())
ai_job_bp = create_ai_job_blueprint(aiJobServiceImpl)
request_job = ai_job_bp.request_job
