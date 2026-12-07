"""
비밀 AI 워커 진입점 — 큐 처리는 web_shared.workers.ai_job_worker(양봉과 공용, 2026-12-07).

실행:  python -m app.workers.ai_job_worker        (py-secret-api/docker-compose.yml 의 ai-worker 서비스, 1개만)
비밀만의 것:
  - DB 는 stock 스키마(.env 의 DB_URL) — stock.stock_ai_job 큐, stock.user_notification 알림함.
  - 한도 기본값 SECRET_LIMITS(30·300) — secret_content_service
  - KIS 는 5번 사용자(비밀 공용 조회 계정) 키(DB user_detail, 토큰은 stock.kis_access_token 공용). KIS_CREDS_FILE 은 넣지 않는다.
    API 가 KIS 를 부르던 재무·뉴스를 이 프로세스로 모아 토큰 발급(1분 1회) 충돌을 줄인다.
  - 완료 알림은 요청한 사람(구독자)에게만 알림함 + 푸시(stock.device_push_token, 배치 서버가 등록).
"""
from web_shared.workers.ai_job_worker import run_worker


def _content_service():
    from app.services.anthropic.content import secret_content_service
    return secret_content_service()


def main():
    run_worker(_content_service)


if __name__ == "__main__":
    main()
