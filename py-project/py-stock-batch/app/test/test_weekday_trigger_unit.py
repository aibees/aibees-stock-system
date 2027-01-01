"""평일 전용 주기 트리거 단위 테스트.  실행: python -m app.test.test_weekday_trigger_unit"""
import sys
from datetime import datetime, timedelta

from pytz import timezone

from app.trade_worker.weekday_trigger import WeekdayIntervalTrigger

KST = timezone("Asia/Seoul")
FAIL = []


def check(name, got, want):
    ok = got == want
    print(f"  {'PASS' if ok else 'FAIL'} {name}" + ("" if ok else f" got={got} want={want}"))
    if not ok:
        FAIL.append(name)


def at(*a):
    return KST.localize(datetime(*a))


MON = at(2027, 1, 4, 0, 0, 0)
for sec in (3, 10, 60):
    t = WeekdayIntervalTrigger(seconds=sec, timezone=KST)
    d = timedelta(seconds=sec)
    fri = at(2027, 1, 1, 12, 0, 0)
    check(f"{sec}초: 금요일 낮은 주기대로", t.get_next_fire_time(fri, fri), fri + d)
    last = at(2027, 1, 1, 23, 59, 59)
    check(f"{sec}초: 금요일 자정 직전 → 월요일 00:00", t.get_next_fire_time(last, last), MON)
    sun = at(2027, 1, 3, 23, 59, 0) + timedelta(seconds=59)
    check(f"{sec}초: 일요일 → 월요일(주기 도중 월요일이면 그 시각)", t.get_next_fire_time(sun, sun).weekday(), 0)
    check(f"{sec}초: 월요일부터 다시 주기대로", t.get_next_fire_time(MON, MON), MON + d)

sat = at(2027, 1, 2, 0, 3, 7)
t = WeekdayIntervalTrigger(seconds=10, start_date=sat, timezone=KST)
check("토요일에 기동 → 월요일 00:00", t.get_next_fire_time(None, sat), MON)
check("요일은 KST 기준", t.get_next_fire_time(None, sat).utcoffset(), timedelta(hours=9))

if FAIL:
    sys.exit(1)
print("ALL PASS")
