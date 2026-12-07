/**
 * 모든 화면에서 더블클릭·더블탭을 막는다(2026-12-04).
 *   - 모바일 더블탭 확대: index.html 의 viewport(user-scalable=no) + html/body touch-action: manipulation 이 1차로 막는다.
 *     아래는 그걸 무시하는 웹뷰를 위한 2차 방어 — 300ms 안에 같은 자리를 두 번 탭하면 두 번째 탭의 기본 동작(확대)을 막는다.
 *     두 번째 탭의 click 은 직접 다시 보내 버튼 연타가 씹히지 않게 한다.
 *   - iOS 핀치(gesturestart): 사파리 접근성 설정이 아닌 웹뷰 안에서는 막는다.
 *   - 데스크톱 더블클릭: 글자가 파랗게 잡히는(단어 선택) 기본 동작을 막는다. 입력칸 안은 그대로 둔다.
 */
const TAP_GAP_MS = 300;
const TAP_SLOP_PX = 24;
const isEditable = (el) => !!el?.closest?.('input, textarea, select, [contenteditable=""], [contenteditable="true"]');

export const blockDoubleTapZoom = () => {
    if (typeof document === 'undefined') return;

    let lastTap = 0;
    let lastX = 0;
    let lastY = 0;
    document.addEventListener('touchend', (e) => {
        if (e.touches.length || e.changedTouches.length !== 1) return;
        const t = e.changedTouches[0];
        const now = Date.now();
        const quick = now - lastTap < TAP_GAP_MS && Math.abs(t.clientX - lastX) < TAP_SLOP_PX && Math.abs(t.clientY - lastY) < TAP_SLOP_PX;
        lastTap = quick ? 0 : now;
        lastX = t.clientX;
        lastY = t.clientY;
        if (!quick || isEditable(e.target) || !e.cancelable) return;
        e.preventDefault();             // 확대 막기 → 브라우저가 click 을 만들지 않으므로 직접 보낸다
        e.target.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, view: window, clientX: t.clientX, clientY: t.clientY }));
    }, { passive: false });

    const stopGesture = (e) => e.preventDefault();
    document.addEventListener('gesturestart', stopGesture, { passive: false });
    document.addEventListener('gesturechange', stopGesture, { passive: false });

    document.addEventListener('mousedown', (e) => {
        if (e.detail > 1 && !isEditable(e.target)) e.preventDefault();
    });
    document.addEventListener('dblclick', (e) => {
        if (!isEditable(e.target)) e.preventDefault();
    }, { capture: true });
};
