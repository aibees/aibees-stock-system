<template>
    <div id="user-option">
        <BrandHeader :title="title" back="/menu" />

        <div class="contents">

            <!-- ════════════ 화면 테마 ════════════
                 이 기기에만 저장된다(Capacitor Preferences). 누르는 즉시 바뀌고 아래 저장 버튼과 무관하다.
                 계정 정보를 못 불러와도 바꿀 수 있게 폼 바깥에 둔다. -->
            <section class="setting-card theme-card" aria-labelledby="theme-head">
                <header class="card-head">
                    <h3 id="theme-head">화면 테마</h3>
                </header>
                <ul class="theme-list" role="radiogroup" aria-labelledby="theme-head">
                    <li v-for="t in THEMES" :key="t.id">
                        <button type="button" class="theme-row" role="radio"
                            :aria-checked="theme === t.id ? 'true' : 'false'"
                            :class="{ on: theme === t.id }" @click="pickTheme(t.id)">
                            <span class="theme-swatch" aria-hidden="true">
                                <i :style="{ background: t.swatch[0] }"></i>
                                <i :style="{ background: t.swatch[1] }"></i>
                                <i :style="{ background: t.swatch[2] }"></i>
                            </span>
                            <span class="theme-text">
                                <span class="theme-name">{{ t.label }}<template v-if="t.id === DEFAULT_THEME"> (기본)</template></span>
                                <span class="theme-desc">{{ t.desc }}</span>
                            </span>
                            <span class="theme-check" aria-hidden="true">{{ theme === t.id ? '✓' : '' }}</span>
                        </button>
                    </li>
                </ul>
            </section>

            <div v-if="isLoading" class="loader-rows">
                <div v-for="n in 4" :key="n" class="skeleton-row"></div>
            </div>

            <form v-else class="setting-form" @submit.prevent="save">

                <!-- ════════════ 기본 정보 (user_master) ════════════ -->
                <section class="setting-card">
                    <header class="card-head">
                        <h3>기본 정보</h3>
                    </header>

                    <div class="field-grid">
                        <div class="form-field">
                            <label>이메일</label>
                            <input v-model.trim="form.user_master.email" type="email"
                                placeholder="예) example@gmail.com" maxlength="100" autocomplete="off" />
                        </div>
                    </div>
                </section>

                <!-- ════════════ 연동 키 (user_detail) — 매매 사용자(WORKER_USER)만 ════════════
                     숨겨도 저장은 바뀐 항목만 보내므로 기존 키 값이 비워지지 않는다. -->
                <section v-if="isWorker" class="setting-card">
                    <header class="card-head">
                        <h3>API / 알림 연동 키</h3>
                    </header>

                    <div class="field-grid">
                        <div class="form-field">
                            <label>KIS ID</label>
                            <input v-model.trim="form.user_detail.kis_id" type="text"
                                placeholder="한국투자증권 HTS ID" autocomplete="off" spellcheck="false" />
                        </div>

                        <div class="form-field">
                            <label>KIS 계좌번호</label>
                            <input v-model.trim="form.user_detail.kis_account" type="text"
                                placeholder="예) 12345678-01" autocomplete="off" spellcheck="false" />
                        </div>

                        <div class="form-field" v-for="f in detailFields" :key="f.key">
                            <label>{{ f.label }}</label>
                            <div class="secret-input">
                                <input
                                    v-model.trim="form.user_detail[f.key]"
                                    :type="reveal[f.key] ? 'text' : 'password'"
                                    :placeholder="f.placeholder"
                                    autocomplete="new-password"
                                    spellcheck="false" />
                                <button type="button" class="btn-reveal"
                                    @click="reveal[f.key] = !reveal[f.key]"
                                    :aria-label="reveal[f.key] ? '숨기기' : '표시하기'"
                                    :title="reveal[f.key] ? '숨기기' : '표시하기'">
                                    <!-- eye -->
                                    <svg v-if="!reveal[f.key]" width="18" height="18" viewBox="0 0 24 24" fill="none"
                                        stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                                        <path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7z" />
                                        <circle cx="12" cy="12" r="3" />
                                    </svg>
                                    <!-- eye-off -->
                                    <svg v-else width="18" height="18" viewBox="0 0 24 24" fill="none"
                                        stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                                        <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24" />
                                        <line x1="1" y1="1" x2="23" y2="23" />
                                    </svg>
                                </button>
                            </div>
                        </div>
                    </div>
                </section>

                <!--
                  ════════════ 확장 영역 ════════════
                  이 위치에 향후 설정 카드들이 추가될 수 있습니다 (여유 공간).
                  user_id = 1 사용자 전용 별도 설정 자리.
                -->
                <section class="setting-card special-card" v-if="isSpecialUser">
                    <header class="card-head">
                        <h3>관리자 설정</h3>
                    </header>

                    <div class="field-grid two-col">
                        <div class="form-field">
                            <label>거래량 하한 (vol_limit)</label>
                            <input v-model.trim="form.user_options.vol_limit" type="number"
                                placeholder="예) 100000" min="0" step="1" inputmode="numeric" />
                        </div>

                        <div class="form-field">
                            <label>거래량 급증 배수 (vol_surge)</label>
                            <input v-model.trim="form.user_options.vol_surge" type="number"
                                placeholder="예) 2.5" min="0" step="any" inputmode="decimal" />
                        </div>

                        <!-- 추후 관리자 설정 항목이 이 그리드에 2단으로 추가됩니다. -->
                    </div>
                </section>

                <!-- 매수 추천 종목 메일 수신 설정은 폐기(2026-11): 추천 메일 발송을 없앴다. user_options 컬럼은 그대로 둔다. -->

                <!-- ════════════ 저장 바 ════════════ -->
                <div class="save-bar">
                    <span class="dirty-note" v-if="isDirty">변경된 항목이 있습니다.</span>
                    <span class="dirty-note clean" v-else>변경 사항 없음</span>
                    <button type="button" class="btn-reset" @click="resetForm" :disabled="!isDirty || isSaving">되돌리기</button>
                    <button type="submit" class="btn-save" :disabled="!isDirty || isSaving">
                        {{ isSaving ? '저장 중…' : '저장' }}
                    </button>
                </div>

            </form>

            <!-- 계정 삭제: 앱스토어 심사 필수(앱 안에서 탈퇴). 서버 DELETE /api/oauth/account -->
            <!-- 관리자·공용 조회 계정은 서버도 삭제를 막는다(403) — 버튼 대신 이유를 보여 준다(숨기면 '메뉴가 없다'로 보임) -->
            <section v-if="!isLoading" class="danger-zone">
                <p v-if="isSpecialUser" class="danger-note">관리자 계정은 탈퇴할 수 없어요.</p>
                <button v-else type="button" class="danger-link" @click="openDelete">회원 탈퇴(계정 삭제)</button>
            </section>
            <nav v-if="!isLoading" class="doc-links" aria-label="안내 문서">
                <RouterLink to="/privacy">개인정보 처리방침</RouterLink>
                <RouterLink to="/terms">이용약관</RouterLink>
                <RouterLink to="/support">고객지원</RouterLink>
            </nav>
        </div>

        <div v-if="deleteOpen" class="del-dim" @click.self="closeDelete">
            <section class="del-sheet" role="dialog" aria-modal="true" aria-labelledby="del-title">
                <h2 id="del-title">계정을 삭제할까요?</h2>
                <p>삭제하면 아래 정보가 바로 지워지고 되돌릴 수 없어요.</p>
                <ul>
                    <li>로그인 정보와 연결된 네이버·구글·Apple 계정 연결</li>
                    <li>증권사 연동 키, 내 설정, 관심 종목</li>
                    <li>자동매매 기록, 알림 수신 기기 정보</li>
                </ul>
                <p class="del-note">접속 기록은 관계 법령에 따라 보관할 수 있어요.</p>
                <label class="del-check">
                    <input v-model="deleteAgree" type="checkbox" />
                    <span>되돌릴 수 없다는 것을 확인했어요</span>
                </label>
                <p v-if="deleteError" class="del-error" role="alert">{{ deleteError }}</p>
                <div class="del-actions">
                    <button type="button" class="del-cancel" :disabled="isDeleting" @click="closeDelete">취소</button>
                    <button type="button" class="del-confirm" :disabled="!deleteAgree || isDeleting" @click="deleteAccount">
                        {{ isDeleting ? '삭제 중…' : '계정 삭제' }}
                    </button>
                </div>
            </section>
        </div>
    </div>
</template>

<script setup>
import aibeesApi from '@scripts/aibeesApi.js';
import mariaToast from '@scripts/mariaToast.js';
import { assUserSession } from '@scripts/stores/user-stores';
import { hasRole, WORKER_ROLE } from '@scripts/useAccess.js';
import { appleLoginAvailable, authorizeApple } from '@scripts/appleLogin.js';
import { THEMES, DEFAULT_THEME, getTheme, setTheme } from '@scripts/theme.js';

/* ── 화면 테마(기기별) ── */
const theme = ref(getTheme());
const pickTheme = (id) => {
    theme.value = id;
    setTheme(id);
};

const title = ref('계정 설정');
const router = useRouter();

/* ── 계정 삭제 ── */
const deleteOpen = ref(false);
const deleteAgree = ref(false);
const isDeleting = ref(false);
const deleteError = ref('');
const DELETE_FAILED = '계정 삭제에 실패했어요. 잠시 후 다시 시도해 주세요.';
const openDelete = () => { deleteOpen.value = true; deleteAgree.value = false; deleteError.value = ''; };
const closeDelete = () => { if (!isDeleting.value) deleteOpen.value = false; };
/**
 * Apple 로그인이 연결된 계정은 서버가 409 를 준다 → Apple 재인증으로 받은 코드를 붙여 다시 요청(서버가 Apple 연결 해지).
 * iOS 앱이 아니면 Apple 재인증을 할 수 없어 해지 없이 삭제한다(Apple ID 설정에서 직접 끊도록 안내).
 */
// 400·409 를 예외가 아닌 응답으로 받는다 — aibeesApi 인터셉터는 오류를 alert 로 띄우고 상태 코드를 버린다(401 재발급만 맡긴다).
const callDelete = (data) =>
    aibeesApi.delete('/api/oauth/account', { data, validateStatus: (s) => s !== 401 });

/** @returns {Promise<string>} 실패 사유(성공이면 빈 문자열) */
const requestDeleteAccount = async () => {
    let res = await callDelete();
    if (res.status === 409) {
        if (appleLoginAvailable()) {
            const apple = await authorizeApple();
            if (!apple) return 'Apple 계정 확인을 취소해서 삭제하지 않았어요.';
            res = await callDelete({ appleAuthorizationCode: apple.authorizationCode });
        } else {
            res = await callDelete({ skipAppleRevoke: true });
            if (res.data?.success) alert('Apple 연결은 iPhone 설정 > Apple 계정 > 로그인 및 보안 > Apple로 로그인에서 해제할 수 있어요.');
        }
    }
    return res.data?.success ? '' : (res.data?.error?.message || DELETE_FAILED);
};

const deleteAccount = async () => {
    isDeleting.value = true;
    deleteError.value = '';
    try {
        deleteError.value = await requestDeleteAccount();
        if (deleteError.value) return;
        userSession.logoutUser();
        deleteOpen.value = false;
        mariaToast.info('계정을 삭제했어요. 그동안 이용해 주셔서 감사합니다.');
        router.replace('/login');
    } catch {
        deleteError.value = DELETE_FAILED;
    } finally {
        isDeleting.value = false;
    }
};

const userSession = assUserSession();
// user_id = 1 사용자는 별도 주문(추가 설정)이 예정되어 있어 분기 처리.
const isSpecialUser = computed(() => Number(userSession.user.loginInfo.user_id) === 1);

/* ── user_detail 비밀 필드 정의 (DRY) ── */
const detailFields = [
    { key: 'kis_access_key', label: 'KIS Access Key', placeholder: '한국투자증권 App Key' },
    { key: 'kis_secret_key', label: 'KIS Secret Key', placeholder: '한국투자증권 Secret Key' },
    { key: 'tele_bot_id', label: '텔레그램 봇 ID', placeholder: 'Telegram Bot ID' },
    { key: 'tele_chat_id', label: '텔레그램 채팅 ID', placeholder: 'Telegram Chat ID' },
];

// 표시/숨김 상태
const reveal = reactive({});
detailFields.forEach(f => (reveal[f.key] = false));

/* ── 폼 상태: table 명을 1차 key, 컬럼을 하위 key 로 ── */
const blankForm = () => ({
    // 전화번호(user_phone)는 화면에서 뺐다(2026-10-10). 폼에 없으니 저장 diff 에도 안 실려 DB 값은 그대로 남는다.
    user_master: { email: '' },
    user_detail: { kis_id: '', kis_account: '', kis_access_key: '', kis_secret_key: '', tele_bot_id: '', tele_chat_id: '' },
    // vol_limit / vol_surge 는 관리자(user_id=1) 전용 항목
    user_options: { stock_buy_target_mail_flag: 'N', vol_limit: '', vol_surge: '' },
});

const form = reactive(blankForm());
let original = blankForm();   // 변경 비교용 스냅샷

const isLoading = ref(true);
const isSaving = ref(false);

/* ── 조회 ── */
// API / 알림 연동 키는 매매 사용자(WORKER_USER)에게만 보여준다(홈 최우선 타겟과 같은 기준)
const isWorker = computed(() => hasRole(WORKER_ROLE));

const fetchOptions = async () => {
    isLoading.value = true;
    try {
        // 서버는 JWT 의 user_id 기준 본인 데이터만 반환한다.
        const { data } = await aibeesApi.get('/api/v1/user-options');
        const d = data.data ?? {};

        // 서버 응답(null 안전)으로 폼 채우기
        Object.assign(form.user_master, {
            email: d.user_master?.email ?? '',
        });
        Object.assign(form.user_detail, {
            kis_id: d.user_detail?.kis_id ?? '',
            kis_account: d.user_detail?.kis_account ?? '',
            kis_access_key: d.user_detail?.kis_access_key ?? '',
            kis_secret_key: d.user_detail?.kis_secret_key ?? '',
            tele_bot_id: d.user_detail?.tele_bot_id ?? '',
            tele_chat_id: d.user_detail?.tele_chat_id ?? '',
        });
        Object.assign(form.user_options, {
            stock_buy_target_mail_flag: d.user_options?.stock_buy_target_mail_flag ?? 'N',
            // 숫자 컬럼은 비교 일관성을 위해 문자열로 보관
            vol_limit: d.user_options?.vol_limit != null ? String(d.user_options.vol_limit) : '',
            vol_surge: d.user_options?.vol_surge != null ? String(d.user_options.vol_surge) : '',
        });

        original = JSON.parse(JSON.stringify(form));
    } finally {
        isLoading.value = false;
    }
};

onMounted(fetchOptions);

/* ── 변경분(diff) 계산: table 별로 바뀐 컬럼만 ── */
const buildDiff = () => {
    const diff = {};
    for (const table of Object.keys(form)) {
        const changed = {};
        for (const key of Object.keys(form[table])) {
            if (form[table][key] !== original[table]?.[key]) {
                changed[key] = form[table][key];
            }
        }
        if (Object.keys(changed).length > 0) diff[table] = changed;
    }
    return diff;
};

const isDirty = computed(() => Object.keys(buildDiff()).length > 0);

/* ── 되돌리기 ── */
const resetForm = () => {
    const snap = JSON.parse(JSON.stringify(original));
    Object.assign(form.user_master, snap.user_master);
    Object.assign(form.user_detail, snap.user_detail);
    Object.assign(form.user_options, snap.user_options);
};

/* ── 저장: 변경된 table/컬럼만 전송 ── */
const save = async () => {
    const payload = buildDiff();
    if (Object.keys(payload).length === 0) {
        alert('변경된 항목이 없습니다.');
        return;
    }

    // 숫자 컬럼은 number(또는 빈 값이면 null)로 변환해 전송
    if (payload.user_options) {
        for (const k of ['vol_limit', 'vol_surge']) {
            if (k in payload.user_options) {
                const v = payload.user_options[k];
                payload.user_options[k] = v === '' ? null : Number(v);
            }
        }
    }

    isSaving.value = true;
    try {
        // body 예) { "user_master": { "email": "..." }, "user_options": { "stock_buy_target_mail_flag": "Y" } }
        await aibeesApi.patch('/api/v1/user-options', payload);
        original = JSON.parse(JSON.stringify(form));   // 저장 성공 → 스냅샷 갱신
        alert('저장되었습니다.');
    } finally {
        isSaving.value = false;
    }
};
</script>

<style scoped>
/* 비밀상회 — 계정 설정 */
#user-option {
    min-height: 100vh;
    background: var(--sc-bg);
    color: var(--sc-text);
    text-align: left;
}

.contents {
    max-width: 640px;
    margin: 0 auto;
    padding: 16px 16px 24px;
    box-sizing: border-box;
}

/* ── 카드 ── */
.setting-card {
    background: var(--sc-surface);
    border: 1px solid var(--sc-border);
    border-radius: 16px;
    padding: 16px 14px 18px;
    margin-bottom: 14px;
}

.card-head { margin-bottom: 12px; }
.card-head h3 {
    margin: 0;
    font-size: 13px;
    font-weight: 600;
    color: var(--sc-text-sub);
}

.special-card { border-style: dashed; border-color: var(--sc-border-strong); background: var(--sc-bg); }

/* ── 화면 테마 ── 카드 안 목록 행. 선택은 포인트 테두리 + ✓ */
.theme-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.theme-row {
    width: 100%;
    min-height: 56px;
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 8px 12px;
    border: 1px solid var(--sc-border);
    border-radius: 12px;
    background: var(--sc-surface);
    color: var(--sc-text);
    text-align: left;
    cursor: pointer;
    font: inherit;
    transition: border-color .15s, background-color .15s;
}
.theme-row.on { border-color: var(--sc-point); background: var(--sc-point-bg); }
.theme-row:focus-visible { outline: 2px solid var(--sc-point); outline-offset: 2px; }
.theme-swatch { display: inline-flex; flex: 0 0 auto; border-radius: 8px; overflow: hidden; border: 1px solid var(--sc-border-strong); }
.theme-swatch i { display: block; width: 14px; height: 32px; }
.theme-text { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
.theme-name { font-size: 15px; font-weight: 600; }
.theme-desc { font-size: 12px; color: var(--sc-text-sub); }
.theme-check { flex: 0 0 20px; text-align: center; font-size: 16px; font-weight: 700; color: var(--sc-point-ink); }

/* ── 필드 ── */
.field-grid { display: flex; flex-direction: column; gap: 14px; }
.field-grid.two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 14px 12px; }

.form-field { display: flex; flex-direction: column; gap: 6px; }
.form-field label { font-size: 13px; font-weight: 600; color: var(--sc-text); }

.form-field input {
    width: 100%;
    box-sizing: border-box;
    height: 44px;
    padding: 0 12px;
    border: 1px solid var(--sc-border-strong);
    border-radius: 12px;
    font-size: 15px;
    color: var(--sc-text);
    background: var(--sc-surface);
    transition: border-color 0.15s, box-shadow 0.15s;
}
.form-field input:focus {
    outline: none;
    border-color: var(--sc-point);
    box-shadow: 0 0 0 3px color-mix(in srgb, var(--sc-point) 28%, transparent);
}
.form-field input::placeholder { color: var(--sc-text-mute); }

/* ── 비밀 입력 + 표시 토글 ── */
.secret-input { position: relative; display: flex; align-items: center; }
.secret-input input { padding-right: 48px; }
.btn-reveal {
    position: absolute;
    right: 2px;
    top: 50%;
    transform: translateY(-50%);
    width: 44px;
    height: 44px;
    display: grid;
    place-items: center;
    border: 0;
    background: transparent;
    color: var(--sc-text-sub);
    cursor: pointer;
}

/* ── 스위치 ── */
.switch-field { flex-direction: row; align-items: center; justify-content: space-between; gap: 12px; min-height: 44px; }
.switch-text label { font-size: 15px; font-weight: 500; }

.toggle-btn {
    flex: 0 0 auto;
    width: 50px;
    height: 30px;
    border-radius: 15px;
    border: 0;
    position: relative;
    cursor: pointer;
    transition: background 0.18s;
    background: var(--sc-border-strong);
}
.toggle-btn.active { background: var(--sc-point); }
.toggle-knob {
    position: absolute;
    top: 3px;
    left: 3px;
    width: 24px;
    height: 24px;
    background: var(--sc-surface);
    border-radius: 12px;
    transition: transform 0.18s;
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.2);
}
.toggle-btn.active .toggle-knob { transform: translateX(20px); }

/* ── 저장 바 ── */
.save-bar {
    position: sticky;
    bottom: 0;
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 10px 16px;
    margin: 4px -16px 0;
    background: color-mix(in srgb, var(--sc-surface-2) 96%, transparent);
    backdrop-filter: blur(6px);
    border-top: 1px solid var(--sc-border);
}
.dirty-note { flex: 1; font-size: 13px; color: var(--sc-point-ink); font-weight: 600; }
.dirty-note.clean { color: var(--sc-text-mute); font-weight: 500; }

.btn-reset,
.btn-save {
    height: 44px;
    padding: 0 18px;
    border-radius: 12px;
    font-size: 15px;
    font-weight: 700;
    cursor: pointer;
    border: 1px solid transparent;
}
.btn-reset { background: var(--sc-surface); border-color: var(--sc-border-strong); color: var(--sc-point-ink); }
.btn-reset:disabled { opacity: 0.5; cursor: default; }
.btn-save { background: var(--sc-point); color: var(--sc-on-point); }
.btn-save:disabled { background: var(--sc-border); color: var(--sc-text-mute); cursor: default; }

/* ── 로딩 스켈레톤 ── */
.loader-rows { display: flex; flex-direction: column; gap: 12px; }
.skeleton-row {
    height: 96px;
    border-radius: 16px;
    background: linear-gradient(90deg, var(--sc-border) 25%, var(--sc-bg) 50%, var(--sc-border) 75%);
    background-size: 200% 100%;
    animation: shimmer 1.2s infinite;
}
@keyframes shimmer {
    0% { background-position: 200% 0; }
    100% { background-position: -200% 0; }
}

@media (max-width: 480px) {
    .field-grid.two-col { grid-template-columns: 1fr; }
}

.doc-links { display: flex; flex-wrap: wrap; justify-content: center; gap: 0 18px; }
.doc-links a { display: inline-flex; align-items: center; min-height: 44px; font-size: 13px; color: var(--sc-text-sub); text-decoration: none; }
/* ── 계정 삭제 ── */
.danger-zone { margin-top: 28px; padding-top: 16px; border-top: 1px solid var(--sc-border); text-align: center; }
.danger-link { min-height: 44px; padding: 0 12px; border: 0; background: transparent; color: var(--sc-text-sub); font: inherit; font-size: 14px; text-decoration: underline; cursor: pointer; }
.danger-note { margin: 0; padding: 12px 0; font-size: 13px; color: var(--sc-text-sub); }
.del-dim { position: fixed; inset: 0; z-index: 1200; display: flex; align-items: flex-end; justify-content: center; background: var(--sc-overlay); }
.del-sheet { width: 100%; max-width: 480px; box-sizing: border-box; padding: 22px 22px calc(18px + env(safe-area-inset-bottom, 0px)); border-radius: 16px 16px 0 0; background: var(--sc-surface); color: var(--sc-text); text-align: left; }
.del-sheet h2 { margin: 0; font-size: 20px; letter-spacing: -0.5px; }
.del-sheet p { margin: 8px 0 0; font-size: 14px; line-height: 1.5; color: var(--sc-text-sub); word-break: keep-all; }
.del-sheet ul { margin: 12px 0 0; padding: 12px 12px 12px 30px; border-radius: 12px; background: var(--sc-surface-2); font-size: 14px; line-height: 1.7; color: var(--sc-text); }
.del-sheet .del-note { font-size: 12.5px; color: var(--sc-text-sub); }
.del-check { display: flex; align-items: center; gap: 8px; margin-top: 16px; font-size: 14px; cursor: pointer; }
.del-check input { width: 20px; height: 20px; margin: 0; accent-color: var(--sc-up); }
.del-sheet .del-error { color: var(--sc-up); }
.del-actions { display: flex; gap: 8px; margin-top: 18px; }
.del-actions button { flex: 1; height: 52px; border: 0; border-radius: 12px; font: inherit; font-size: 16px; font-weight: 700; cursor: pointer; }
.del-cancel { background: var(--sc-surface-2); color: var(--sc-text-sub); }
.del-confirm { background: #A32D2D; color: #fff; }
.del-confirm:disabled { opacity: .4; cursor: default; }
@media (min-width: 700px) { .del-dim { align-items: center; } .del-sheet { border-radius: 16px; } }
</style>
