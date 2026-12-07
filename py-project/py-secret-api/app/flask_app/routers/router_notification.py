"""
앱 내 알림함 — 비밀상회 (url_prefix = /api/v1/notifications), 2026-12-07.
경로는 web_shared.routers.router_notification(양봉과 공용). 알림은 비밀 AI 워커가 요청한 사람에게만 쓴다(stock.user_notification).
푸시 토큰 등록은 여기 없다 — 비밀상회 앱은 배치 서버(/api/v1/notify/register)로 등록한다.
"""
from web_shared.routers.router_notification import create_notification_blueprint

notification_bp = create_notification_blueprint()
