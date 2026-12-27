-- ============================================================================
-- stock/018_sell_step_profit.sql  (2026-12-27)  ※ 실전 매도 설정 — 사용자(대표) 승인 2026-12-27
--
-- 계단식 익절: +10% 에 닿으면 매도선을 +10% 에 두고 5% 오를 때마다 한 칸씩 올린다.
--   매도선으로 되밀리면 전량 매도, +50% 도달 시 전량 매도. 손절 -10% 는 그대로다.
--   최대 보유는 10 → 20거래일로 늘린다(연장 없음).
--   켜면 take_profit_pct(+15%)와 다른 트레일링 라인 대신 계단만 쓴다. 값은 그대로 남아 끄면 바로 돌아간다.
--
-- ⚠ 순서: ① ALTER → 워커·배치·비밀상회 API·양봉 API 배포 → ② UPDATE
--   모델(UserOptionReco)에 열이 추가돼, 열이 없는 DB 에 배포하면 설정 조회가 실패한다.
--   ② 는 워커가 설정 폴링으로 읽는다(재시작 불필요). 보유 중인 종목에도 바로 적용된다.
--   ALTER 를 다시 실행하면 Duplicate column 오류가 난다(이미 적용됐다는 뜻이니 무시).
--
-- 확인:     SELECT user_id, trail_step_use, trail_step_start_pct, trail_step_pct, trail_step_max_pct, max_hold_bars FROM stock.user_option_reco;
-- 되돌리기: UPDATE stock.user_option_reco SET trail_step_use = 0, max_hold_bars = 10, max_hold_bars_hard = 10 WHERE user_id BETWEEN 1 AND 6;
-- ============================================================================

-- ① 열 추가 (이것만으로는 매매 동작이 바뀌지 않는다)
ALTER TABLE stock.user_option_reco
  ADD COLUMN trail_step_use       TINYINT(1)    NULL COMMENT '계단식 익절 사용. NULL·0=미사용' AFTER trail_fib_level,
  ADD COLUMN trail_step_start_pct DECIMAL(6, 4) NULL COMMENT '첫 계단 수익률. NULL=0.10' AFTER trail_step_use,
  ADD COLUMN trail_step_pct       DECIMAL(6, 4) NULL COMMENT '계단 간격. NULL=0.05' AFTER trail_step_start_pct,
  ADD COLUMN trail_step_max_pct   DECIMAL(6, 4) NULL COMMENT '도달 즉시 전량 매도. NULL=0.50' AFTER trail_step_pct;

-- ② 켜기 (배포가 끝난 뒤 실행)
UPDATE stock.user_option_reco
   SET trail_step_use       = 1,
       trail_step_start_pct = 0.1000,
       trail_step_pct       = 0.0500,
       trail_step_max_pct   = 0.5000,
       max_hold_bars        = 20,
       max_hold_bars_hard   = 20,
       time_stop_extend     = 0
 WHERE user_id BETWEEN 1 AND 6;
