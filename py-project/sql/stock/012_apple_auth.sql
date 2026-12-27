-- ============================================================================
-- stock/012_apple_auth.sql  (2026-12-26)
--
-- 비밀상회 iOS 앱의 Apple 로그인 설정(master_infos category = 'APPLE_AUTH').
--   APPLE_CLIENT_ID    iOS 번들 ID. 이 행이 없으면 Apple 로그인이 'Apple 로그인 설정이 없습니다' 로 실패한다.
--   APPLE_TEAM_ID / APPLE_KEY_ID / APPLE_PRIVATE_KEY   탈퇴할 때 Apple 연결을 해지하는 데 쓴다.
--     키는 Apple Developer > Keys 에서 'Sign in with Apple' 을 켜고 만든다(기본 App ID = com.chagoklabs.secret-store).
--     App Store Connect API 키(AuthKey_49JM9DT87K)와는 다른 키다.
--     APPLE_PRIVATE_KEY 는 .p8 내용 전체를 한 줄로, 줄바꿈 자리에 글자 \n 을 넣는다(SQL 에서는 \\n 으로 적는다).
--
-- 비밀값: 아래 자리표시를 실행할 때만 바꾸고, 바꾼 파일은 커밋하지 않는다.
-- 적용 순서: 이 SQL → 비밀상회 API 배포 → 앱 배포. 한 번만 실행한다.
-- 확인:     SELECT key_type, CHAR_LENGTH(key_value) FROM stock.master_infos WHERE category = 'APPLE_AUTH';
-- 되돌리기: DELETE FROM stock.master_infos WHERE category = 'APPLE_AUTH';
-- ============================================================================

INSERT INTO stock.master_infos (category, key_type, key_value, expired_date) VALUES
    ('APPLE_AUTH', 'APPLE_CLIENT_ID',   'com.chagoklabs.secret-store', '9999-12-31 00:00:00'),
    ('APPLE_AUTH', 'APPLE_TEAM_ID',     'XQ4FHT4N2Y', '9999-12-31 00:00:00'),
    ('APPLE_AUTH', 'APPLE_KEY_ID',      '<Sign in with Apple 키 ID>', '9999-12-31 00:00:00'),
    ('APPLE_AUTH', 'APPLE_PRIVATE_KEY', '<.p8 내용>', '9999-12-31 00:00:00');
