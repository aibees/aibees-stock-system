"""평일에만 도는 주기 트리거 — 토·일(KST)에는 job 을 아예 깨우지 않는다."""
from datetime import timedelta

from apscheduler.triggers.interval import IntervalTrigger


class WeekdayIntervalTrigger(IntervalTrigger):
    """IntervalTrigger 와 같되, 다음 실행이 토·일이면 월요일 00:00 으로 미룬다.

    요일은 trigger 의 timezone 기준이므로 timezone 을 반드시 명시할 것(생략하면 컨테이너 TZ).
    """

    __slots__ = ()

    def get_next_fire_time(self, previous_fire_time, now):
        nxt = super().get_next_fire_time(previous_fire_time, now)
        if nxt is None or nxt.weekday() < 5:
            return nxt
        monday = nxt + timedelta(days=7 - nxt.weekday())
        return monday.replace(hour=0, minute=0, second=0, microsecond=0)

    def __str__(self):
        return f"weekday-interval[{self.interval!s}]"
