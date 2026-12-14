-- ============================================================================
-- stock/011_trade_buy_target_wave2.sql  (2026-12-14)
--
-- 눌림목 구간종목 — 그날 2파 하락 추세선 돌파 신호(거래량 2배↑) **전체**를 게이트 결과와 함께 담는다.
--   매수추천 화면의 '눌림목 구간종목' 탭이 읽는다. 게이트(변동성 상위 1/3·시장 폭 40%)를 통과해 순위가 붙은 종목은
--   지금처럼 trade_buy_target_stock(프리미엄, 워커가 사는 목록)에도 들어간다 — 이 테이블은 화면 표시용이다.
--   워커는 이 테이블을 읽지 않는다. 실전 게이트·순위 산정은 바꾸지 않았다(StockBuyCheckJob 은 결과를 따로 저장만 한다).
--
-- 저장: StockBuyCheckJob(20:30 최종 · 장중 매시 갱신) — 그날(ymd) 행을 지우고 다시 쓴다.
-- 배포 순서: 이 SQL 을 먼저 실행한 뒤 배치·secret API 를 배포한다(테이블이 없으면 저장만 실패하고 배치는 계속된다).
-- 재실행: CREATE TABLE IF NOT EXISTS 라 다시 실행해도 된다.
--
-- 확인:
--   SELECT ymd, stock_name, vol_ratio, vol_pct, breadth, gate_pass, gate_note, composite_rank_no
--     FROM stock.trade_buy_target_wave2 ORDER BY ymd DESC, vol_ratio DESC LIMIT 30;
-- ============================================================================

CREATE TABLE IF NOT EXISTS stock.trade_buy_target_wave2 (
  ymd                VARCHAR(8)    NOT NULL COMMENT '신호일(YYYYMMDD)',
  stock_code         VARCHAR(45)   NOT NULL,
  stock_name         VARCHAR(45)   NULL,
  open               DECIMAL(18,8) NULL,
  high               DECIMAL(18,8) NULL,
  low                DECIMAL(18,8) NULL,
  close              DECIMAL(18,8) NULL,
  volume             DECIMAL(18,8) NULL,
  rate               VARCHAR(45)   NULL COMMENT '전일 대비 등락률(trade_buy_target_stock.rate 와 같은 형식)',
  vol_ratio          DECIMAL(10,4) NULL COMMENT '거래량 ÷ 직전 20일 평균',
  retr               DECIMAL(6,4)  NULL COMMENT '2파 되돌림 비율(0.382~0.786)',
  since_h1           INT           NULL COMMENT '1파 고점 이후 봉 수',
  to_h1              DECIMAL(8,4)  NULL COMMENT '1파 고점까지 남은 상승률(0.10 = +10%)',
  vol_pct            DECIMAL(6,4)  NULL COMMENT '그날 모집단 안 20일 변동성 백분위(게이트 기준)',
  breadth            DECIMAL(6,4)  NULL COMMENT '그날 시장 폭(모집단 중 종가 > 20일선 비율)',
  gate_pass          CHAR(1)       NULL COMMENT 'Y = 실전 게이트 통과',
  gate_note          VARCHAR(45)   NULL COMMENT '게이트 결과 설명(통과·변동성 미달·시장 폭 미달)',
  composite_rank_no  INT           NULL COMMENT '프리미엄 순위(게이트 통과 후 거래량 배수 순 1~10). 없으면 NULL',
  shape_proba        DECIMAL(6,4)  NULL,
  created_date       DATETIME      NULL,
  PRIMARY KEY (ymd, stock_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='눌림목 구간종목(2파 신호 전체 + 게이트 결과)';
