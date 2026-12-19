-- ============================================================================
-- stock/012_sell_tp15_sl10_hold10.sql  (2026-12-19)  ※ 미실행 — 사용자(대표) 승인 후 실행
--
-- ⚠ 비밀상회(private 고객) 실전 자동매매 매도 설정. 승인 없이 실행하거나 되돌리지 말 것.
-- 매도 조건만 바꾼다. 매수(buy_order·종합순위·실전 게이트·master_codes)는 건드리지 않는다.
--
-- 전제: 매수 쪽 2026-12-19 변경(시총 하한 100억 · 갭 차단 기본 1%)과 함께 쓴다.
-- 변경: 손절 -8% → -10% · 익절 +30% → +15% · 트레일링 끔 · 타임스탑 7 → 10거래일(연장 없음)
-- 연구(2023-01~2026-12, 2파 신호 시총≥100억·거래량 2배·실전 게이트·|갭|≤1%, 112건, 다음날 시가 진입, 비용 0.22%):
--   현행(익절 30·손절 8·7일·+20% 후 고점-2.5ATR) 승률 43.8% · 건당 +4.3% · 손익비 2.69
--   변경(익절 15·손절 10·10일)                  승률 58.9% · 건당 +4.7% · 손익비 1.58 · 평균 보유 4.8일
--     연도별 55%/+3.2 · 61%/+5.2 · 62%/+6.0 · 54%/+3.2  (현행 48/48/40/38%)
--   한 해씩 빼고 고르기(LOYO): 빠진 해 검증 승률 평균 57.1%(현행 43.7%) · 건당 +4.3%(현행 +4.0%)
--
-- 적용: 워커가 라운드마다 user_option_reco 를 읽는다 — 재시작 불필요. 보유 중 포지션에도 다음 판정부터 적용.
--
-- 되돌리기:
--   UPDATE stock.user_option_reco r JOIN stock.user_option_reco_bak_20261219 b ON b.user_id = r.user_id
--      SET r.stop_loss_pct = b.stop_loss_pct, r.take_profit_pct = b.take_profit_pct, r.use_trailing = b.use_trailing,
--          r.trail_activate_pct = b.trail_activate_pct, r.k_trail_atr = b.k_trail_atr,
--          r.max_hold_bars = b.max_hold_bars, r.max_hold_bars_hard = b.max_hold_bars_hard, r.time_stop_extend = b.time_stop_extend;
-- ============================================================================

-- ① 백업
CREATE TABLE IF NOT EXISTS stock.user_option_reco_bak_20261219 AS
SELECT * FROM stock.user_option_reco WHERE user_id BETWEEN 1 AND 6;

-- ② 매도 설정
UPDATE stock.user_option_reco
   SET stop_loss_pct      = 0.1000,
       take_profit_pct    = 0.1500,
       use_trailing       = 0,
       max_hold_bars      = 10,
       max_hold_bars_hard = 10,
       time_stop_extend   = 0
 WHERE user_id BETWEEN 1 AND 6;
