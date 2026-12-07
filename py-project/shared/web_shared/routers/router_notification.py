"""
앱 내 알림함 읽기 — 양봉·비밀 공용 (url_prefix = /api/v1/notifications), 모두 로그인 필요. 2026-12-07 web_shared 로 이동.
  GET   ?page=0&size=20       → {items:[…], total, unread_count}
  GET   /unread-count         → {unread_count}
  PATCH /<id>/read            → 읽음
  POST  /read-all             → 모두 읽음
알림은 각 서버의 AI 워커가 쓴다(요청한 사람에게만). 표는 각 스키마의 user_notification.
푸시 토큰 등록(/api/v1/notify)은 서버마다 다르다 — 양봉은 양봉 API, 비밀은 배치 서버.
"""
import logging

from flask import Blueprint, g, request

from web_shared.auth.decorators import require_auth
from web_shared.http.response import ApiResponse
from web_shared.services.notificationService import NotificationService

logger = logging.getLogger(__name__)

MAX_PAGE_SIZE = 50


def create_notification_blueprint(notificationServiceImpl: NotificationService | None = None) -> Blueprint:
    notificationServiceImpl = notificationServiceImpl or NotificationService()
    notification_bp = Blueprint("notification", __name__)

    @notification_bp.route("", methods=["GET"])
    @require_auth
    def list_notifications():
        try:
            page = max(0, int(request.args.get("page", 0)))
            size = min(MAX_PAGE_SIZE, max(1, int(request.args.get("size", 20))))
        except ValueError:
            return ApiResponse.error("page·size 는 숫자여야 합니다.")
        try:
            return ApiResponse.success(notificationServiceImpl.list(g.db, g.current_user_id, page, size))
        except Exception as e:  # noqa: BLE001
            logger.error(f"[notification] list: {e}", exc_info=True)
            return ApiResponse.error("알림을 불러오지 못했어요.", status=500)


    @notification_bp.route("/unread-count", methods=["GET"])
    @require_auth
    def unread_count():
        try:
            return ApiResponse.success({"unread_count": notificationServiceImpl.unread_count(g.db, g.current_user_id)})
        except Exception as e:  # noqa: BLE001
            logger.error(f"[notification] unread-count: {e}", exc_info=True)
            return ApiResponse.error("알림을 불러오지 못했어요.", status=500)


    @notification_bp.route("/<int:notification_id>/read", methods=["PATCH"])
    @require_auth
    def read_one(notification_id):
        try:
            notificationServiceImpl.mark_read(g.db, g.current_user_id, notification_id)
            return ApiResponse.success(None)
        except Exception as e:  # noqa: BLE001
            g.db.rollback()
            logger.error(f"[notification] read {notification_id}: {e}", exc_info=True)
            return ApiResponse.error("읽음 처리를 하지 못했어요.", status=500)


    @notification_bp.route("/read-all", methods=["POST"])
    @require_auth
    def read_all():
        try:
            return ApiResponse.success({"updated": notificationServiceImpl.mark_all_read(g.db, g.current_user_id)})
        except Exception as e:  # noqa: BLE001
            g.db.rollback()
            logger.error(f"[notification] read-all: {e}", exc_info=True)
            return ApiResponse.error("읽음 처리를 하지 못했어요.", status=500)

    return notification_bp
