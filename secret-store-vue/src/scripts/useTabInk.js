/**
 * 탭 밑줄이 새 탭으로 미끄러져 가게 한다(2026-12-20, "디자인은 그대로 움직임만" #2 탭 밑줄).
 *
 *   const tabsEl = ref(null);
 *   const { inkStyle } = useTabInk(tabsEl, () => source.value);
 *   <div ref="tabsEl" class="tabs"> <button data-tab="basic" ...> ... <span class="ink" :style="inkStyle" /></div>
 *
 * · 탭 버튼에는 data-tab="<키>" 를 단다. 선택 키가 바뀌면 그 버튼의 위치·폭으로 밑줄을 옮긴다.
 * · 탭 글자 폭이 바뀌어도(옆 종목 수가 늦게 뜨는 경우 등) ResizeObserver 로 다시 잰다.
 * · 처음 자리 잡을 때는 미끄러지지 않고 바로 놓인다(첫 화면에서 왼쪽 끝부터 날아오지 않게).
 * · 움직임 줄이기(prefers-reduced-motion)를 켠 사용자는 CSS 쪽에서 transition 을 끈다.
 */
import { ref, computed, watch, nextTick, onMounted, onBeforeUnmount } from 'vue';

export function useTabInk(containerRef, activeKey) {
    const box = ref({ x: 0, w: 0 });
    const ready = ref(false);     // 첫 측정 전에는 밑줄을 숨긴다
    const animate = ref(false);   // 첫 배치 뒤부터만 transition

    const measure = () => {
        const root = containerRef.value;
        const key = activeKey();
        if (!root || key === null || key === undefined) return;
        const btn = root.querySelector(`[data-tab="${CSS.escape(String(key))}"]`);
        if (!btn) { ready.value = false; return; }
        box.value = { x: btn.offsetLeft, w: btn.offsetWidth };
        if (!ready.value) {
            ready.value = true;
            requestAnimationFrame(() => { animate.value = true; });
        }
    };

    let ro = null;
    onMounted(() => {
        nextTick(measure);
        if (typeof ResizeObserver !== 'undefined' && containerRef.value) {
            ro = new ResizeObserver(() => measure());
            ro.observe(containerRef.value);
            // 탭 버튼 각각의 폭 변화(종목 수가 붙는 순간)도 잡는다
            containerRef.value.querySelectorAll('[data-tab]').forEach(el => ro.observe(el));
        }
        window.addEventListener('resize', measure);
    });
    onBeforeUnmount(() => {
        ro?.disconnect();
        window.removeEventListener('resize', measure);
    });

    // 선택 탭이 바뀌면 다시 잰다. 탭 목록 자체가 바뀌는 경우(권한별 탭)에도 버튼을 다시 관찰한다.
    watch(activeKey, () => nextTick(measure));
    const refresh = () => nextTick(() => {
        if (ro && containerRef.value) containerRef.value.querySelectorAll('[data-tab]').forEach(el => ro.observe(el));
        measure();
    });

    const inkStyle = computed(() => ({
        width: `${box.value.w}px`,
        transform: `translateX(${box.value.x}px)`,
        opacity: ready.value ? 1 : 0,
        transition: animate.value ? undefined : 'none',
    }));

    return { inkStyle, refresh };
}
