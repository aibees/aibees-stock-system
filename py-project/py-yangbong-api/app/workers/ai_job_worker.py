"""
양봉 AI 워커 진입점 — 큐 처리는 web_shared.workers.ai_job_worker(2026-12-07 비밀상회와 공용화).

실행:  python -m app.workers.ai_job_worker        (py-yangbong-api/docker-compose.yml 의 ai-worker 서비스)
양봉만의 것:
  - 한도 기본값 YANGBONG_LIMITS(공개 가입이라 낮게) — yangbong_content_service
  - KIS 키는 파일(KIS_CREDS_FILE, compose 가 넣는다). 양봉 DB 에는 KIS 키가 없다.
  - 오늘의 경제 이슈(sql/yangbong/014): 1분마다 만들 차례인지 본다(daily_issue_service.run_due).
"""
import logging

from web_shared.workers.ai_job_worker import run_worker

log = logging.getLogger("ai_worker")

DAILY_ISSUE_CHECK_SECONDS = 60


def _daily_issue(session):
    from app.services import daily_issue_service
    if daily_issue_service.run_due(session):
        log.info("오늘의 경제 이슈 만들기 완료")


def _content_service():
    from app.services.anthropic.content import yangbong_content_service
    return yangbong_content_service()


def main():
    run_worker(_content_service, periodic=[("오늘의 경제 이슈", DAILY_ISSUE_CHECK_SECONDS, _daily_issue)])


if __name__ == "__main__":
    main()
