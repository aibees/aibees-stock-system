"""KIS 조회 요청 타임아웃.

pykis 는 timeout 없이 requests 를 부른다 → 응답이 안 오면 그 스레드가 영원히 멈춘다.
2026-12-28 1번·6번 worker 의 계좌 폴링이 멈춘 뒤 되살아나지 않았다(max_instances=1 이라 이후 실행은 전부 skip).
응답 대기에서 멈춘 것이 유력하지만 확정된 원인은 아니다.

적용 대상은 조회(GET)와 토큰·웹소켓 키 발급(/oauth2/)뿐이다.
**주문·취소(그 밖의 POST)에는 걸지 않는다** — 접수됐는데 응답만 늦은 주문을 실패로 보고
다시 내면 중복 주문이 된다.
"""
from urllib.parse import urlsplit

from requests.adapters import HTTPAdapter

CONNECT_TIMEOUT_SEC = 5
READ_TIMEOUT_SEC = 10


class QueryTimeoutAdapter(HTTPAdapter):
    def send(self, request, stream=False, timeout=None, verify=True, cert=None, proxies=None):
        is_query = request.method == "GET" or urlsplit(request.url).path.startswith("/oauth2/")
        if timeout is None and is_query:
            timeout = (CONNECT_TIMEOUT_SEC, READ_TIMEOUT_SEC)
        return super().send(request, stream=stream, timeout=timeout, verify=verify,
                            cert=cert, proxies=proxies)


def apply_query_timeout(kis) -> None:
    """PyKis 인스턴스의 HTTP 세션에 조회 타임아웃을 건다."""
    for session in kis._sessions.values():
        for prefix in ("https://", "http://"):
            session.mount(prefix, QueryTimeoutAdapter())
