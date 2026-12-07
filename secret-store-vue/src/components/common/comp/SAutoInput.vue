<template>
    <div class="auto-complete-container">
        <div class="search-bar">
            <div class="search-icon">🔍</div>
            
            <div class="label-badge" v-if="props.label">
                {{ props.label }}
            </div>

            <input  
                class="main-input"
                :id="`${props.id}`"
                type="text"
                v-model="typedData"
                @input="searchData"
                placeholder="종목명 입력..."
                autocomplete="off"
                :style="`text-align: ${setAlign()}`" />
            

            <!-- hideSearchBtn: 자체 조회 버튼이 따로 있는 화면(개별차트)에서는 이 버튼이
                 아무것도 연결돼 있지 않은 죽은 버튼이라 숨긴다. 기본값 false 라
                 StockInfo/StockStrategy 등 @search 를 쓰는 기존 화면은 그대로다. -->
            <button v-if="!props.hideSearchBtn" @click="onSearchClick" class="search-btn">분석하기</button>
        </div>

        <div class="suggestion-div" v-show="!hiddenFlag">
            <ul class="suggestion-header">
                <li>
                    <div class="item s_code">코드</div>
                    <div class="item s_name">종목명</div>
                    <div class="item s_type">구분</div>
                </li>
            </ul>
            <ul class="suggestion-list">
                <li class="list-item" v-for="(data, idx) in optionList" :key="idx" @click="selectItem(data)">
                    <div class="item s_code">{{ data.stock_code }}</div>
                    <div class="item s_name">{{ data.stock_name }}</div>
                    <div class="item s_type">{{ data.type }}</div>
                </li>
            </ul>
        </div>
    </div>
</template>

<script setup>
import { ref } from 'vue';
import aibeesApi from '../../../scripts/aibeesApi.js'

const props = defineProps({
    id: String,
    label: String,
    size: String,
    width: String,
    align: String,
    autoSearch: Boolean,
    hideSearchBtn: { type: Boolean, default: false }
});

// Vue 3.4 이상에서 사용되는 defineModel
const typedData = defineModel('name');
const typedCode = defineModel('code');

// '분석하기' 버튼 클릭·목록 선택 시 부모 컴포넌트로 종목 코드를 넘긴다
const emit = defineEmits(['search']);

let debounceTimer = null;
const optionList = ref([]);
const hiddenFlag = ref(true);
// 목록에서 고른 종목명. 입력 글자가 이것과 다르면 typedCode 는 예전 종목 코드라 믿지 않는다
//   (예전엔 이름만 바꿔 치고 '분석하기'를 누르면 이전 종목이 다시 조회되거나, 처음엔 코드가 없어 아무 일도 없었다).
let pickedName = null;

const setAlign = () => {
    return props.align === undefined ? 'left' : props.align;
}

const searchData = async () => {
    if (typedData.value.length < 2) {
        hiddenFlag.value = true;
        return false;
    }

    hiddenFlag.value = false;

    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(async () => {
        const param = {
            searchTxt: typedData.value
        }
        const { data } = await aibeesApi.get('/api/v1/stocks/search', { params: param });
        optionList.value = data.data;
        optionList.value.forEach(d => {
            d.type = d.stock_type_yf == 'KQ' ? '코스닥' : '코스피'
        });
    }, 300); // 300ms deBounce
}

const applyPick = (data) => {
    clearTimeout(debounceTimer);
    hiddenFlag.value = true;
    typedData.value = data.stock_name;
    typedCode.value = data.stock_code;
    pickedName = data.stock_name;
}

// 목록에서 고르면 바로 조회한다(버튼을 한 번 더 누르지 않아도 되게).
const selectItem = (data) => {
    applyPick(data);
    if (!props.hideSearchBtn) emit('search', data.stock_code);
}

// '분석하기': 목록에서 고른 그대로면 그 코드, 아니면 입력 글자로 종목을 찾는다.
//   종목명이 정확히 같은 것 → 종목코드로 입력한 것 → 검색 결과 첫 번째 순.
const onSearchClick = async () => {
    const text = (typedData.value || '').trim();
    if (typedCode.value && text && text === pickedName) {
        hiddenFlag.value = true;
        emit('search', typedCode.value);
        return;
    }
    if (!text) return;
    let list = optionList.value || [];
    if (!list.length || !list.some(d => d.stock_name?.includes(text) || d.stock_code === text.toUpperCase())) {
        try {
            const { data } = await aibeesApi.get('/api/v1/stocks/search', { params: { searchTxt: text } });
            list = data?.data || [];
        } catch (e) {
            console.error(e);
            list = [];
        }
    }
    const pick = list.find(d => d.stock_name === text)
        || list.find(d => d.stock_code === text.toUpperCase())
        || list[0];
    if (!pick) {
        alert(`'${text}' 종목을 찾지 못했어요. 종목명을 다시 확인해 주세요.`);
        return;
    }
    applyPick(pick);
    emit('search', pick.stock_code);
}
</script>

<style lang="scss" scoped>
/* 테마에 맞는 컬러 변수 (프로젝트에 글로벌 변수가 있다면 교체하세요) */
$hover-bg: rgba(0, 229, 255, 0.15);

.auto-complete-container {
    width: inherit;
    position: relative;
    margin: auto; // 가운데 정렬 유지

    .search-bar {
        // width: 80%;
        display: flex;
        align-items: center;
        background: var(--sc-strong-bg);
        margin: auto;
        padding: 6px 6px 6px 18px;
        border-radius: 0;
        border: 1px solid var(--sc-text-mute);
        box-shadow: 0 10px 30px rgba(0, 0, 0, 0.3);

        .search-icon {
            font-size: 1.1rem;
            margin-right: 12px;
        }

        .label-badge {
            background-color: var(--sc-strong-bg);
            color: var(--sc-strong-text);
            padding: 4px 10px;
            border-radius: 0;
            font-size: 0.8rem;
            font-weight: 600;
            margin-right: 10px;
            white-space: nowrap;
        }

        input {
            background: transparent;
            border: none;
            color: var(--sc-strong-text);
            font-size: 1rem;
            font-weight: 500;

            &:focus {
                outline: none;
            }
            &::placeholder {
                color: var(--sc-text-sub);
            }
        }

        .main-input {
            flex: 1;
            height: 2.5rem;
            min-width: 100px;
        }

        .code-input {
            width: 55px;
            text-align: center;
            color: var(--sc-text-mute);
            font-size: 0.85rem;
            margin-right: 12px;
            border-left: 1px solid var(--sc-text-mute);
            padding-left: 12px;
        }

        .search-btn {
            background: var(--sc-strong-bg);
            color: var(--sc-text);
            border: none;
            padding: 10px 20px;
            border-radius: 0;
            font-weight: 800;
            cursor: pointer;
            transition: transform 0.2s;
            white-space: nowrap;

            &:active {
                transform: scale(0.95);
            }
        }
    }

    /* 드롭다운 UI 스타일링 */
    .suggestion-div {
        position: absolute;
        top: calc(100% + 10px); // 검색창 바로 아래에 띄움
        left: 0;
        width: 100%;
        background-color: var(--sc-strong-bg);
        border: 1px solid var(--sc-text-mute);
        border-radius: 0;
        box-shadow: 0 10px 30px rgba(0, 0, 0, 0.5);
        z-index: 999;
        overflow: hidden;

        ul {
            list-style: none;
            margin: 0;
            padding: 0;
        }

        li {
            display: flex;
            align-items: center;

            .item {
                padding: 10px 12px;
                font-size: 0.9rem;
            }

            .s_code {
                width: 70px;
                text-align: center;
                color: var(--sc-text);
            }

            .s_name {
                flex: 1;
                text-align: left;
                color: var(--sc-text);
                white-space: nowrap;
                overflow: hidden;
                text-overflow: ellipsis;
            }

            .s_type {
                width: 60px;
                text-align: center;
                color: var(--sc-text-mute);
            }
        }

        .suggestion-header {
            background-color: rgba(255, 255, 255, 0.05);
            border-bottom: 1px solid var(--sc-text-mute);
            
            .item {
                font-weight: 700;
                color: var(--sc-strong-text);
            }
        }

        .suggestion-list {
            max-height: 250px;
            overflow-y: auto;

            /* 웹킷 기반 브라우저 스크롤바 디자인 */
            &::-webkit-scrollbar {
                width: 6px;
            }
            &::-webkit-scrollbar-thumb {
                background: var(--sc-text-sub);
                border-radius: 0;
            }

            .list-item {
                transition: background-color 0.2s ease;

                &:hover {
                    background-color: $hover-bg;
                    cursor: pointer;
                }
            }
        }
    }
}
</style>