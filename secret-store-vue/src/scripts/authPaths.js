/**
 * 로그인 전에 열 수 있는 화면(= 로그인·가입 흐름) 목록. 이 외의 모든 화면은 로그인해야 열린다.
 * 라우터 가드(router.js), 하단 탭바 숨김(App.vue), 광고 숨김(useAds.js)이 같이 쓴다.
 */
export const AUTH_PATHS = ['/login', '/signup', '/oauth/naver', '/oauth/naver/consent'];

/** 로그인 없이 누구나 여는 안내 문서. App Store 심사·스토어 등록에 쓰는 주소라 경로를 바꾸지 않는다. */
export const PUBLIC_DOC_PATHS = ['/privacy', '/terms', '/support'];

export const isAuthPath = (path) => {
    const p = path.length > 1 ? path.replace(/\/+$/, '') : path;
    return AUTH_PATHS.includes(p) || PUBLIC_DOC_PATHS.includes(p);
};
