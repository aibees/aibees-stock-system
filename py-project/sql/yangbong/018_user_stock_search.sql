-- ============================================================================
-- yangbong/018_user_stock_search.sql  (2026-12-08)
--
-- 종목 심층 분석(/stock/info) '최근 검색' — 사람마다 최근 연 종목 최대 20개.
--   종목마다 1행. 같은 종목을 다시 열면 시각을 갱신하고 횟수를 1 올린다(ON DUPLICATE KEY UPDATE).
--   20개를 넘는 오래된 행은 저장할 때 API 가 지운다(router_stocks.py, 배치 없음).
--   직접 검색뿐 아니라 업종·매수추천·홈에서 종목을 눌러 들어와도 남는다(화면 stockSearchHandler 에서 기록).
--   stock_name 은 종목 마스터 이름을 우선 쓰고, 없을 때만 화면이 보낸 이름을 쓴다.
--   탈퇴하면 함께 지운다(router_account._ACCOUNT_DELETE_TABLES).
--
-- 적용 순서: 이 SQL → 양봉상회 API 배포 → 화면 배포. 여러 번 실행해도 된다.
-- 이 SQL 보다 API 가 먼저 배포돼도 조회는 빈 목록, 저장은 실패로 끝나고 종목 분석 화면은 그대로 동작한다.
-- ============================================================================

CREATE TABLE IF NOT EXISTS yangbong.user_stock_search (
    user_id          INT           NOT NULL,
    stock_code       VARCHAR(12)   NOT NULL,
    stock_name       VARCHAR(100)  NOT NULL COMMENT '마지막으로 열었을 때 이름',
    search_cnt       INT           NOT NULL DEFAULT 1 COMMENT '연 횟수',
    last_searched_at DATETIME      NOT NULL,
    PRIMARY KEY (user_id, stock_code),
    KEY ix_user_stock_search_recent (user_id, last_searched_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci COMMENT='종목 심층 분석 최근 검색(사람당 최대 20). 탈퇴 시 삭제';

GRANT SELECT, INSERT, UPDATE, DELETE ON yangbong.user_stock_search TO 'yangbong'@'%';
