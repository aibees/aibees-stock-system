"""비밀상회의 AI 콘텐츠 서비스 — private 회원뿐이라 하루 생성 한도를 넉넉하게(SECRET_LIMITS).
2026-12-07 큐 전환: API 는 AI·KIS 를 부르지 않는다(news_kis_factory 없음). 생성은 비밀 AI 워커(app.workers.ai_job_worker)가 한다."""
from web_shared.services.anthropic.stockAiContentService import SECRET_LIMITS, StockAiContentService


def secret_content_service() -> StockAiContentService:
    return StockAiContentService(default_limits=SECRET_LIMITS)
