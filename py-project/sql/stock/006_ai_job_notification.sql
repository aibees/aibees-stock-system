-- ============================================================================
-- stock/006_ai_job_notification.sql  (2026-12-07)
--
-- 비밀상회 AI 분석도 양봉상회처럼 작업 큐 + 전용 AI 워커로 처리한다. 같은 구조: yangbong/008_ai_job_notification.sql
-- 설계: meetings/설계_2026-11-18_AI분석-비동기화.md
--
-- 왜: 비밀상회 API 는 AI 생성(수십 초)을 요청 안에서 기다려 gunicorn 워커를 묶고, 재무 지표 때문에
--     API 프로세스(4개)마다 KIS 토큰을 따로 받아 1분 1회 제한(EGW00133)에 부딪혔다.
--     이제 API 는 이 표에 쌓기만 하고, 비밀 AI 워커(프로세스 1개, 1번 사용자 KIS 키)가 꺼내 처리한다.
--
--   stock_ai_gen_log        : AI 생성 기록(하루 한도). ⚠ 2026-12-07 확인 — stock/002 가 운영 DB 에 적용돼 있지 않아
--                             관리자(1번) 외 회원은 AI 생성이 늘 거절되고 있었다. 002 와 같은 내용을 여기 다시 넣는다.
--   stock_ai_job            : 생성 작업 1건. 같은 종목·섹션의 진행 중(QUEUED·RUNNING) 작업은 1건만(active_key UNIQUE).
--   stock_ai_job_subscriber : 그 작업을 요청한 사람들(새로고침을 누른 사람). 완료되면 이 사람들에게만 알린다.
--                             뉴스·재무 자동 작업은 구독자가 없어 알림도 없다.
--   user_notification       : 앱 내 알림함. 푸시는 기존 stock.device_push_token(배치 서버가 등록)으로 보낸다.
--   stock_finance_snapshot  : 재무 지표(KIS) 캐시. API 는 KIS 를 부르지 않고 이 표만 읽는다.
--   master_codes            : stock/setting/ai — AI_WORKER_CONCURRENCY(워커 동시 실행 수), 하루 한도(002 와 같음).
--
-- 적용 순서: 이 SQL → 비밀상회 API·AI 워커 배포. (API 를 먼저 배포하면 새로고침·뉴스·재무가 테이블 없음으로 실패한다)
-- 여러 번 실행해도 된다(CREATE IF NOT EXISTS · INSERT IGNORE).
-- 확인:
--   SHOW TABLES FROM stock LIKE 'stock_ai_%';
--   SHOW TABLES FROM stock LIKE 'user_notification';
--   SHOW TABLES FROM stock LIKE 'stock_finance_snapshot';
--   SELECT code, `desc` FROM stock.master_codes WHERE `system` = 'stock' AND source = 'setting' AND category = 'ai';
--   -- 진행 중 작업: SELECT job_id, stock_code, section, status, created_at FROM stock.stock_ai_job WHERE active_key IS NOT NULL;
-- 되돌리기(이 SQL 로 만든 것만):
--   DROP TABLE stock.stock_ai_job_subscriber, stock.stock_ai_job, stock.user_notification, stock.stock_finance_snapshot;
--   DELETE FROM stock.master_codes WHERE `system` = 'stock' AND source = 'setting' AND category = 'ai' AND code = 'AI_WORKER_CONCURRENCY';
-- 계정: 비밀상회 API·워커는 stock 계정으로 붙는다(stock 스키마의 다른 표와 같다). 별도 GRANT 없음.
-- ============================================================================

-- ① AI 생성 기록 (stock/002 와 같음)
CREATE TABLE IF NOT EXISTS stock.stock_ai_gen_log (
    log_id      BIGINT      NOT NULL AUTO_INCREMENT,
    user_id     INT         NOT NULL,
    stock_code  VARCHAR(20) NOT NULL,
    section     VARCHAR(20) NOT NULL COMMENT 'overview | theme | news',
    created_at  DATETIME    NOT NULL COMMENT 'API 서버(KST) 시각',
    PRIMARY KEY (log_id),
    KEY idx_stock_ai_gen_log_created (created_at),
    KEY idx_stock_ai_gen_log_user (user_id, created_at)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = 'AI 분석 생성 기록(하루 생성 한도 계산)';

-- ② 작업 큐
CREATE TABLE IF NOT EXISTS stock.stock_ai_job (
    job_id        BIGINT       NOT NULL AUTO_INCREMENT,
    stock_code    VARCHAR(20)  NOT NULL,
    section       VARCHAR(20)  NOT NULL COMMENT 'overview | theme | news | finance',
    status        VARCHAR(10)  NOT NULL DEFAULT 'QUEUED' COMMENT 'QUEUED | RUNNING | DONE | FAILED',
    priority      TINYINT      NOT NULL DEFAULT 5 COMMENT '작을수록 먼저. 사용자 요청 1, 재무 3, 뉴스 자동 5',
    created_by    INT          NULL     COMMENT '작업을 만든 user_id. 뉴스·재무 자동 작업은 NULL',
    force_flag    CHAR(1)      NOT NULL DEFAULT 'N' COMMENT '관리자 쿨다운 우회',
    gen_log_id    BIGINT       NULL     COMMENT '차감한 stock_ai_gen_log.log_id — 실패하면 지워서 환불',
    attempts      TINYINT      NOT NULL DEFAULT 0,
    error_user    VARCHAR(255) NULL     COMMENT '사용자에게 보여 줄 문구',
    error_detail  TEXT         NULL     COMMENT '원문(로그용, API 로 내보내지 않음)',
    created_at    DATETIME     NOT NULL COMMENT 'API 서버(KST) 시각',
    started_at    DATETIME     NULL,
    finished_at   DATETIME     NULL,
    -- 진행 중일 때만 값이 있고 끝나면 NULL → UNIQUE 가 "진행 중 작업은 종목·섹션당 1건"만 막는다(NULL 은 중복 허용).
    active_key    VARCHAR(40)  AS (IF(status IN ('QUEUED', 'RUNNING'), CONCAT(stock_code, ':', section), NULL)) STORED,
    PRIMARY KEY (job_id),
    UNIQUE KEY uk_stock_ai_job_active (active_key),
    KEY idx_stock_ai_job_queue (status, priority, created_at),
    KEY idx_stock_ai_job_stock (stock_code, section, created_at)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = 'AI 분석 생성 작업 큐';

-- ③ 작업을 요청한 사람(알림 받을 사람)
CREATE TABLE IF NOT EXISTS stock.stock_ai_job_subscriber (
    job_id      BIGINT   NOT NULL,
    user_id     INT      NOT NULL,
    created_at  DATETIME NOT NULL,
    PRIMARY KEY (job_id, user_id),
    KEY idx_stock_ai_job_subscriber_user (user_id, created_at)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = 'AI 분석 작업을 요청한(기다리는) 사용자';

-- ④ 앱 내 알림함
CREATE TABLE IF NOT EXISTS stock.user_notification (
    notification_id  BIGINT       NOT NULL AUTO_INCREMENT,
    user_id          INT          NOT NULL,
    type             VARCHAR(20)  NOT NULL COMMENT 'AI_DONE | AI_FAILED',
    title            VARCHAR(100) NOT NULL,
    body             VARCHAR(255) NULL,
    link             VARCHAR(255) NULL     COMMENT '앱 안 경로. 예: /stock/info?stock_code=005930&tab=basis',
    ref_id           BIGINT       NULL     COMMENT 'AI_* 는 stock_ai_job.job_id',
    created_at       DATETIME     NOT NULL,
    read_at          DATETIME     NULL,
    PRIMARY KEY (notification_id),
    KEY idx_user_notification_user (user_id, created_at),
    KEY idx_user_notification_unread (user_id, read_at)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '앱 내 알림함';

-- ⑤ 재무 지표 캐시
CREATE TABLE IF NOT EXISTS stock.stock_finance_snapshot (
    stock_code  VARCHAR(20) NOT NULL,
    data        JSON        NOT NULL COMMENT 'KisEngine.get_fundamentals 결과',
    fetched_at  DATETIME    NOT NULL,
    PRIMARY KEY (stock_code)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COMMENT = '재무 지표 캐시(AI 워커가 KIS 로 채움)';

-- ⑥ 공통코드 — 워커 동시 실행 수, 하루 생성 한도(비밀상회 기본 30·300, 002 와 같음)
INSERT IGNORE INTO stock.master_codes (`system`, source, category, code, `desc`) VALUES
    ('stock', 'setting', 'ai', 'AI_WORKER_CONCURRENCY', '3'),
    ('stock', 'setting', 'ai', 'GEN_PER_USER_DAY',      '30'),
    ('stock', 'setting', 'ai', 'GEN_TOTAL_DAY',         '300');
-- ============================================================================
