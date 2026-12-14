-- ============================================================================
-- yangbong/017_kis_access_token.sql  (2026-12-07)
--
-- KIS 접속 토큰 공용 저장소. 같은 앱키로 발급한 토큰을 여러 프로세스·컨테이너가 같이 쓴다.
-- 코드: shared/stock_shared/kis/token_store.py (create_pykis 가 기본으로 쓴다)
--
-- 왜: KIS 는 앱키당 토큰 발급을 1분 1회로 제한한다(EGW00133). 예전엔 컨테이너마다 pykis 파일 캐시로 따로 발급해
--     같은 1번 사용자 키를 쓰는 비밀 API·비밀 AI 워커·배치·매매 워커가 서로 부딪혔다.
--   token_key       : sha256(앱키|시크릿|도메인). 앱키·시크릿 원문은 남기지 않는다.
--   token_json      : pykis KisAccessToken 원본(JSON). 토큰 값이 들어 있다 — 이 표는 KIS 앱키(user_detail)와 같은 수준으로 다룬다.
--   expired_at      : 만료 시각(KST). 10분 안 남으면 새로 받는다.
--   last_attempt_at : 마지막 발급 시도(KST). 61초 안에는 다시 부르지 않고 기다린다. 실패 사유는 last_error.
--
-- 이 표가 없으면 코드는 예전 방식(직접 발급 + 파일 캐시)으로 돈다. 그래서 배포 전후 아무 때나 적용해도 된다.
-- 여러 번 실행해도 된다(CREATE IF NOT EXISTS).
-- 확인:  SELECT kis_id, domain, expired_at, issued_at, issued_by, last_attempt_at, last_error FROM yangbong.kis_access_token;
-- 토큰 강제 재발급(다음 요청 때): DELETE FROM yangbong.kis_access_token WHERE kis_id = '<KIS ID>';
-- 되돌리기:  DROP TABLE yangbong.kis_access_token;
-- ============================================================================

CREATE TABLE IF NOT EXISTS yangbong.kis_access_token (
    token_key       CHAR(64)     NOT NULL COMMENT 'sha256(앱키|시크릿|도메인)',
    domain          VARCHAR(10)  NOT NULL COMMENT 'real | virtual',
    kis_id          VARCHAR(50)  NOT NULL DEFAULT '' COMMENT 'KIS HTS ID(확인용)',
    token_json      TEXT         NULL     COMMENT 'pykis KisAccessToken 원본 JSON',
    expired_at      DATETIME     NULL     COMMENT '만료 시각(KST)',
    issued_at       DATETIME     NULL     COMMENT '발급 시각(KST)',
    issued_by       VARCHAR(100) NULL     COMMENT '발급한 호스트:pid',
    last_attempt_at DATETIME     NULL     COMMENT '마지막 발급 시도(KST)',
    last_error      VARCHAR(500) NULL     COMMENT '마지막 발급 실패 사유',
    updated_at      DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (token_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='KIS 접속 토큰 공용 저장소';
