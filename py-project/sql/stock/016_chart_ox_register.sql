-- ============================================================================
-- stock/016_chart_ox_register.sql  (2026-12-27)
--
-- 차트 O/X 메뉴와 학습 배치 등록. 015 실행 + 배치·API·화면 배포가 **모두 끝난 뒤** 실행한다.
--   먼저 실행하면 메뉴는 빈 화면이 되고, 배치는 잡 파일이 없어 오류가 난다.
--   실행 뒤 배치 서버의 잡을 다시 읽어야(재시작 또는 잡 재적재) 학습이 돌기 시작한다. 다시 실행해도 된다.
-- ============================================================================

-- 30분마다 확인한다. 풀 문제가 모자라면 채우고, 새 답이 충분히 쌓였으면 다시 배운다(할 일이 없으면 배치 기록도 남기지 않는다).
INSERT INTO stock.batch_job_master
    (job_id, job_name, module_name, class_name, cron_minute, cron_hour, cron_day_of_week, enabled_flag)
VALUES ('CHART_OX_TRAIN_JOB', '차트 O/X 문제 채우기·학습', 'app.batches.jobs.ChartOxTrainJob', 'ChartOxTrainJob', '*/30', '*', '*', 'Y')
ON DUPLICATE KEY UPDATE job_name = VALUES(job_name), module_name = VALUES(module_name), class_name = VALUES(class_name),
    cron_minute = VALUES(cron_minute), cron_hour = VALUES(cron_hour), cron_day_of_week = VALUES(cron_day_of_week);

-- 답을 배울 사용자(쉼표로 구분). 여기 없는 사람도 풀 수는 있지만 학습에는 쓰지 않는다. 매 실행마다 읽는다.
INSERT INTO stock.master_codes (`system`, source, category, code, `desc`) VALUES
    ('stock', 'setting', 'batch', 'CHART_OX_TRAIN_USERS', '1,2')
ON DUPLICATE KEY UPDATE `desc` = VALUES(`desc`);

-- 메뉴: 주식정보 > 차트 O/X. 권한은 매수추천과 같은 STOCK_USER.
INSERT IGNORE INTO stock.master_menu
    (menu_code, menu_parents, menu_name, menu_path, enabled_flag, display_flag, menu_component, menu_title, sort, admin_only, common_flag, public_flag)
VALUES ('ChartOx', 'Stocks', 'CHART OX', 'chart-ox', 'Y', 'Y', 'ChartOx', '차트 O/X', 306, 'N', 'N', 'N');

INSERT IGNORE INTO stock.role_menu (auth_id, menu_code, enabled_flag, created_date, updated_date)
VALUES ('STOCK_USER', 'ChartOx', 'Y', NOW(), NOW());
