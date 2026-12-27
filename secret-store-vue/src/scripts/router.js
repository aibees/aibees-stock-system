import { createWebHistory, createRouter } from 'vue-router'
import { loadComponent } from './utils/componentLoader.js'
import aibeesApi from './aibeesApi.js'
import { assUserSession } from "./stores/user-stores";
import { ensureAccess, onAccessRefreshed } from "./useAccess.js";
import { consumeAdPass, countGateEntry, gateInterval } from "./useAdGate.js";
import { AD_GATE_MENU_CODES, AD_ENABLED } from "./adConfig.js";
import { isAuthPath } from "./authPaths.js";
import { NOTICE_DETAIL_PATH, NOTICE_LIST_PATH } from "./notice.js";
// 첫 화면(홈)만 메인 번들에 싣고, 나머지 정적 화면은 들어갈 때 받는다(로그인 사용자는 로그인·가입 화면을 거의 안 본다).
const AdGate = () => import('@/components/AdGate.vue');
const NaverCallback = () => import('@/components/NaverCallback.vue');
const SignupConsent = () => import('@/components/SignupConsent.vue');
const Signup = () => import('@/components/Signup.vue');
const PublicDoc = () => import('@/components/PublicDoc.vue');

// ----- import components -----
import Home from '@/components/Home.vue'
const Login = () => import('@/components/Login.vue');
import App from '@/components/App.vue'
const UserOption = () => import('@/components/UserOption.vue');
const NotFound = () => import('@/components/except/NotFound.vue');
// -----------------------------

const routes = [
    {
        path: "/:catchAll(.*)",
        name: "NotFound",
        component: NotFound
    },
    {
        path: "/",
        name: "root",
        component: App,
        redirect: '/home'
    },
    {
        // 비로그인 접근 가능. dynamic menu API 실패해도 항상 존재하도록 static 등록.
        path: "/home",
        name: "home",
        component: Home
    },
    {
        path: "/login",
        name: "login",
        component: Login
    },
    {
        // 광고 게이트. 로그인 필요(PUBLIC_PATHS 아님). 가드가 AD_FREE 없는 사용자를 여기로 보낸다.
        path: "/ad-gate",
        name: "ad-gate",
        component: AdGate
    },
    {
        // 네이버 로그인 콜백(code/state 를 서버로 넘겨 로그인/연결/가입). 비로그인 공개 경로.
        path: "/oauth/naver",
        name: "naver-callback",
        component: NaverCallback
    },
    {
        // 네이버 가입 — 개인정보 처리방침 동의(동의해야 토큰 발급). 비로그인 공개 경로.
        path: "/oauth/naver/consent",
        name: "signup-consent",
        component: SignupConsent
    },
    {
        // 이메일 회원가입(인증코드 + 항목별 동의). 비로그인 공개 경로.
        path: "/signup",
        name: "signup",
        component: Signup
    },
    // 개인정보 처리방침·이용약관·고객지원. 비로그인 공개 경로(authPaths.PUBLIC_DOC_PATHS).
    { path: "/privacy", name: "privacy", component: PublicDoc, props: { doc: 'privacy' } },
    { path: "/terms", name: "terms", component: PublicDoc, props: { doc: 'terms' } },
    { path: "/support", name: "support", component: PublicDoc, props: { doc: 'support' } },
    {
        path: "/user-option",
        name: "user-option",
        component: UserOption
    },
    {
        // 공지 짧은 주소: /notice/12 → 상세(/board/notice/detail?id=12), /notice → 목록.
        //   화면은 메뉴(Board) 라우트라 리다이렉트된 경로에서 권한 가드가 그대로 적용된다.
        path: "/notice/:id(\\d+)?",
        name: "notice-short",
        redirect: (to) => (to.params.id
            ? { path: NOTICE_DETAIL_PATH, query: { id: to.params.id } }
            : { path: NOTICE_LIST_PATH })
    }
]

// 라우트로 등록된 전체 메뉴 경로(로그인 전 전체 목록 기준). 이 중 사용자 권한에 없는
// 경로는 가드가 막는다. 목록에 없는 경로(정적 라우트, 404 등)는 권한 대상이 아니다.
let restrictedPaths = new Set();
// 광고 게이트 대상 경로(AD_GATE_MENU_CODES 의 메뉴). AD_FREE 가 없으면 진입 전에 광고를 본다.
let adGatedPaths = new Set();
// 메뉴 경로 → menu_code (메뉴 접근 기록용).
let menuCodeByPath = new Map();
// 접근 기록을 남기지 않는 화면(광고 게이트는 메뉴로 가는 중간 단계).
const NO_ACCESS_LOG_ROUTES = new Set(['NotFound', 'ad-gate']);

const normPath = (p) => '/' + String(p ?? '').replace(/^\/+/, '').replace(/\/+$/, '');

// ── 전체 메뉴(라우트 등록용) 캐시 ──
//   예전에는 앱을 열 때마다 /master/menus 응답을 받은 "뒤에야" 화면을 띄웠다(그동안 빈 화면).
//   지난번 응답을 이 기기에 저장해 두고 그걸로 바로 라우트를 등록·마운트한 뒤, 새 응답은 뒤에서 받아 갱신한다.
//   메뉴 노출·이동 허용은 이 목록이 아니라 권한(/master/menus/my)으로 정하므로 캐시가 조금 낡아도 권한이 넓어지지 않는다.
const MENU_CACHE_KEY = 'sc-menus-v1';
const readMenuCache = () => {
    try { const v = JSON.parse(localStorage.getItem(MENU_CACHE_KEY)); return Array.isArray(v) ? v : null; } catch { return null; }
};
const writeMenuCache = (menus) => {
    try { localStorage.setItem(MENU_CACHE_KEY, JSON.stringify(menus)); } catch { /* 저장 못 해도 다음 실행 때 서버에서 받는다 */ }
};
const fetchMenus = async () => {
    const { data } = await aibeesApi.get('/api/v1/master/menus', { params: { enabled_flag: 'Y' } });
    return data.data ?? [];
};

const getRouteList = async (preloaded = null) => {
  try {
    const routerResult = preloaded ?? await fetchMenus();
    const userSession = assUserSession();
    // 권한 반영본(ensureAccess)이 이미 들어와 있으면 전체 목록으로 덮어쓰지 않는다(Lnb 가 이 값을 그린다).
    if (!userSession.access.loaded) userSession.setMenuList(routerResult);

    restrictedPaths = new Set();
    adGatedPaths = new Set();
    menuCodeByPath = new Map();
    routerResult.forEach(r => {
        restrictedPaths.add(normPath(r.menu_path));
        menuCodeByPath.set(normPath(r.menu_path), r.menu_code);
        (r.children ?? []).forEach(c => {
            const full = normPath(r.menu_path) + normPath(c.menu_path);
            restrictedPaths.add(full);
            menuCodeByPath.set(full, c.menu_code);
            if (AD_GATE_MENU_CODES.includes(c.menu_code)) adGatedPaths.add(full);
        });
    });

    let saRouter = [];

    // [수정] 메뉴 1건의 컴포넌트 해석 실패가 **전체 라우트**를 날려버리던 문제.
    //   loadComponent() 는 번들에 해당 .vue 가 없으면 throw 한다. 예전에는 그 예외가
    //   forEach 를 타고 아래 catch 까지 올라가 return [] 이 되어, 멀쩡한 메뉴까지
    //   전부 라우트 미등록 상태가 됐다. setMenuList() 는 그 전에 이미 끝나므로
    //   "메뉴는 보이는데 누르면 NotFound" 라는 진단하기 어려운 증상이 된다.
    //   실제로 master_menu 에 행을 넣고 프런트를 아직 재배포하지 않은 동안
    //   앱 전체 메뉴가 죽었다(2026-10-03, TradeProfit).
    //   DB 메뉴 등록과 프런트 배포는 원래 시점이 어긋날 수 있으므로, 못 찾은
    //   메뉴만 건너뛰고 나머지는 정상 등록한다.
    const safeComponent = (m) => {
        try {
            return loadComponent(m);
        } catch (e) {
            console.error(`[router] 컴포넌트 없음 → 메뉴 건너뜀: ${m.menu_code}/${m.menu_component}`, e);
            return null;
        }
    };

    routerResult.forEach(r => {
        let tmp = {}
        tmp.path = r.menu_path;
        tmp.name = r.menu_name;
        tmp.component = safeComponent(r);

        let child = []
        if ('children' in r) {
            r.children.forEach(c => {
                const childComponent = safeComponent(c);
                if (!childComponent) return;   // 이 자식만 건너뛴다
                let childTmp = {}
                let meta = {}
                childTmp.path = c.menu_path;
                childTmp.name = c.menu_name;
                childTmp.component = childComponent;
                meta.title = c.menu_title;
                // set meta
                childTmp.meta = meta;
                child.push(childTmp);
            });
        }
        tmp.children = child;
        // 부모 컴포넌트를 못 찾으면 자식까지 띄울 수 없다(router-view 가 없음) → 통째로 skip.
        if (!tmp.component) {
            console.error(`[router] 부모 컴포넌트 없음 → 하위 메뉴까지 건너뜀: ${r.menu_code}`);
            return;
        }
        saRouter.push(tmp);
    });

    return saRouter;
  } catch (e) {
    // 비로그인 등으로 메뉴 로드 실패해도 앱은 뜨도록 빈 라우트로 진행
    console.error('[router] 메뉴 목록 로드 실패, 빈 라우트로 진행', e);
    return [];
  }
}

// 로그인 없이 열 수 있는 화면은 로그인·가입 흐름과 안내 문서(/privacy 등)뿐이다(authPaths.js). 홈을 포함한 나머지는 전부 로그인 필요.

export const setRouterToApp = async () => {
    // 로그인 상태면 권한 요청을 메뉴 요청과 "동시에" 시작한다(예전엔 메뉴 → 첫 이동 가드 → 권한 순으로 직렬).
    if (assUserSession().isUserSession()) ensureAccess();

    const cachedMenus = readMenuCache();
    const freshMenus = fetchMenus().then((menus) => { writeMenuCache(menus); return menus; });
    let dynamicRoutes;
    if (cachedMenus) {
        dynamicRoutes = await getRouteList(cachedMenus);
    } else {
        dynamicRoutes = await getRouteList(await freshMenus.catch(() => null));
    }

    const router = createRouter({
      history: createWebHistory(),
      routes: [...routes],
      // 화면이 바뀌면 뒤로가기를 포함해 항상 맨 위에서 시작한다. 없으면 이전 화면의 스크롤 위치가 그대로 남는다.
      // 쿼리만 바뀌는 같은 화면 안의 이동은 읽던 위치를 유지한다.
      scrollBehavior(to, from) {
        return to.path === from.path ? false : { top: 0, left: 0 };
      },
    });

    const addDynamicRoutes = (list) => list.forEach(d => {
        // /home 은 위에서 static 으로 등록했으므로 중복 방지
        if (d.path === '/home' || d.path === 'home') return;
        if (d.name && router.hasRoute(d.name)) router.removeRoute(d.name);
        router.addRoute(d);
    });
    addDynamicRoutes(dynamicRoutes);

    // 캐시로 띄웠으면 새 메뉴를 받아 라우트를 갱신한다(새로 생긴 메뉴·바뀐 경로 반영).
    if (cachedMenus) {
        freshMenus
            .then(async (menus) => {
                if (JSON.stringify(menus) === JSON.stringify(cachedMenus)) return;
                addDynamicRoutes(await getRouteList(menus));
                // 지금 보던 주소가 캐시엔 없고 새 목록에만 있으면 NotFound 였을 것 → 다시 해석
                if (router.currentRoute.value.name === 'NotFound') router.replace(router.currentRoute.value.fullPath);
            })
            .catch(() => { /* 오프라인 등 — 캐시 라우트로 계속 동작 */ });
    }

    // ── 전역 네비게이션 가드 ──
    router.beforeEach(async (to, from) => {
        const userSession = assUserSession();
        const loggedIn = userSession.isUserSession();
        const isAuth = isAuthPath(to.path);
        const target = normPath(to.path);

        // 비로그인: 로그인·가입 화면만 연다. 나머지는 모두 로그인 화면으로.
        if (!loggedIn) {
            return isAuth ? true : { path: '/login' };
        }
        // 로그인 상태에서 로그인·가입 화면으로 오면 홈으로(네이버 콜백·동의 화면은 흐름 중이라 그대로 둔다).
        if (to.path === '/login' || to.path === '/signup') {
            return { path: '/home' };
        }

        // 권한(메뉴/기능)을 받는다. Lnb 가 sessionStorage 의 menuList 를 읽는데 그 값이 권한 반영본이어야 한다.
        // 받아 둔 권한이 로그인 상태와 어긋나면(예: 게스트 때 받은 권한이 남음) 다시 받는다.
        const stale = userSession.access.loaded && userSession.access.asGuest === loggedIn;
        const access = isAuth ? null : await ensureAccess(stale);
        const allowed = !!access && access.paths.includes(target);
        const isMenuPath = restrictedPaths.has(target);

        // 로그인했지만 권한(role_menu)에 없는 메뉴.
        if (!isAuth && isMenuPath && !allowed) {
            alert("접근 권한이 없는 메뉴입니다.");
            return { path: '/home' };
        }

        // 광고 게이트: 접근이 허용된 게이트 대상 메뉴에 들어올 때. AD_FREE 보유자는 건너뛴다.
        //   같은 메뉴 안에서 쿼리만 바뀌는 이동(종목 검색·기간 변경)은 재입장이 아니라 묻지 않는다.
        //   게이트에서 광고를 다 보면 이 경로 전용 1회용 통과권이 생기고, 여기서 소모된다.
        const entering = normPath(from.path) !== target;
        //   N번에 한 번만: 진입마다 사용자별로 세고 N 에 닿았을 때만 게이트로(광고 보고 돌아온 진입은 세지 않는다).
        if (AD_ENABLED && access?.loaded && allowed && adGatedPaths.has(target) && entering
            && !access.features.includes('AD_FREE') && !consumeAdPass(target)
            && countGateEntry(userSession.user.loginInfo.user_id, gateInterval(access.settings))) {
            return { path: '/ad-gate', query: { next: to.fullPath } };
        }
    });

    // 지난 권한(캐시)으로 들어온 화면이 새 권한에서 빠졌으면 홈으로 돌린다.
    onAccessRefreshed((access) => {
        const target = normPath(router.currentRoute.value.path);
        if (restrictedPaths.has(target) && !access.paths.includes(target)) router.replace({ path: '/home' });
    });

    // ── 메뉴(화면) 접근 기록 ──
    //   로그인 사용자가 다른 화면으로 들어왔을 때만 1건(같은 화면 안의 쿼리 변경은 세지 않는다).
    //   기록 실패는 화면 이동과 무관하므로 무시한다.
    router.afterEach((to, from, failure) => {
        if (failure || NO_ACCESS_LOG_ROUTES.has(to.name) || isAuthPath(to.path)) return;
        if (!assUserSession().isUserSession()) return;
        const target = normPath(to.path);
        if (from.matched.length && normPath(from.path) === target) return;
        aibeesApi.post('/api/v1/access-logs/menu', { path: target, menuCode: menuCodeByPath.get(target) ?? null })
            .catch(() => { /* ignore */ });
    });

    // ── 배포 후 구버전 chunk 로드 실패 대응 ──
    //   재배포로 assets 해시가 바뀌면, 이미 열려있던 탭(구 index.js)이 없는 chunk 를 요청하고
    //   서버는 SPA fallback 으로 index.html(text/html) 을 돌려줘 dynamic import 가 실패한다.
    //   이동하려던 경로로 1회 전체 새로고침해 새 index.html/asset 을 받게 한다
    //   (sessionStorage 플래그로 무한 새로고침 방지 — 새로고침 후에도 실패하면 진짜 오류).
    const CHUNK_RELOAD_KEY = 'chunk-reload-at';
    const isChunkLoadError = (err) => /Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module/i
        .test(String(err?.message || err));
    router.onError((err, to) => {
        if (!isChunkLoadError(err)) return;
        let last = 0;
        try { last = Number(sessionStorage.getItem(CHUNK_RELOAD_KEY) || 0); } catch (_) { /* ignore */ }
        if (Date.now() - last < 10_000) return;   // 직전에 이미 새로고침함 → 루프 방지
        try { sessionStorage.setItem(CHUNK_RELOAD_KEY, String(Date.now())); } catch (_) { /* ignore */ }
        window.location.assign(to?.fullPath || window.location.href);
    });

    return router;
}

// ── 화면 전환 체감 속도: 메뉴 화면 코드를 미리 받아 둔다 ──
//   메뉴 화면은 처음 누를 때 JS 조각(chunk)을 받느라 한 박자 늦다. 첫 화면이 다 뜬 뒤 브라우저가 한가할 때
//   권한 있는 메뉴 화면 코드를 하나씩 받아 둔다(이미 받은 건 브라우저가 재사용 — 중복 요청 없음).
export const prefetchRouteComponents = (router) => {
    const idle = window.requestIdleCallback ?? ((fn) => setTimeout(fn, 200));
    const allowed = new Set(assUserSession().access.paths ?? []);
    const loaders = router.getRoutes()
        .filter((r) => !allowed.size || allowed.has(normPath(r.path)))
        .map((r) => r.components?.default)
        .filter((c) => typeof c === 'function');
    const next = () => {
        const load = loaders.shift();
        if (!load) return;
        Promise.resolve().then(load).catch(() => { /* 실패해도 실제로 들어갈 때 다시 받는다 */ }).finally(() => idle(next));
    };
    idle(next);
};
