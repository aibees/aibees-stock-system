-- ============================================================================
-- stock/014_wave2_buy_rule.sql  (2026-12-27)  ※ 실행하지 않아도 새 기준(EYE)이 기본으로 적용된다
--
-- ⚠ 비밀상회(private 고객) 실전 자동매매 매수 조건. 사용자(대표) 승인 2026-12-27.
--   EYE     : 게이트 통과 2파 중 거래량 조건을 넘은 것 + 눈 모양 신호 (코드 기본값)
--   PREMIUM : 이전 기준(게이트 통과 2파만)
-- 배치가 매 실행마다 읽는다(재시작 불필요). 이전 기준으로 되돌리려면 아래에서 'EYE' 를 'PREMIUM' 으로 바꿔 실행한다.
-- ============================================================================
INSERT INTO stock.master_codes (`system`, source, category, code, `desc`) VALUES
    ('stock', 'setting', 'batch', 'WAVE2_BUY_RULE', 'EYE')
ON DUPLICATE KEY UPDATE `desc` = VALUES(`desc`);
