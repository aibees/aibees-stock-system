-- ============================================================================
-- stock/010_user_option_reco_max_slots.sql  (2026-12-14)
--
-- 분산매수(N칸) 설정 열 추가. 설계: py-stock-batch/spec_docs/docs_slot_buy_spec.md
--   max_slots = 동시 보유 최대 종목 수. NULL·1 = 지금처럼 1포지션(동작 변화 없음).
--   2 이상이면 워커가 매수타겟 위에서부터 빈 칸 수만큼 사고, 칸당 금액은 min(예수금, 평가 총자산 ÷ N).
--
-- ⚠ 배포 순서: 이 ALTER 를 **먼저** 실행한 뒤 워커·secret API 를 배포한다.
--   모델(UserOptionReco)에 열이 추가돼, 열이 없는 DB 에서는 설정 조회 자체가 실패한다.
--   ALTER 는 재실행하면 Duplicate column 오류가 난다(이미 적용됐다는 뜻이니 무시).
--
-- 이 파일은 열만 추가한다. 값은 모두 NULL 이라 실행해도 매매 동작은 바뀌지 않는다.
-- 매도 설정(손절·트레일·보유 봉)은 바꾸지 않는다(009 는 보호 대상).
--
-- 사용(예: 1번 유저를 5칸으로) — 워커가 설정 폴링으로 재시작 없이 반영한다:
--   UPDATE stock.user_option_reco SET max_slots = 5 WHERE user_id = 1;
-- 되돌리기(1포지션):
--   UPDATE stock.user_option_reco SET max_slots = NULL WHERE user_id = 1;
-- 확인:
--   SELECT user_id, max_slots, realtime_buy FROM stock.user_option_reco ORDER BY user_id;
-- ============================================================================

ALTER TABLE stock.user_option_reco
  ADD COLUMN max_slots INT NULL COMMENT '분산매수 동시 보유 최대 종목 수. NULL·1=1포지션' AFTER realtime_buy;
