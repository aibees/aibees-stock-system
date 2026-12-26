"""
AuthService — 이메일 로그인 / 토큰 재발급 / 로그아웃 비즈니스 로직

변경 이력:
    - [수정] emailProcess : 하드코딩 토큰 → 실제 JWT + refreshToken 발급
    - [수정] emailProcess : role 필드를 문자열 리스트로 변환 (명세 포맷 준수)
    - [신규] _issue_token_pair : accessToken / refreshToken 쌍 생성 공통 메서드
    - [신규] refreshProcess    : refreshToken 검증 후 토큰 쌍 재발급 (Rotation 포함)
    - [신규] logoutProcess     : refreshToken 단건 서버 측 폐기
"""

import os
import re
import hmac
import logging
import time
import secrets
import hashlib
from datetime import datetime, timedelta, timezone

import jwt  # PyJWT 패키지 (pyproject.toml에 PyJWT = "^2.8.0" 추가됨)
from dotenv import load_dotenv

from stock_shared.dao.userMasterDao import UserMasterDao
from web_shared.dao.userRefreshTokenDao import UserRefreshTokenDao  # [신규] refreshToken DAO
from web_shared.exceptions import ResetRequiredException  # 단일 출처 임포트 — 이 파일에서 직접 정의하지 않음
from web_shared.dao.masterInfoDao import MasterInfosDao
from web_shared.dao.socialLoginDao import SocialLoginDao
from web_shared import mailer

import requests


# ── JWT 서명 시크릿 ──────────────────────────────────────────────────
# 환경변수 JWT_SECRET_KEY 에서 읽는다. 없으면 프로젝트 폴더의 .env(gitignored)에서.
#   운영: docker-compose.yml 의 env_file(.env) 로 넣는다. 만들기: python -c "import secrets; print(secrets.token_hex(32))"
#   비밀상회 API·배치 서버는 같은 값, 양봉상회 API 는 다른 값이어야 한다.
# 예전엔 값이 없으면 코드에 적힌 고정 문자열로 서명했다 → 그 문자열을 아는 사람은 누구든 관리자 토큰을 만들 수 있었다.
# 이제 값이 없거나 짧으면 로그인 발급·토큰 검증을 모두 거절한다(fail closed). MCP 서버처럼 로그인을 안 쓰는
# 프로세스도 이 모듈을 import 하므로 import 자체는 막지 않는다.
load_dotenv()
_JWT_PLACEHOLDER = 'CHANGE_THIS_TO_A_STRONG_SECRET_IN_PRODUCTION'
_JWT_MIN_LENGTH = 32
_jwt_env = (os.environ.get('JWT_SECRET_KEY') or '').strip()
JWT_SECRET_MISSING = (not _jwt_env) or _jwt_env == _JWT_PLACEHOLDER or len(_jwt_env) < _JWT_MIN_LENGTH
if JWT_SECRET_MISSING:
    logging.critical("[auth] JWT_SECRET_KEY 가 없거나 %d자 미만입니다. 로그인·인증 API 를 모두 거절합니다. "
                     ".env 또는 docker-compose env_file 에 넣고 재시작하세요.", _JWT_MIN_LENGTH)
    # 서명값이 필요한 상수(CONSENT/SIGNUP 시크릿)가 문자열이어야 해서 무작위 값을 둔다. 어차피 발급·검증 단계에서 거절된다.
    JWT_SECRET = secrets.token_hex(32)
else:
    JWT_SECRET = _jwt_env
JWT_ALGORITHM = 'HS256'  # 명세 허용 알고리즘: HS256 또는 RS256


class JwtSecretMissingError(Exception):
    """JWT_SECRET_KEY 가 설정되지 않아 토큰을 발급할 수 없다."""

# ── 만료 시간 설정 ───────────────────────────────────────────────────
# 명세: accessToken 30분 이내 / refreshToken 7~30일
ACCESS_TOKEN_EXPIRE_MINUTES = 30   # accessToken 유효기간 (분)
REFRESH_TOKEN_EXPIRE_DAYS   = 1   # refreshToken 유효기간 (일) — 7~30일 범위 내

# ── 네이버 로그인 ─────────────────────────────────────────────────────
NAVER = 'NAVER'                                   # user_login_type.login_type 값
DEFAULT_SIGNUP_ROLE = 'STOCK_USER'                # 네이버로 신규 가입한 사용자의 기본 권한
NAVER_TOKEN_URL = 'https://nid.naver.com/oauth2.0/token'
NAVER_PROFILE_URL = 'https://openapi.naver.com/v1/nid/me'

# ── 구글 로그인 (웹: Google Identity Services 가 준 ID 토큰을 서버가 직접 검증) ──────
GOOGLE = 'GOOGLE'
GOOGLE_CERTS_URL = 'https://www.googleapis.com/oauth2/v3/certs'
GOOGLE_ISSUERS = ('accounts.google.com', 'https://accounts.google.com')
_google_jwks = jwt.PyJWKClient(GOOGLE_CERTS_URL, cache_keys=True, lifespan=3600)

# ── Apple 로그인 (iOS 앱: 네이티브 Sign in with Apple 이 준 identityToken 을 서버가 직접 검증) ──────
# master_infos category='APPLE_AUTH':
#   APPLE_CLIENT_ID   토큰 aud = iOS 번들 ID(com.chagoklabs.yangbongstore). *_CLIENT_ID 가 여럿이면 모두 허용
#   APPLE_TEAM_ID / APPLE_KEY_ID / APPLE_PRIVATE_KEY(.p8 내용)  계정 삭제 때 Apple 토큰 해지용 client_secret 서명
# APPLE_AUTH 는 router_oauth.SOCIAL_PROVIDERS 에 넣지 않는다(공개 API /infos 로 키 정보가 나가지 않게).
APPLE = 'APPLE'
APPLE_ISSUER = 'https://appleid.apple.com'
APPLE_KEYS_URL = 'https://appleid.apple.com/auth/keys'
APPLE_TOKEN_URL = 'https://appleid.apple.com/auth/token'
APPLE_REVOKE_URL = 'https://appleid.apple.com/auth/revoke'
_apple_jwks = jwt.PyJWKClient(APPLE_KEYS_URL, cache_keys=True, lifespan=3600)

# 화면 문구용 이름
PROVIDER_LABELS = {NAVER: '네이버', GOOGLE: '구글', APPLE: 'Apple'}

# ── 가입 동의 (이용약관 / 개인정보 수집·이용 / 만 14세 이상) — 항목별로 따로 받아 따로 기록한다 ──
# 버전은 프런트(stock-vue src/scripts/termsOfService.js, privacyPolicy.js)와 같아야 한다.
# 문구를 고치면 양쪽 버전을 함께 올린다 → 다음 소셜(네이버·구글) 로그인 때 재동의를 받는다.
CONSENT_PRIVACY = 'PRIVACY'                        # user_consent.consent_type 값
CONSENT_TERMS = 'TERMS'
CONSENT_AGE14 = 'AGE14'
PRIVACY_POLICY_VERSION = '2026-12-26'     # Apple 로그인·앱 안 탈퇴·보호책임자 (프런트 privacyPolicy.js 와 같아야 함)
TERMS_VERSION = '2026-12-26'              # 프런트 termsOfService.js 와 같아야 함
AGE14_VERSION = '1'
# 로그인에 필요한 동의 {consent_type: 현재 버전}
REQUIRED_CONSENTS = {CONSENT_TERMS: TERMS_VERSION, CONSENT_PRIVACY: PRIVACY_POLICY_VERSION, CONSENT_AGE14: AGE14_VERSION}


def configure_consent_versions(terms_version: str = None, privacy_version: str = None) -> None:
    """서버마다 약관·개인정보 처리방침 버전을 따로 쓴다(만드는 쪽이 넣는다).

    위 기본값은 비밀상회(py-secret-api) 기준이다. 양봉상회(py-yangbong-api)는 앱을 만들 때 자기 버전을 넣는다
    (app/flask_app/runner.py). 요청을 받기 전에 한 번만 부른다. 두 서버는 프로세스가 달라 서로 영향을 주지 않는다.
    """
    global TERMS_VERSION, PRIVACY_POLICY_VERSION
    if terms_version:
        TERMS_VERSION = terms_version
    if privacy_version:
        PRIVACY_POLICY_VERSION = privacy_version
    REQUIRED_CONSENTS[CONSENT_TERMS] = TERMS_VERSION
    REQUIRED_CONSENTS[CONSENT_PRIVACY] = PRIVACY_POLICY_VERSION
# 동의 화면용 임시 토큰. accessToken 과 다른 키로 서명해 require_auth 를 통과하지 못하게 한다.
CONSENT_TOKEN_SECRET = JWT_SECRET + ':naver-consent'
CONSENT_TOKEN_EXPIRE_MINUTES = 10


# ── 이메일 회원가입 (인증코드) ─────────────────────────────────────────
EMAIL = 'EMAIL'
# 인증코드 토큰: DB 테이블 없이 서명 토큰에 "이메일 + 코드의 HMAC" 을 담아 돌려준다(코드 자체는 메일로만 간다).
SIGNUP_TOKEN_SECRET = JWT_SECRET + ':email-signup'
SIGNUP_CODE_EXPIRE_MINUTES = 10
SIGNUP_CODE_MAX_ATTEMPTS = 5        # 토큰 1개당 틀릴 수 있는 횟수
SIGNUP_CODE_RESEND_SECONDS = 60     # 같은 이메일로 다시 보내기까지 대기
SIGNUP_VERIFIED_EXPIRE_MINUTES = 30 # 인증 확인 후 가입을 마칠 때까지(verifiedToken 유효시간)
EMAIL_REGEX = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
# 비밀번호 규칙: 비밀번호 재설정 화면(Login.vue PASSWORD_REGEX)과 같다 — 8자 이상, 대/소문자·숫자·특수문자 각 1자 이상
PASSWORD_REGEX = re.compile(r'^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[^A-Za-z0-9]).{8,}$')
# 시도 횟수·재발송 시각·사용 완료 토큰은 프로세스 메모리에 둔다(워커가 여럿이면 워커별 — 코드 공간 10^6 대비 무시 가능).
_signup_attempts = {}   # {jti: (틀린 횟수, 기록 시각)}
_signup_sent_at = {}    # {email: 보낸 시각}
_signup_used = {}       # {jti: 사용 시각}


def _prune_signup_state(now: float) -> None:
    # 인증 확인 토큰(verifiedToken)이 더 오래 살므로 그 시간까지 사용 기록을 둔다
    ttl = max(SIGNUP_CODE_EXPIRE_MINUTES, SIGNUP_VERIFIED_EXPIRE_MINUTES) * 60 + 60
    for d in (_signup_sent_at, _signup_used):
        for k in [k for k, t in d.items() if now - t > ttl]:
            d.pop(k, None)
    for k in [k for k, (_, t) in _signup_attempts.items() if now - t > ttl]:
        _signup_attempts.pop(k, None)


def _code_mac(jti: str, code: str) -> str:
    return hmac.new(SIGNUP_TOKEN_SECRET.encode(), f'{jti}:{code}'.encode(), hashlib.sha256).hexdigest()


class SocialLoginError(Exception):
    """사용자에게 그대로 보여줄 수 있는 소셜(네이버·구글) 로그인 실패 사유."""


class SignupError(Exception):
    """사용자에게 그대로 보여줄 수 있는 회원가입 실패 사유."""


# ── 로그인 아이디 (2026-11-20 이메일 로그인 → 아이디 로그인) ─────────────
# 아이디는 user_master.login_id(UNIQUE)에 둔다(sql/yangbong/009, stock 스키마는 sql/stock/005 의 빈 열).
# 기존 회원은 이메일 @ 앞부분으로 전환. 이메일은 연락·인증용으로 따로 남는다.
# 아이디 로그인은 user_login_type 의 EMAIL(비밀번호) 행이 켜진 회원만 된다.
LOGIN_ID_REGEX = re.compile(r'^[a-z0-9][a-z0-9._-]{3,19}$')   # 4~20자, 영문 소문자·숫자·. _ -
LOGIN_ID_RULE = "아이디는 4~20자 영문 소문자·숫자로 쓰고, . _ - 를 섞을 수 있어요(첫 글자는 영문·숫자)."


# 메일 인증코드 용도(토큰 pur). 다른 용도의 코드로는 확인되지 않는다.
CODE_SIGNUP, CODE_FIND_ID, CODE_RESET_PW = 'signup', 'find_id', 'reset_pw'
CODE_TITLES = {CODE_SIGNUP: '회원가입', CODE_FIND_ID: '아이디 찾기', CODE_RESET_PW: '비밀번호 재설정'}


def mask_login_id(login_id: str) -> str:
    """아이디 찾기 결과: 앞뒤 2자만 보이고 가운데는 *. 4자 아이디는 앞 2자만 보인다(전부 드러나지 않게)."""
    s = str(login_id or '')
    if len(s) <= 4:
        return s[:2] + '*' * max(len(s) - 2, 2)
    return s[:2] + '*' * (len(s) - 4) + s[-2:]


def _normalize_login_id(value) -> str:
    return str(value or '').strip().lower()


def _login_lookup_param(data: dict) -> tuple:
    """로그인·재설정 요청의 계정 키 → (DAO param, 로그용 키).

    loginId 가 오면 아이디로 찾는다. 값에 '@' 가 있거나 옛 email 필드만 오면 이메일로 찾는다
    (비밀상회 화면·이미 설치된 앱 빌드는 email 을 보낸다).
    """
    raw = str((data or {}).get('loginId') or (data or {}).get('email') or '').strip()
    if not raw:
        raise Exception("아이디를 입력해 주세요.")
    if '@' in raw:
        return {'type': EMAIL, 'email': raw}, raw
    login_id = _normalize_login_id(raw)
    return {'type': EMAIL, 'login_id': login_id}, login_id


def _check_consents(data: dict, error_cls) -> None:
    """가입 동의 3항목이 모두 체크됐고, 화면이 보여준 문구가 현재 버전인지 확인."""
    if data.get('agreeAge14') is not True:
        raise error_cls("만 14세 이상만 가입할 수 있어요.")
    if data.get('agreeTerms') is not True:
        raise error_cls("이용약관에 동의해야 가입할 수 있어요.")
    if data.get('agreePrivacy') is not True:
        raise error_cls("개인정보 수집·이용에 동의해야 가입할 수 있어요.")
    if data.get('termsVersion') != TERMS_VERSION or data.get('policyVersion') != PRIVACY_POLICY_VERSION:
        # 화면이 오래된 문구를 보여준 경우 — 새로 받은 문구로 다시 동의받는다
        raise error_cls("약관 또는 개인정보 처리방침이 변경됐어요. 화면을 새로고침한 뒤 다시 시도해 주세요.")


def _apple_name(given, family):
    """Apple 이 준 이름 → 표시용 이름. 한글이면 성+이름 붙여 쓰기, 아니면 '이름 성'."""
    given, family = str(given or '').strip(), str(family or '').strip()
    if not given and not family:
        return None
    if re.search(r'[가-힣]', given + family):
        return (family + given)[:45]
    return ' '.join(p for p in (given, family) if p)[:45]


class AuthService:
    def __init__(self):
        self.name = 'AuthService'
        self.userMasterDaoImpl    = UserMasterDao()
        self.refreshTokenDaoImpl  = UserRefreshTokenDao()
        self.socialLoginDaoImpl   = SocialLoginDao()
        self.masterInfosDaoImpl   = MasterInfosDao()

    # ────────────────────────────────────────────────────────────────
    # [수정] 이메일 로그인
    # ────────────────────────────────────────────────────────────────
    def emailProcess(self, session, data):
        """
        이메일 + 비밀번호 검증 후 accessToken / refreshToken 쌍을 발급.

        변경사항:
            1. accessToken을 실제 JWT(HS256, exp 포함)로 교체
               → 기존 하드코딩 더미 문자열 제거
            2. refreshToken을 DB에 저장해 서버 측 폐기 가능하도록 변경
            3. role 필드를 ['USER', 'ADMIN'] 형태의 문자열 리스트로 변환
               → 프론트엔드 명세가 요구하는 포맷과 일치
        """
        # ── 1. 사용자 존재 여부 확인 (아이디 — '@' 가 있으면 이메일, _login_lookup_param) ──
        param, user_email = _login_lookup_param(data)
        user_data = self.userMasterDaoImpl.select_user_authinfo(session, param)

        if len(user_data) != 1:
            raise Exception("사용자를 찾을 수 없습니다.")

        user_info = user_data[0]

        # ── 1.5. 비밀번호 초기화 대상 여부 확인 ──────────────────────────
        # reset_flag == 'Y' 이면 인증 프로세스를 중단하고 전용 예외를 발생시킴.
        # 라우터가 이를 catch해 프론트엔드에 RESET_REQUIRED 응답을 반환함.
        if user_info.get('reset_flag') == 'Y':
            print(f'{user_email}은 비밀번호 초기화 대상', flush=True)

            raise ResetRequiredException()


        # ── 2. 비밀번호 일치 여부 확인 ────────────────────────────────
        # salt + pswd 를 SHA-256 해싱해 저장된 해시와 비교
        hashed = hashlib.sha256(
            bytes(user_info['salt'], 'utf-8') + str(data.get('pswd') or '').encode()
        ).hexdigest()

        if hashed != user_info['pswd']:
            raise Exception("사용자 정보가 불일치합니다.")

        # ── 3. 권한 목록 조회 ──────────────────────────────────────────
        # ── 4. 권한 + 토큰 쌍 발급 (네이버 로그인과 공통) ────────────────
        return self._login_result(session, user_info['user_id'], user_info['user_name'])

    def _login_result(self, session, user_id, user_name):
        """로그인 성공 응답: 권한 목록 + accessToken/refreshToken. 이메일·네이버 로그인 공통."""
        user_role_rows = self.userMasterDaoImpl.select_user_roleinfo(session, {'user_id': user_id})

        # role 은 문자열 리스트(명세 포맷). auth_nm 값을 쓴다.
        role_list = [row['auth_nm'] for row in user_role_rows]

        login_info = {
            'user_id': str(user_id),  # 명세가 문자열("1") 형태로 정의
            'user_name': user_name,
            'role': role_list
        }

        token_pair = self._issue_token_pair(session, user_id)

        return {
            'accessToken':  token_pair['accessToken'],
            'refreshToken': token_pair['refreshToken'],
            'loginInfo':    login_info
        }

    # ────────────────────────────────────────────────────────────────
    # 네이버 로그인 (최초 로그인 시 이메일로 기존 계정 자동 연결 / 없으면 신규 가입)
    # ────────────────────────────────────────────────────────────────
    def naverProcess(self, session, data):
        """
        프런트는 네이버 인가 후 받은 code/state 만 보낸다. 사용자 정보는 서버가 네이버에서 직접 받는다
        (클라이언트가 보낸 이메일·전화번호를 믿지 않는다). 계정 결정은 _social_login 참고.
        반환: 이메일 로그인과 같은 형식 + 'naverResult': 'login' | 'linked' | 'created'
              단, 현재 처리방침 동의가 없으면 토큰 대신 consentRequired/consentToken (→ _social_result)
        Raises: SocialLoginError(사용자에게 보여줄 메시지)
        """
        code, state = (data or {}).get('code'), (data or {}).get('state')
        if not code or not state:
            raise SocialLoginError("네이버 인증 정보가 없습니다. 다시 시도해 주세요.")

        profile = self._naver_profile(session, code, state)
        naver_id = profile.get('id')
        email = (profile.get('email') or '').strip()
        if not naver_id:
            raise SocialLoginError("네이버 사용자 정보를 받지 못했습니다.")
        name = profile.get('name') or profile.get('nickname')
        return self._social_login(session, NAVER, naver_id, email, name)

    # ────────────────────────────────────────────────────────────────
    # 구글 로그인 (네이버와 같은 계정 결정 규칙)
    # ────────────────────────────────────────────────────────────────
    def googleProcess(self, session, data):
        """
        프런트는 Google Identity Services 가 준 ID 토큰(credential)과, 그 요청에 넣은 nonce 를 보낸다.
        서버가 구글 공개키로 서명·aud(우리 클라이언트 ID)·iss·exp 를 직접 검증한 뒤 sub/email 을 쓴다.
        반환: 이메일 로그인과 같은 형식 + 'socialResult': 'login' | 'linked' | 'created'
        Raises: SocialLoginError(사용자에게 보여줄 메시지)
        """
        credential, nonce = (data or {}).get('credential'), (data or {}).get('nonce')
        if not credential or not nonce:
            raise SocialLoginError("구글 인증 정보가 없습니다. 다시 시도해 주세요.")

        claims = self._google_claims(session, credential)
        if not hmac.compare_digest(str(claims.get('nonce') or ''), str(nonce)):
            raise SocialLoginError("로그인 요청이 올바르지 않아요. 다시 시도해 주세요.")
        google_id = claims.get('sub')
        if not google_id:
            raise SocialLoginError("구글 사용자 정보를 받지 못했습니다.")
        # 구글이 확인하지 않은 이메일로는 기존 계정에 연결하거나 가입하지 않는다
        email = (claims.get('email') or '').strip() if claims.get('email_verified') is True else None
        return self._social_login(session, GOOGLE, google_id, email, claims.get('name'))

    # ────────────────────────────────────────────────────────────────
    # Apple 로그인 (iOS 앱, 네이버·구글과 같은 계정 결정 규칙)
    # ────────────────────────────────────────────────────────────────
    def appleProcess(self, session, data):
        """
        프런트(iOS 네이티브 플러그인 AppleSignIn)는 identityToken 과, 요청에 넣은 nonce 의 원문을 보낸다.
        플러그인이 sha256(원문) 을 Apple 요청에 넣으므로 토큰의 nonce 는 sha256 hex 다.
        이름은 Apple 이 첫 로그인 때만 앱에 주므로 클라이언트 값을 받는다(표시용 이름에만 쓴다).
        반환: 이메일 로그인과 같은 형식 + 'socialResult': 'login' | 'linked' | 'created'
        Raises: SocialLoginError(사용자에게 보여줄 메시지)
        """
        data = data or {}
        token, nonce = data.get('identityToken'), data.get('nonce')
        if not token or not nonce:
            raise SocialLoginError("Apple 인증 정보가 없습니다. 다시 시도해 주세요.")

        claims = self._apple_claims(session, token)
        expected = hashlib.sha256(str(nonce).encode('utf-8')).hexdigest()
        if not hmac.compare_digest(str(claims.get('nonce') or ''), expected):
            raise SocialLoginError("로그인 요청이 올바르지 않아요. 다시 시도해 주세요.")
        apple_id = claims.get('sub')
        if not apple_id:
            raise SocialLoginError("Apple 사용자 정보를 받지 못했습니다.")
        # email_verified 는 문자열 "true" 로 올 때가 있다. 가린 이메일(privaterelay)도 Apple 이 확인한 주소다.
        verified = str(claims.get('email_verified')).lower() == 'true'
        email = (claims.get('email') or '').strip() if verified else None
        return self._social_login(session, APPLE, apple_id, email,
                                  _apple_name(data.get('givenName'), data.get('familyName')))

    def _social_login(self, session, login_type, provider_uid, email, name):
        """
        소셜 로그인 공통 계정 결정 순서:
            ① 이 소셜 고유 ID 가 이미 연결된 사용자 → 그 사용자로 로그인
            ② 소셜이 준(검증된) 이메일과 user_master.email 이 정확히 1명 일치 → 그 사용자에 연결 후 로그인
            ③ 일치하는 사용자가 없음 → 신규 가입(기본 권한 STOCK_USER) 후 로그인
        """
        label = PROVIDER_LABELS[login_type]
        dao = self.socialLoginDaoImpl

        # ① 이미 연결된 소셜 계정
        row = dao.select_by_provider_uid(session, login_type, provider_uid)
        if row is not None:
            if row.enabled_flag != 'Y':
                raise SocialLoginError(f"{label} 로그인이 비활성화된 계정입니다. 관리자에게 문의해 주세요.")
            user = dao.select_user(session, row.user_id)
            return self._social_result(session, user.user_id, user.user_name, 'login', login_type)

        if not email:
            raise SocialLoginError(f"{label} 이메일 제공에 동의해야 로그인할 수 있어요.")

        # ② 이메일이 같은 기존 사용자에 자동 연결
        matches = dao.select_users_by_email(session, email)
        if len(matches) > 1:
            raise SocialLoginError("같은 이메일의 계정이 여러 개라 자동 연결할 수 없습니다. 관리자에게 문의해 주세요.")
        if len(matches) == 1:
            user = matches[0]
            existing = dao.select_login_type(session, user.user_id, login_type)
            if existing is not None and existing.enabled_flag != 'Y':
                raise SocialLoginError(f"{label} 로그인이 비활성화된 계정입니다. 관리자에게 문의해 주세요.")
            if existing is not None and existing.provider_uid and existing.provider_uid != provider_uid:
                raise SocialLoginError(f"이 계정에는 다른 {label} 계정이 이미 연결돼 있습니다.")
            dao.link(session, user.user_id, login_type, provider_uid)
            return self._social_result(session, user.user_id, user.user_name, 'linked', login_type)

        # ③ 신규 가입 — 회원정보를 저장한 뒤 개인정보 처리방침 동의 화면으로 보낸다
        name = (name or email.split('@')[0])[:45]
        # 휴대전화번호는 받지 않는다(2026-10-10 처리방침에서 수집 항목 삭제) — 소셜이 줘도 저장하지 않는다.
        new_id = dao.create_user(session, user_name=name, email=email, phone=None,
                                 login_type=login_type, provider_uid=provider_uid, auth_id=DEFAULT_SIGNUP_ROLE)
        return self._social_result(session, new_id, name, 'created', login_type)

    def _social_result(self, session, user_id, user_name, social_result, login_type):
        """
        소셜 로그인 응답. 현재 버전의 가입 동의가 있으면 바로 로그인(토큰 발급),
        없으면 토큰 대신 동의 화면용 consentToken 을 준다(→ POST /api/oauth/<naver|google>/consent).
        가입 직후뿐 아니라 동의 화면에서 이탈한 사용자·처리방침 개정 후 첫 로그인도 여기서 걸린다.
        결과 키: 'socialResult' 공통 + 네이버는 기존 앱 호환용 'naverResult' 도 같이 준다.
        """
        result_keys = {'socialResult': social_result}
        if login_type == NAVER:
            result_keys['naverResult'] = social_result

        if self._has_required_consents(session, user_id):
            return {**self._login_result(session, user_id, user_name), **result_keys}

        now = datetime.now(tz=timezone.utc)
        consent_token = jwt.encode({
            'sub': str(user_id),
            'nres': social_result,
            'lt': login_type,
            'iat': now,
            'exp': now + timedelta(minutes=CONSENT_TOKEN_EXPIRE_MINUTES),
        }, CONSENT_TOKEN_SECRET, algorithm=JWT_ALGORITHM)
        user = self.socialLoginDaoImpl.select_user(session, user_id)
        return {
            'consentRequired': True,
            'consentToken': consent_token,
            'policyVersion': PRIVACY_POLICY_VERSION,
            'termsVersion': TERMS_VERSION,
            **result_keys,
            'profile': {'user_name': user_name, 'email': user.email if user else None},
        }

    def socialConsentProcess(self, session, data, login_type):
        """
        가입 동의 → 동의 기록 저장 → 로그인(토큰 발급). login_type 은 라우트(/naver|/google/consent)가 정한다.

        Request : { "consentToken": "...", "termsVersion": "...", "policyVersion": "...",
                    "agreeAge14": true, "agreeTerms": true, "agreePrivacy": true }
        반환: 이메일 로그인과 같은 형식 + 'socialResult'(네이버는 'naverResult' 도) — 로그인 때 결정된 값
        Raises: SocialLoginError(사용자에게 보여줄 메시지)
        """
        label = PROVIDER_LABELS[login_type]
        data = data or {}
        _check_consents(data, SocialLoginError)
        try:
            payload = jwt.decode(data.get('consentToken') or '', CONSENT_TOKEN_SECRET,
                                 algorithms=[JWT_ALGORITHM])
        except jwt.ExpiredSignatureError:
            raise SocialLoginError(f"동의 시간이 지났어요. {label}로 다시 로그인해 주세요.")
        except jwt.InvalidTokenError:
            raise SocialLoginError(f"가입 정보가 올바르지 않아요. {label}로 다시 로그인해 주세요.")
        # 'lt' 가 없는 토큰은 구글 로그인 추가 전에 발급된 네이버 토큰
        if payload.get('lt', NAVER) != login_type:
            raise SocialLoginError(f"가입 정보가 올바르지 않아요. {label}로 다시 로그인해 주세요.")

        user_id = int(payload['sub'])
        dao = self.socialLoginDaoImpl
        user = dao.select_user(session, user_id)
        row = dao.select_login_type(session, user_id, login_type)
        if user is None or row is None or row.enabled_flag != 'Y':
            raise SocialLoginError(f"가입 정보를 찾을 수 없어요. {label}로 다시 로그인해 주세요.")

        self._save_required_consents(session, user_id)
        social_result = payload.get('nres', 'login')
        result_keys = {'socialResult': social_result}
        if login_type == NAVER:
            result_keys['naverResult'] = social_result
        return {**self._login_result(session, user_id, user.user_name), **result_keys}

    def _has_required_consents(self, session, user_id) -> bool:
        dao = self.socialLoginDaoImpl
        for consent_type, version in REQUIRED_CONSENTS.items():
            row = dao.select_consent(session, user_id, consent_type)
            if row is None or row.version != version:
                return False
        return True

    def _save_required_consents(self, session, user_id) -> None:
        for consent_type, version in REQUIRED_CONSENTS.items():
            self.socialLoginDaoImpl.save_consent(session, user_id, consent_type, version)

    # ────────────────────────────────────────────────────────────────
    # 이메일 회원가입: ① 인증코드 메일 발송 → ② 코드 확인 + 가입 + 동의 기록 + 로그인
    # ────────────────────────────────────────────────────────────────
    def signupSendCode(self, session, data):
        """
        Request : { "email": "..." }
        반환    : { "verifyToken": "...", "expiresIn": 600 }
        이미 어떤 방식으로든 가입된 이메일이면 거절한다(네이버 가입자도 포함 — 이메일이 같으면
        네이버 자동 연결 대상이 둘이 되기 때문). 코드는 메일로만 보내고 응답에는 넣지 않는다.
        """
        email = ((data or {}).get('email') or '').strip().lower()
        if not EMAIL_REGEX.match(email) or len(email) > 200:
            raise SignupError("이메일 주소를 확인해 주세요.")
        if self.socialLoginDaoImpl.select_users_by_email(session, email):
            raise SignupError("이미 가입된 이메일이에요. 로그인해 주세요.")

        return self._send_mail_code(session, email, CODE_SIGNUP)

    def _send_mail_code(self, session, email, purpose, send=True):
        """6자리 코드를 메일로 보내고 verifyToken(이메일·용도·코드 HMAC 서명)을 돌려준다.

        purpose 가 토큰에 들어가므로 회원가입·아이디 찾기·비밀번호 재설정 코드는 서로 바꿔 쓸 수 없다.
        send=False 면 메일을 보내지 않고 같은 모양의 토큰만 준다 — 가입되지 않은 이메일로 찾기를 요청했을 때
        응답만 보고 가입 여부를 알 수 없게 한다(아무도 코드를 모르니 확인 단계에서 항상 틀린다).
        """
        now = time.time()
        _prune_signup_state(now)
        sent_key = f'{purpose}:{email}'
        last = _signup_sent_at.get(sent_key)
        if last and now - last < SIGNUP_CODE_RESEND_SECONDS:
            raise SignupError(f"인증코드는 {SIGNUP_CODE_RESEND_SECONDS}초 뒤에 다시 받을 수 있어요.")

        code = f'{secrets.randbelow(10 ** 6):06d}'
        jti = secrets.token_hex(8)
        exp = datetime.now(tz=timezone.utc) + timedelta(minutes=SIGNUP_CODE_EXPIRE_MINUTES)
        token = jwt.encode({'email': email, 'jti': jti, 'pur': purpose, 'mac': _code_mac(jti, code), 'exp': exp},
                           SIGNUP_TOKEN_SECRET, algorithm=JWT_ALGORITHM)
        if send:
            title = CODE_TITLES[purpose]
            try:
                mailer.send(session, email, f'[양봉상회] {title} 인증코드',
                            f'<p>양봉상회 {title} 인증코드입니다.</p>'
                            f'<p style="font-size:24px;font-weight:700;letter-spacing:4px">{code}</p>'
                            f'<p>{SIGNUP_CODE_EXPIRE_MINUTES}분 안에 입력해 주세요. 본인이 요청하지 않았다면 이 메일을 무시하세요.</p>')
            except mailer.MailerError as e:
                print(f"[_send_mail_code:{purpose}] 메일 발송 실패: {e}", flush=True)
                raise SignupError("인증 메일을 보내지 못했어요. 잠시 후 다시 시도해 주세요.")
        _signup_sent_at[sent_key] = now
        return {'verifyToken': token, 'expiresIn': SIGNUP_CODE_EXPIRE_MINUTES * 60}

    # ────────────────────────────────────────────────────────────────
    # 아이디 찾기 / 비밀번호 재설정 (이메일 인증코드, 2026-11-21)
    #   코드는 비밀번호 로그인(EMAIL)이 켜진 회원의 이메일로만 보낸다. 가입되지 않은 이메일이어도 응답은 같다.
    # ────────────────────────────────────────────────────────────────
    def _email_login_users(self, session, email):
        """이 이메일의, 아이디·비밀번호 로그인이 켜진 회원 목록."""
        out = []
        for user in self.socialLoginDaoImpl.select_users_by_email(session, email):
            row = self.socialLoginDaoImpl.select_login_type(session, user.user_id, EMAIL)
            if row is not None and row.enabled_flag == 'Y' and user.login_id:
                out.append(user)
        return out

    def _find_email(self, data):
        email = ((data or {}).get('email') or '').strip().lower()
        if not EMAIL_REGEX.match(email) or len(email) > 200:
            raise SignupError("이메일 주소를 확인해 주세요.")
        return email

    def findIdSendCode(self, session, data):
        """Request { "email" } → { "verifyToken", "expiresIn" }"""
        email = self._find_email(data)
        return self._send_mail_code(session, email, CODE_FIND_ID,
                                    send=bool(self._email_login_users(session, email)))

    def findIdVerify(self, session, data):
        """Request { "verifyToken", "code" } → { "maskedLoginIds": ["ai******29"] } (앞뒤 2자만 보인다)"""
        jti, email = self._verify_signup_code(data or {}, CODE_FIND_ID)
        users = self._email_login_users(session, email)
        if not users:
            raise SignupError("이 이메일로 가입된 아이디가 없어요.")
        _signup_used[jti] = time.time()
        return {'maskedLoginIds': [mask_login_id(u.login_id) for u in users]}

    def passwordSendCode(self, session, data):
        """Request { "email" } → { "verifyToken", "expiresIn" } (아이디 찾기와 별개의 새 코드)"""
        email = self._find_email(data)
        return self._send_mail_code(session, email, CODE_RESET_PW,
                                    send=bool(self._email_login_users(session, email)))

    def passwordResetByCode(self, session, data):
        """
        Request { "verifyToken", "code", "loginId", "newPassword" } → None
        코드가 맞고, 아이디가 그 이메일의 아이디·비밀번호 로그인 회원이면 비밀번호를 바꾸고 모든 기기에서 로그아웃시킨다.
        """
        data = data or {}
        password = data.get('newPassword') or ''
        if not PASSWORD_REGEX.match(password):
            raise SignupError("비밀번호는 8자 이상, 대문자·소문자·숫자·특수문자를 각 1자 이상 포함해야 해요.")
        login_id = _normalize_login_id(data.get('loginId'))
        if not login_id:
            raise SignupError("아이디를 입력해 주세요.")

        jti, email = self._verify_signup_code(data, CODE_RESET_PW)
        user = next((u for u in self._email_login_users(session, email) if u.login_id == login_id), None)
        if user is None:
            raise SignupError("아이디와 이메일이 일치하지 않아요.")

        salt = secrets.token_hex(8)
        self.userMasterDaoImpl.update_user_password(
            session, user_id=user.user_id, new_salt=salt,
            new_pswd=hashlib.sha256(salt.encode() + password.encode()).hexdigest())
        self.refreshTokenDaoImpl.revoke_all_by_user(session, user.user_id)
        _signup_used[jti] = time.time()
        return None

    def checkLoginId(self, session, data):
        """
        Request : { "loginId": "..." }
        반환    : { "loginId": 정규화한 값, "available": bool, "message": 화면에 보일 문구 }
        """
        login_id = _normalize_login_id((data or {}).get('loginId'))
        if not LOGIN_ID_REGEX.match(login_id):
            return {'loginId': login_id, 'available': False, 'message': LOGIN_ID_RULE}
        if self.socialLoginDaoImpl.select_user_by_login_id(session, login_id) is not None:
            return {'loginId': login_id, 'available': False, 'message': "이미 사용 중인 아이디예요."}
        return {'loginId': login_id, 'available': True, 'message': "사용할 수 있는 아이디예요."}

    def _verify_signup_code(self, data, purpose=None):
        """verifyToken + code 확인 → (jti, email). 틀리면 횟수를 센다(토큰당 5번).
        purpose 가 토큰의 용도(pur, 없으면 회원가입)와 다르면 거절한다."""
        purpose = purpose or CODE_SIGNUP
        try:
            payload = jwt.decode(data.get('verifyToken') or '', SIGNUP_TOKEN_SECRET, algorithms=[JWT_ALGORITHM])
        except jwt.ExpiredSignatureError:
            raise SignupError("인증코드 유효시간이 지났어요. 코드를 다시 받아 주세요.")
        except jwt.InvalidTokenError:
            raise SignupError("이메일 인증을 먼저 해 주세요.")
        if payload.get('verified') or payload.get('pur', CODE_SIGNUP) != purpose:
            raise SignupError("인증코드를 다시 받아 주세요.")

        jti, email = payload['jti'], payload['email']
        now = time.time()
        _prune_signup_state(now)
        if jti in _signup_used:
            raise SignupError("이미 사용한 인증코드예요. 코드를 다시 받아 주세요.")
        fails = _signup_attempts.get(jti, (0, now))[0]
        if fails >= SIGNUP_CODE_MAX_ATTEMPTS:
            raise SignupError("인증코드를 여러 번 틀렸어요. 코드를 다시 받아 주세요.")
        code = str(data.get('code') or '').strip()
        if not hmac.compare_digest(_code_mac(jti, code), payload['mac']):
            _signup_attempts[jti] = (fails + 1, now)
            left = SIGNUP_CODE_MAX_ATTEMPTS - fails - 1
            raise SignupError(f"인증코드가 맞지 않아요. ({left}번 남음)" if left else "인증코드를 여러 번 틀렸어요. 코드를 다시 받아 주세요.")
        return jti, email

    def signupVerifyCode(self, session, data):
        """
        인증코드 확인 단계(가입 전에 바로 맞는지 알려 준다).
        Request : { "verifyToken", "code" }
        반환    : { "verifiedToken": "...", "email": "...", "expiresIn": 1800 }
                  → 가입 요청에 code 대신 verifiedToken 을 보낸다(30분 안에 가입을 마쳐야 한다).
        """
        jti, email = self._verify_signup_code(data or {})
        exp = datetime.now(tz=timezone.utc) + timedelta(minutes=SIGNUP_VERIFIED_EXPIRE_MINUTES)
        token = jwt.encode({'email': email, 'jti': jti, 'verified': True, 'exp': exp},
                           SIGNUP_TOKEN_SECRET, algorithm=JWT_ALGORITHM)
        return {'verifiedToken': token, 'email': email, 'expiresIn': SIGNUP_VERIFIED_EXPIRE_MINUTES * 60}

    def signupProcess(self, session, data):
        """
        Request : { "verifiedToken"(인증 확인 단계 결과) 또는 "verifyToken"+"code"(옛 화면),
                    "loginId", "userName", "password",
                    "agreeAge14", "agreeTerms", "agreePrivacy", "termsVersion", "policyVersion" }
        반환    : 아이디 로그인과 같은 형식(가입 즉시 로그인)
        loginId 가 없으면(옛 화면·비밀상회) 이메일 @ 앞부분을 아이디로 쓴다 — 규칙에 안 맞거나 이미 있으면 거절.
        """
        data = data or {}
        _check_consents(data, SignupError)

        if data.get('verifiedToken'):
            try:
                payload = jwt.decode(data['verifiedToken'], SIGNUP_TOKEN_SECRET, algorithms=[JWT_ALGORITHM])
            except jwt.ExpiredSignatureError:
                raise SignupError("이메일 인증 후 시간이 오래 지났어요. 인증코드를 다시 받아 주세요.")
            except jwt.InvalidTokenError:
                raise SignupError("이메일 인증을 먼저 해 주세요.")
            if not payload.get('verified'):
                raise SignupError("이메일 인증을 먼저 해 주세요.")
            jti, email = payload['jti'], payload['email']
            if jti in _signup_used:
                raise SignupError("이미 가입에 사용한 인증이에요. 인증코드를 다시 받아 주세요.")
        else:
            jti, email = self._verify_signup_code(data)
        now = time.time()

        login_id = _normalize_login_id(data.get('loginId') or email.split('@')[0])
        if not LOGIN_ID_REGEX.match(login_id):
            raise SignupError(LOGIN_ID_RULE)
        if self.socialLoginDaoImpl.select_user_by_login_id(session, login_id) is not None:
            raise SignupError("이미 사용 중인 아이디예요. 다른 아이디를 입력해 주세요.")

        user_name = (data.get('userName') or '').strip()
        if not 1 <= len(user_name) <= 45:
            raise SignupError("이름(닉네임)을 1~45자로 입력해 주세요.")
        password = data.get('password') or ''
        if not PASSWORD_REGEX.match(password):
            raise SignupError("비밀번호는 8자 이상, 대문자·소문자·숫자·특수문자를 각 1자 이상 포함해야 해요.")
        if self.socialLoginDaoImpl.select_users_by_email(session, email):
            raise SignupError("이미 가입된 이메일이에요. 로그인해 주세요.")

        new_id = self.socialLoginDaoImpl.create_user(
            session, user_name=user_name, email=email, phone=None,
            login_type=EMAIL, provider_uid=None, auth_id=DEFAULT_SIGNUP_ROLE, password=password,
            login_id=login_id)
        self._save_required_consents(session, new_id)
        _signup_used[jti] = now
        return self._login_result(session, new_id, user_name)

    def _naver_profile(self, session, code, state):
        """code → 네이버 access token → 회원 프로필(/v1/nid/me). client secret 은 서버에만 있다."""
        keys = {r['key_type']: r['key_value']
                for r in self.masterInfosDaoImpl.select_master_key_by_category(session, 'NAVER_AUTH')}
        client_id, client_secret = keys.get('NAVER_AUTH_ID'), keys.get('NAVER_AUTH_SECRET')
        if not client_id or not client_secret:
            raise SocialLoginError("네이버 로그인 설정이 없습니다. 관리자에게 문의해 주세요.")

        # 네이버 가이드(접근 토큰 발급 요청) 예시와 같이 쿼리 파라미터로 보낸다.
        token = requests.post(NAVER_TOKEN_URL, params={
            'grant_type': 'authorization_code', 'client_id': client_id, 'client_secret': client_secret,
            'code': code, 'state': state,
        }, timeout=10).json()
        access_token = token.get('access_token')
        if not access_token:
            # 코드 만료·재사용 등. 네이버 오류 내용은 로그로만 남기고 사용자에게는 일반 문구.
            print(f"[naverProcess] token 실패: {token.get('error')} {token.get('error_description')}", flush=True)
            raise SocialLoginError("네이버 인증이 만료됐어요. 다시 로그인해 주세요.")

        me = requests.get(NAVER_PROFILE_URL, headers={'Authorization': f'Bearer {access_token}'},
                          timeout=10).json()
        if me.get('resultcode') != '00':
            print(f"[naverProcess] profile 실패: {me.get('resultcode')} {me.get('message')}", flush=True)
            raise SocialLoginError("네이버 사용자 정보를 받지 못했습니다.")
        return me.get('response') or {}

    def _google_claims(self, session, credential):
        """
        구글 ID 토큰 검증 → claims. aud 는 master_infos GOOGLE_AUTH 의 *_ID(웹·iOS 클라이언트 ID) 중 하나여야 한다.
        공개키는 GOOGLE_CERTS_URL 에서 받아 캐시한다(키 교체 시 kid 로 다시 받음).
        """
        audiences = [r['key_value'] for r in self.masterInfosDaoImpl.select_master_key_by_category(session, 'GOOGLE_AUTH')
                     if str(r.get('key_type', '')).upper().endswith('_ID') and r.get('key_value')]
        if not audiences:
            raise SocialLoginError("구글 로그인 설정이 없습니다. 관리자에게 문의해 주세요.")
        try:
            signing_key = _google_jwks.get_signing_key_from_jwt(credential)
            # leeway: 서버 시계가 구글보다 몇 초만 늦어도 갓 발급된 토큰이 iat 미래로 거절된다
            # (2026-10-23 로컬 맥 시계 -2초로 "not yet valid (iat)" 재현). 구글 공식 라이브러리도 오차를 허용한다.
            claims = jwt.decode(credential, signing_key.key, algorithms=['RS256'], audience=audiences,
                                leeway=60,
                                options={'require': ['exp', 'iat', 'iss', 'aud', 'sub']})
        except jwt.ExpiredSignatureError:
            raise SocialLoginError("구글 인증이 만료됐어요. 다시 로그인해 주세요.")
        except (jwt.InvalidTokenError, jwt.PyJWKClientError) as e:
            # 구글 오류 내용은 로그로만 남기고 사용자에게는 일반 문구
            print(f"[googleProcess] ID 토큰 검증 실패: {e}", flush=True)
            raise SocialLoginError("구글 인증 정보가 올바르지 않아요. 다시 로그인해 주세요.")
        if claims.get('iss') not in GOOGLE_ISSUERS:
            print(f"[googleProcess] iss 불일치: {claims.get('iss')}", flush=True)
            raise SocialLoginError("구글 인증 정보가 올바르지 않아요. 다시 로그인해 주세요.")
        return claims

    def _apple_config(self, session) -> dict:
        return {r['key_type']: r['key_value'] for r in
                self.masterInfosDaoImpl.select_master_key_by_category(session, 'APPLE_AUTH') if r.get('key_value')}

    def _apple_claims(self, session, token):
        """Apple identityToken 검증 → claims. aud 는 APPLE_AUTH 의 *_CLIENT_ID(번들 ID) 중 하나."""
        audiences = [v for k, v in self._apple_config(session).items() if str(k).upper().endswith('_CLIENT_ID')]
        if not audiences:
            raise SocialLoginError("Apple 로그인 설정이 없습니다. 관리자에게 문의해 주세요.")
        try:
            signing_key = _apple_jwks.get_signing_key_from_jwt(token)
            claims = jwt.decode(token, signing_key.key, algorithms=['RS256'], audience=audiences,
                                issuer=APPLE_ISSUER, leeway=60,
                                options={'require': ['exp', 'iat', 'iss', 'aud', 'sub']})
        except jwt.ExpiredSignatureError:
            raise SocialLoginError("Apple 인증이 만료됐어요. 다시 로그인해 주세요.")
        except (jwt.InvalidTokenError, jwt.PyJWKClientError) as e:
            print(f"[appleProcess] identityToken 검증 실패: {e}", flush=True)
            raise SocialLoginError("Apple 인증 정보가 올바르지 않아요. 다시 로그인해 주세요.")
        return claims

    def revokeAppleToken(self, session, authorization_code) -> bool:
        """
        계정 삭제 때 Apple 연결 해지(App Store 심사 가이드라인 5.1.1(v)).
        앱이 방금 다시 받은 authorizationCode 를 토큰으로 바꾼 뒤 그 토큰을 해지한다
        (Apple 토큰을 DB 에 보관하지 않으려고 삭제 시점에 재인증한다). 실패해도 계정 삭제는 계속한다 → False.
        """
        cfg = self._apple_config(session)
        client_id = next((v for k, v in cfg.items() if str(k).upper() == 'APPLE_CLIENT_ID'), None)
        team_id, key_id, private_key = cfg.get('APPLE_TEAM_ID'), cfg.get('APPLE_KEY_ID'), cfg.get('APPLE_PRIVATE_KEY')
        if not (authorization_code and client_id and team_id and key_id and private_key):
            print("[apple revoke] 설정 또는 authorizationCode 없음 — 해지 생략", flush=True)
            return False
        now = datetime.now(tz=timezone.utc)
        client_secret = jwt.encode(
            {'iss': team_id, 'iat': now, 'exp': now + timedelta(minutes=5), 'aud': APPLE_ISSUER, 'sub': client_id},
            private_key.replace('\\n', '\n'), algorithm='ES256', headers={'kid': key_id})
        try:
            res = requests.post(APPLE_TOKEN_URL, timeout=10, data={
                'client_id': client_id, 'client_secret': client_secret,
                'code': authorization_code, 'grant_type': 'authorization_code'})
            body = res.json() if res.content else {}
            token = body.get('refresh_token') or body.get('access_token')
            if not token:
                print(f"[apple revoke] 토큰 교환 실패: {res.status_code} {body.get('error')}", flush=True)
                return False
            hint = 'refresh_token' if body.get('refresh_token') else 'access_token'
            res = requests.post(APPLE_REVOKE_URL, timeout=10, data={
                'client_id': client_id, 'client_secret': client_secret, 'token': token, 'token_type_hint': hint})
            if res.status_code != 200:
                print(f"[apple revoke] 해지 실패: {res.status_code} {res.text[:200]}", flush=True)
                return False
            return True
        except requests.RequestException as e:
            print(f"[apple revoke] 요청 실패: {e}", flush=True)
            return False

    # ────────────────────────────────────────────────────────────────
    # [신규] 토큰 재발급 (Silent Refresh)
    # ────────────────────────────────────────────────────────────────
    def refreshProcess(self, session, data):
        """
        기존 refreshToken을 검증하고 새 accessToken + refreshToken 쌍을 반환.

        Rotation 전략:
            ① 기존 토큰 조회 → 없으면 401
            ② is_revoked == True (이미 폐기됨) → 재사용 감지!
               → 해당 user_id 의 모든 세션 강제 폐기 후 401
            ③ 만료(expires_at < now) → 401
            ④ 검증 통과 → 기존 토큰 폐기 + 새 토큰 쌍 발급

        Raises:
            Exception: 검증 실패 시 (호출자가 401 응답으로 변환)
        """
        incoming_token = data.get('refreshToken')
        if not incoming_token:
            raise Exception("refreshToken이 없습니다.")

        # ── ① DB에서 토큰 조회 ────────────────────────────────────────
        token_row = self.refreshTokenDaoImpl.find_by_token(session, incoming_token)
        if token_row is None:
            # DB에 존재하지 않는 토큰 → 위조 또는 이미 삭제된 토큰
            raise Exception("유효하지 않은 refreshToken입니다.")

        # ── ② 재사용 감지 (Rotation Detection) ───────────────────────
        # 이미 폐기된 토큰으로 /refresh 를 시도하는 경우:
        # 정상적인 클라이언트라면 폐기된 토큰을 보내지 않으므로
        # 토큰 탈취 후 재사용 시도로 간주, 해당 사용자 전체 세션 강제 만료
        if token_row.is_revoked:
            self.refreshTokenDaoImpl.revoke_all_by_user(session, token_row.user_id)
            raise Exception("이미 사용된 refreshToken입니다. 보안을 위해 모든 세션이 종료되었습니다.")

        # ── ③ 만료 확인 ───────────────────────────────────────────────
        # DB 저장 시각은 UTC datetime이므로 UTC 기준으로 비교
        if token_row.expires_at < datetime.utcnow():
            raise Exception("refreshToken이 만료되었습니다.")

        # ── ④ 기존 토큰 폐기 + 새 토큰 쌍 발급 ─────────────────────────
        # Rotation: 사용된 토큰을 즉시 무효화해 재사용을 원천 차단
        self.refreshTokenDaoImpl.revoke_token(session, incoming_token)
        new_token_pair = self._issue_token_pair(session, token_row.user_id)

        return {
            'accessToken':  new_token_pair['accessToken'],
            'refreshToken': new_token_pair['refreshToken']
        }

    # ────────────────────────────────────────────────────────────────
    # [신규] 로그아웃 — 서버 측 refreshToken 폐기
    # ────────────────────────────────────────────────────────────────
    def logoutProcess(self, session, data):
        """
        클라이언트가 보낸 refreshToken을 DB에서 폐기(is_revoked = True)해
        서버 측에서도 세션을 종료함.

        클라이언트가 이후 동일 refreshToken으로 /refresh 를 시도하면
        재사용 감지 로직이 작동해 모든 세션이 강제 만료됨.
        → 토큰 탈취 후 로그아웃을 우회하려는 시도를 차단
        """
        refresh_token = data.get('refreshToken')
        if not refresh_token:
            return None
        # 토큰이 DB에 없어도 에러를 반환하지 않음
        # (이미 만료·폐기된 토큰으로 로그아웃 요청해도 정상 처리)
        token_row = self.refreshTokenDaoImpl.find_by_token(session, refresh_token)
        self.refreshTokenDaoImpl.revoke_token(session, refresh_token)
        # 로그아웃 기록용 user_id (라우터는 응답 data 로 null 을 보낸다)
        return token_row.user_id if token_row is not None else None

    # ────────────────────────────────────────────────────────────────
    # [신규] 비밀번호 재설정
    # ────────────────────────────────────────────────────────────────
    def resetPasswordProcess(self, session, data):
        """
        reset_flag == 'Y' 인 계정의 비밀번호를 새 값으로 교체.

        처리 순서:
            1. 이메일로 user_id 조회 → 없으면 예외
            2. user_detail 조회 → reset_flag != 'Y' 이면 재설정 대상이 아님으로 예외
            3. 새 salt(16자) 생성 + 새 비밀번호 SHA-256 해싱
            4. user_detail 업데이트 (salt, pswd, reset_flag='N', err_cnt=0, updated_date)
            5. 해당 사용자의 모든 refreshToken 폐기 (기존 세션 무효화)

        Args:
            session: SQLAlchemy 세션
            data   : { "email": str, "new_password": str }

        Returns:
            None  →  라우터에서 { "success": true, "data": null } 로 응답
        """
        new_password = data.get('new_password', '')
        if not new_password:
            raise Exception("new_password 는 필수 항목입니다.")

        # ── 1·2. 아이디(loginId, '@' 가 있으면 이메일)로 계정 조회 + reset_flag 확인 ──
        param, _ = _login_lookup_param(data)
        user_data = self.userMasterDaoImpl.select_user_authinfo(session, param)
        if not user_data:
            raise Exception("존재하지 않는 사용자입니다.")

        userInfo = user_data[0]
        user_id = userInfo['user_id']
        if userInfo.get('reset_flag') != 'Y':
            raise Exception("비밀번호 재설정 대상 계정이 아닙니다.")

        # ── 3. 새 salt + 해시 생성 ────────────────────────────────────
        # salt: 16자 hex 문자열 (user_detail.salt VARCHAR(16) 에 맞춤)
        new_salt = secrets.token_hex(8)          # 8 bytes → 16 hex chars
        new_pswd_hash = hashlib.sha256(
            new_salt.encode() + new_password.encode()
        ).hexdigest()

        # ── 4. DB 업데이트 ────────────────────────────────────────────
        self.userMasterDaoImpl.update_user_password(
            session,
            user_id=user_id,
            new_salt=new_salt,
            new_pswd=new_pswd_hash
        )

        # ── 5. 기존 refreshToken 전체 폐기 ───────────────────────────
        # 비밀번호 변경 후에도 이전 토큰으로 세션이 유지되지 않도록 강제 만료
        self.refreshTokenDaoImpl.revoke_all_by_user(session, user_id)

        return None  # 명세: Response { "success": true, "data": null }

    # ────────────────────────────────────────────────────────────────
    # [신규] 공통 토큰 쌍 발급 내부 메서드
    # ────────────────────────────────────────────────────────────────
    def _issue_token_pair(self, session, user_id: int) -> dict:
        """
        accessToken(JWT) + refreshToken(불투명 토큰) 쌍을 생성하고
        refreshToken을 DB에 저장한 후 두 값을 딕셔너리로 반환.

        accessToken 설계:
            - 표준 JWT 형식 (header.payload.signature)
            - payload에 sub(사용자 ID), exp(만료 Unix 타임스탬프) 포함
            - HS256 서명 / 환경변수 JWT_SECRET_KEY 사용
            - 프론트엔드가 exp를 base64 디코딩해 만료 시각 계산

        refreshToken 설계:
            - secrets.token_urlsafe(64) 로 생성한 불투명 문자열
            - DB에 저장해 서버 측 폐기(revoke) 가능
            - REFRESH_TOKEN_EXPIRE_DAYS(14일) 후 만료
        """
        if JWT_SECRET_MISSING:
            raise JwtSecretMissingError("서버 인증 설정이 없어 로그인할 수 없습니다. 관리자에게 알려 주세요.")
        now = datetime.now(tz=timezone.utc)

        # ── accessToken 생성 ─────────────────────────────────────────
        access_exp = now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
        access_payload = {
            'sub': str(user_id),   # 토큰 주체 (Subject) — 사용자 식별자
            'exp': access_exp,     # 만료 시각 (PyJWT가 Unix 타임스탬프로 자동 변환)
            'iat': now,            # 발급 시각 (Issued At)
        }
        access_token = jwt.encode(
            access_payload,
            JWT_SECRET,
            algorithm=JWT_ALGORITHM
        )
        # PyJWT >= 2.x 는 encode() 가 str 을 반환하므로 별도 decode 불필요

        # ── refreshToken 생성 ────────────────────────────────────────
        # token_urlsafe(64) → 512 비트 엔트로피의 URL-safe Base64 문자열
        # 불투명 토큰이므로 JWT가 아닌 순수 랜덤값 사용
        refresh_token_str  = secrets.token_urlsafe(64)
        refresh_expires_at = datetime.utcnow() + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)

        # DB에 저장 — 이후 /refresh 에서 조회·검증·폐기에 활용됨
        self.refreshTokenDaoImpl.insert_token(
            session,
            user_id=user_id,
            token=refresh_token_str,
            expires_at=refresh_expires_at
        )

        return {
            'accessToken':  access_token,
            'refreshToken': refresh_token_str
        }
