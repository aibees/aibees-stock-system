"""
종목 분석 '최근 검색' — 양봉상회·비밀상회 공용(2026-12-08). create_stocks_blueprint 가 붙인다.
표: user_stock_search — 양봉 yangbong 스키마(sql/yangbong/018), 비밀 stock 스키마(sql/stock/008). 각 서버의 기본 스키마를 쓴다.

    GET    /api/v1/stocks/search-history          최근 순 최대 20개 [{stock_code, stock_name}]. 표가 없으면 빈 목록.
    POST   /api/v1/stocks/search-history          body {stock_code, stock_name} — 맨 앞으로 올리고(없으면 추가) 20개를 넘는 만큼 지운다. 응답은 GET 과 같다.
    DELETE /api/v1/stocks/search-history/<code>   한 종목 지우기. 응답은 GET 과 같다.
    DELETE /api/v1/stocks/search-history          전체 지우기. 응답은 빈 목록.
이름은 종목 마스터를 우선 쓰고, 마스터에 없을 때만 화면이 보낸 이름(100자까지)을 쓴다.
"""
import logging
from datetime import datetime

from flask import request, g
from sqlalchemy import bindparam, text

from stock_shared.dao.masterStockDao import MasterStockDao
from web_shared.auth.decorators import require_auth
from web_shared.http.response import ApiResponse

masterStockDaoImpl = MasterStockDao()
_SEARCH_HISTORY_MAX = 20


def _valid_code(code) -> bool:
    return isinstance(code, str) and len(code) == 6 and code.isalnum()


def _search_history(user_id: int) -> list:
    rows = g.db.execute(text("""
        SELECT stock_code, stock_name FROM user_stock_search
         WHERE user_id = :u ORDER BY last_searched_at DESC, stock_code LIMIT :n"""),
        {'u': user_id, 'n': _SEARCH_HISTORY_MAX}).all()
    return [{"stock_code": r[0], "stock_name": r[1]} for r in rows]


def register_search_history(stocks_bp):
    @stocks_bp.route('/search-history', methods=['GET'])
    @require_auth
    def get_search_history():
        try:
            return ApiResponse.success(_search_history(g.current_user_id))
        except Exception as e:  # noqa: BLE001 — 표가 없으면 빈 목록(화면은 그대로 동작)
            g.db.rollback()
            logging.warning(f"[stocks/search-history] {e}")
            return ApiResponse.success([])

    @stocks_bp.route('/search-history', methods=['POST'])
    @require_auth
    def add_search_history():
        body = request.get_json(silent=True) or {}
        code = str(body.get('stock_code') or '').strip()
        if not _valid_code(code):
            return ApiResponse.error("종목코드 형식이 아닙니다.", status=400)
        user_id = g.current_user_id
        try:
            master = masterStockDaoImpl.select_master_stock_by_id(g.db, {'stock_code': code})
            name = (master or {}).get('stock_name') or str(body.get('stock_name') or '').strip() or code
            g.db.execute(text("""
                INSERT INTO user_stock_search (user_id, stock_code, stock_name, search_cnt, last_searched_at)
                VALUES (:u, :c, :n, 1, :now)
                ON DUPLICATE KEY UPDATE stock_name = :n, search_cnt = search_cnt + 1, last_searched_at = :now"""),
                {'u': user_id, 'c': code, 'n': name[:100], 'now': datetime.now()})
            keep = [r['stock_code'] for r in _search_history(user_id)]
            g.db.execute(text("DELETE FROM user_stock_search WHERE user_id = :u AND stock_code NOT IN :keep")
                         .bindparams(bindparam('keep', expanding=True)), {'u': user_id, 'keep': keep})
            g.db.commit()
            return ApiResponse.success(_search_history(user_id))
        except Exception as e:  # noqa: BLE001
            g.db.rollback()
            logging.warning(f"[stocks/search-history] 저장 실패 {code}: {e}")
            return ApiResponse.error("최근 검색을 저장하지 못했어요.")

    @stocks_bp.route('/search-history/<stock_code>', methods=['DELETE'])
    @require_auth
    def delete_search_history_one(stock_code):
        if not _valid_code(stock_code):
            return ApiResponse.error("종목코드 형식이 아닙니다.", status=400)
        try:
            g.db.execute(text("DELETE FROM user_stock_search WHERE user_id = :u AND stock_code = :c"),
                         {'u': g.current_user_id, 'c': stock_code})
            g.db.commit()
            return ApiResponse.success(_search_history(g.current_user_id))
        except Exception as e:  # noqa: BLE001
            g.db.rollback()
            logging.warning(f"[stocks/search-history] 삭제 실패 {stock_code}: {e}")
            return ApiResponse.error("최근 검색을 지우지 못했어요.")

    @stocks_bp.route('/search-history', methods=['DELETE'])
    @require_auth
    def delete_search_history_all():
        try:
            g.db.execute(text("DELETE FROM user_stock_search WHERE user_id = :u"), {'u': g.current_user_id})
            g.db.commit()
            return ApiResponse.success([])
        except Exception as e:  # noqa: BLE001
            g.db.rollback()
            logging.warning(f"[stocks/search-history] 전체 삭제 실패: {e}")
            return ApiResponse.error("최근 검색을 지우지 못했어요.")
