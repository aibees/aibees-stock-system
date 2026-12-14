-- ============================================================================
-- stock/009_sell_trail_activate_20.sql  (2026-12-14)
--
-- ⚠ 비밀상회(private 고객) 실전 자동매매 매도 설정 — 사용자(대표) 승인(2026-12-14)으로 변경. 승인 없이 바꾸거나 되돌리지 말 것.
-- 매도 조건만 바꾼다. 매수(buy_order·종합순위·실전 게이트·master_codes)는 건드리지 않는다.
--
-- 변경: 트레일링 시작점 +8% → +20% (나머지 매도 값은 003 과 같음)
--   손절 -8% · 익절 +30% · 트레일링 켬(고점 +20% 부터, 고점 − ATR 2.5배 단독) · 타임스탑 7거래일, 연장 없음
-- 대상: 트레이딩 유저 1~6 전부(사용자 지시). 5번은 지금까지 다른 매도 설정(손절 -10%·익절 +15%·트레일 꺼짐·5봉)이었고
--       이번에 1·2·3·4·6 과 같은 값으로 바뀐다. 5번의 buy_order 는 그대로 둔다.
-- 연구 근거: py-stock-batch/app/test/bt_wave2_exit_grid.py · bt_wave2_relax_exit.py
--   2023~ 현행 2파 신호 1위, 1종목 계좌: 현행 매도 58.9배 → 시작 +20% 73.1배(낙폭 -43% 같음), 25년 이후 구간에서 앞섬.
--
-- 적용: 워커가 라운드마다 user_option_reco 를 읽는다 — 재시작 불필요. 이미 보유 중인 포지션에도 다음 판정부터 적용된다
--       (보유 중 고점 +8%~+20% 사이에서 이미 켜진 트레일은, 고점이 +20% 에 못 미치면 꺼진다).
-- 백업 표는 한 번만 만든다. 다시 실행해도 백업은 처음 값을 유지한다(CREATE TABLE IF NOT EXISTS).
--
-- 확인:
--   SELECT user_id, stop_loss_pct, take_profit_pct, use_trailing, trail_activate_pct, k_trail_atr, trail_drawdown_pct,
--          trail_giveback_pct, trail_fib_use, trail_dual, max_hold_bars, max_hold_bars_hard, time_stop_extend, buy_order
--     FROM stock.user_option_reco WHERE user_id BETWEEN 1 AND 6 ORDER BY user_id;
-- 되돌리기:
--   UPDATE stock.user_option_reco r JOIN stock.user_option_reco_bak_20261214 b ON b.user_id = r.user_id
--      SET r.stop_loss_pct = b.stop_loss_pct, r.take_profit_pct = b.take_profit_pct, r.use_trailing = b.use_trailing,
--          r.trail_activate_pct = b.trail_activate_pct, r.k_trail_atr = b.k_trail_atr, r.trail_drawdown_pct = b.trail_drawdown_pct,
--          r.trail_giveback_pct = b.trail_giveback_pct, r.trail_fib_use = b.trail_fib_use, r.trail_dual = b.trail_dual,
--          r.max_hold_bars = b.max_hold_bars, r.max_hold_bars_hard = b.max_hold_bars_hard, r.time_stop_extend = b.time_stop_extend;
-- ============================================================================

-- ① 백업(지금 설정 전체)
CREATE TABLE IF NOT EXISTS stock.user_option_reco_bak_20261214 AS
SELECT * FROM stock.user_option_reco WHERE user_id BETWEEN 1 AND 6;

-- ② 매도 설정 통일(트레일링 시작 +20%)
UPDATE stock.user_option_reco
   SET stop_loss_pct      = 0.0800,
       take_profit_pct    = 0.3000,
       use_trailing       = 1,
       trail_activate_pct = 0.2000,
       k_trail_atr        = 2.50,
       trail_drawdown_pct = NULL,
       trail_giveback_pct = NULL,
       trail_fib_use      = 0,
       trail_dual         = 0,
       max_hold_bars      = 7,
       max_hold_bars_hard = 7,
       time_stop_extend   = 0
 WHERE user_id BETWEEN 1 AND 6;
