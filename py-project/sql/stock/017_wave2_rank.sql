-- ============================================================================
-- stock/017_wave2_rank.sql  (2026-12-27)  ※ 실행하지 않아도 새 순서(EYE_SCORE)가 기본으로 적용된다
--
-- ⚠ 비밀상회(private 고객) 실전 자동매매 매수 순서. 사용자(대표) 지시 2026-12-27.
--   EYE_SCORE : 기존 2파·눈 모양을 나누지 않고 눈 점수(차트 O/X 답을 배운 모델) 높은 순 (코드 기본값)
--   VOLUME    : 이전 순서(기존 2파 먼저, 거래량 배수 큰 순)
-- 사는 조건(WAVE2_BUY_RULE)은 바뀌지 않는다. 배치가 매 실행마다 읽는다(재시작 불필요).
-- 이전 순서로 되돌리려면 아래에서 'EYE_SCORE' 를 'VOLUME' 으로 바꿔 실행한다.
-- ============================================================================
INSERT INTO stock.master_codes (`system`, source, category, code, `desc`) VALUES
    ('stock', 'setting', 'batch', 'WAVE2_RANK', 'EYE_SCORE')
ON DUPLICATE KEY UPDATE `desc` = VALUES(`desc`);
