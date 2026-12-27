import json
import pprint
import time

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from app.batches.jobs.job import Job
from app.batches.services.stockService import StockService
from app.batches.services.userService import UserService
from app.common.utils.smtpUtils import emailUtils
from app.common.constants.Literal import Literal
from app.ext_services.kis.KisEngine import KisEngine
from app.ext_services.kis.keyLoader import list_kis_user_ids
from app.ext_services.kis.component.KisStockService import KisService
from stock_shared.strategy.reco import RecoStrategy
from stock_shared.dto.userOptionMeta import UserOptionMeta
from stock_shared.dao.stockOhlcvDailyDao import StockOhlcvDailyDao
from stock_shared.dao.tradeShapeTrainDailyDao import TradeShapeTrainDailyDao
from stock_shared.db.database import dbConn
from stock_shared.ml.shape_features import SHAPE_FEATURE_COLUMNS
from stock_shared.ml.shape_model import score as shape_score
from stock_shared.ml import chart_ox
from stock_shared.strategy import wave2_breakout
from sqlalchemy import text
from sqlalchemy.orm import Session


# 최근 N일(캘린더) 내 매수추천에 등장했던 종목은 오늘 다시 조건을 만족해도
# rank_no 산정에서 신규 종목보다 후순위로 밀린다(완전 제외 아님 — 그날 신규 후보가
# 없으면 재등장 종목도 여전히 rank1이 될 수 있다). 같은 종목 연속 반복 매수 완화 목적.
# (2026-08-08 추가. 값만 바꾸면 즉시 적용됨.)
REPEAT_PENALTY_DAYS = 5

# Home.vue 매수타겟 카드 간이차트용 슬라이스 길이(영업일). trade_buy_target_chart 저장.
CHART_DAYS = 120

# ── 2단계(top10 → 모멘텀 합성 재정렬) 매수추천 — 2026-09 세션 후속 리서치 ──────────
# RecoStrategy watch 신호(기존 경로, "watch 게이트")와 **병행**으로 동작한다.
# 전종목(get_stock_master_list) 중 watch 신호 통과 여부와 무관하게 아래 안정성
# 필터를 통과한 종목 전체를 모아, shape+OBV 모델 상위 10개를 추린 뒤, 같은 계열
# 모멘텀 지표(OBV/MACD/RSI/거래량)로 재정렬한 1위를 종합picks 1위로 삼는다.
# 편향 없는 전종목 스캔(2,608~2,664종목) 기준 여러 학습 cutoff 에서 재현된 결과:
# 단독 top1 대비 승률 +5~9%p 개선(승률 13.6%→22.7%, 평균net_edge +1.11%p→+3.80%p 등).
COMPOSITE_TOP_N = 10
COMPOSITE_PENNY_PRICE_MIN = 1000
COMPOSITE_EXTREME_MOVE_PCT = 15.0      # 최근 COMPOSITE_EXTREME_LOOKBACK일 내 이 이상 등락 있으면 제외
COMPOSITE_EXTREME_LOOKBACK = 10
COMPOSITE_ATR_RATIO_MAX = 0.10         # ATR/종가 상한(reco.atr_ratio_min=0.05 하한과 별개)
COMPOSITE_SMA20_TREND_BARS = 14        # 14봉 전 대비 sma20(ema20 필드) 상승 여부
# 모멘텀 합성점수 = 아래 5개를 그날 후보 pool 내 z-score 로 정규화한 평균.
COMPOSITE_MOMENTUM_COLS = ['obv_gap_norm', 'obv_slope3', 'ind_vol_ratio_today', 'ind_macd_hist_norm']

# ── 종합순위(composite_rank_no) 산정 방식 (2026-10-22) ─────────────────────────
#   공통코드 master_codes(stock/setting/batch/BUY_RANK_MODE) — 매 실행마다 읽는다(재시작 불필요).
#     WAVE2    (기본, 행 없을 때도) : 2파 하락 추세선 돌파 + 거래량 2배↑ 신호 종목만, 거래량 배수 큰 순 1~10위.
#                                     stock_shared.strategy.wave2_breakout 참고. 5년 검증(+15%/-8%/10일) 매매당 +0.74%,
#                                     현행 매도 규칙으로 +1.07%(2023~26 매년 +). 기존 모멘텀 1위는 같은 기간 매년 마이너스였다.
#     MOMENTUM                      : 이전 방식(shape 상위 10 → 모멘텀 재정렬).
#   WAVE2 에서 그날 신호가 없으면 종합순위는 비고, worker(RECO)는 최우선타겟이 없으면 그날 매수하지 않는다
#   (reco/buy_executor._signal_only — 2026-10-22 사용자 결정).
#   신호 판정이 실패하면 그날은 MOMENTUM 으로 자동 폴백한다.
BUY_RANK_MODE_DEFAULT = 'WAVE2'
WAVE2_TOP_N = 10
# 매수 기준(2026-12-27 사용자(대표) 승인) — 공통코드 stock/setting/batch/WAVE2_BUY_RULE, 매 실행마다 읽는다
#   눈 모양 신호는 한국거래소(KRX) 시세로 판정한다(_krx_ohlcv_for_eye) — 나머지는 통합(UN) 시세
#   EYE(기본) : 게이트 통과 2파 중 거래량 조건을 넘은 것 + 눈 모양 신호(wave2_breakout.eye_signal). 순서는 아래 WAVE2_RANK
#   PREMIUM   : 이전 기준(게이트 통과 2파만)
WAVE2_BUY_RULE_DEFAULT = 'EYE'
# 매수 후보 순서(2026-12-27 사용자(대표) 지시: "눈 점수를 제일 추천하는 것으로") — 공통코드 stock/setting/batch/WAVE2_RANK, 매 실행마다 읽는다
#   EYE_SCORE(기본) : 기존 2파·눈 모양을 나누지 않고, 차트 O/X 답을 배운 모델(chart_ox_model 최신)이 O 라고 볼 확률이 높은 순
#   VOLUME          : 이전 순서(기존 2파 먼저, 거래량 배수 큰 순). 모델을 못 읽은 날도 이 순서로 간다
WAVE2_RANK_DEFAULT = 'EYE_SCORE'
# 눌림목 구간종목 '아깝게 빠진 종목'(화면용, 2026-12-19) — 2파 돌파인데 못 넘은 사전 조건이 이 개수 이하인 것만, 하루 최대 N개
WAVE2_MISS_MAX_REASONS = 3
WAVE2_MISS_TOP_N = 10
# ┏━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┓
# ┃ ⚠ 비밀상회(private 고객) 실전 자동매매 로직 — 수정·삭제 금지                                               ┃
# ┃   이 블록과 아래 '실전 게이트' 표시가 붙은 코드(run_batch 의 wave2_universe, _process_chunk 의 univ_rows·vol20, ┃
# ┃   _select_top10 의 gate_pool 호출, _setting_float)는 워커가 실제 돈으로 사는 종목(composite_rank_no)을 정한다.   ┃
# ┃   사용자(대표)의 명시적 승인 없이 다른 작업(양봉상회·지표 저장·리팩터링 등)에서 지우거나 기준을 바꾸지 말 것.    ┃
# ┃   구조를 바꿔야 하면 게이트 결과(같은 신호·같은 순위)가 그대로인지 app/test/test_wave2_gate_unit.py 로 확인할 것.  ┃
# ┃   근거: app/test/bt_final_*.py · 메모리 research-direction-inflection-clusters · sql/stock/003_final_strategy_apply.sql ┃
# ┗━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━┛
# ── 실전 매수 게이트 (2026-11-16 사용자 확정, 연구: app/test/bt_final_*.py) ─────────────
#   2파 신호 중 그날 모집단(2파 사전 필터 통과 종목) 안에서 20일 변동성 백분위가 WAVE2_MIN_VOL_PCT 이상인 것만 순위를 매기고,
#   시장 폭(모집단 중 종가 > 20일선 비율)이 WAVE2_MIN_BREADTH 미만인 날은 순위를 하나도 매기지 않는다(워커는 그날 신호 매수 없음).
#   공통코드 master_codes(stock/setting/batch/WAVE2_MIN_VOL_PCT·WAVE2_MIN_BREADTH) 우선, 없거나 이상하면 기본값. 0 이면 끔.
WAVE2_MIN_VOL_PCT_DEFAULT = 2 / 3
WAVE2_MIN_BREADTH_DEFAULT = 0.40
# ── 기본 매수추천(옛 기계식 watch 게이트 → score/rank_no) 재개 (2026-11) ───────────
#   2026-10-26 에 앱 배포를 우선해 목록에서 뺐던(BASE_RECO=N) 것을, 단계별 추천(기본/고급/실전) 확장을 위해
#   다시 항상 저장한다(공통코드 BASE_RECO 는 폐기). 단, 워커가 읽는 trade_buy_target_stock(2파 종합순위)과는
#   별도 테이블 trade_buy_target_basic 에 저장해 매매 경로와 분리한다.
#   단계(기본/고급/실전)와 알고리즘 코드(BASIC/PREMIUM/PRIVATE)의 대응은 공통코드 master_codes(stock/setting/reco_algo),
#   단계 판정은 서버(RecoLevel).

# 2파 판정은 ZigZag 를 일봉 처음부터 진행시키므로 조회 봉수를 넉넉히(250봉 필터 + 여유). KIS 1회 100봉이라 300봉도 3회 호출.
OHLCV_MIN_BARS = 300


class StockBuyCheckJob(Job):
    # ── 장중 갱신 / 최종 배치 구분 (2026-10-17) ─────────────────────────
    #   10:00~20:00 매시 정각 = 장중 갱신(StockBuyCheckIntradayJob), 20:30 = 최종(이 클래스).
    #   둘 다 같은 ymd(오늘)의 추천 목록을 통째로 다시 쓴다 — 마지막에 돈 것이 남는다.
    #   장중 갱신은 **진행 중인 오늘 봉**(부분 거래량·미확정 종가)으로 판정하므로
    #   아래 두 가지는 최종 배치에서만 한다:
    #     · 학습셋 적재(trade_shape_train_daily) — 미확정 봉 피처가 섞이면 안 된다.
    #     · 결과 메일 발송 — 하루 1통.
    #   수동 실행(/once STOCK_BUY_CHECK_JOB)은 지금처럼 최종 배치로 동작한다.
    FINAL_RUN = True

    def __init__(self):
        super().__init__()
        self.job_name = 'StockBuyCheckJob'
        self.stockServiceImpl = StockService()
        self.userServiceImpl = UserService()
        # shape 재학습 학습셋 적재용(16_shape_train_daily_ddl.sql).
        # 전종목 피처는 이미 매일 계산되고 버려지던 값이라 추가 API 호출이 없다.
        self.shapeTrainDaoImpl = TradeShapeTrainDailyDao()
        # KIS 엔진/서비스는 run_batch 에서 유저별(스레드별)로 생성한다.
        # (여기서 미리 만들지 않음 — 병렬 워커가 각자 고유 appkey 엔진을 사용)

    def get_name(self):
        return self.job_name

    @staticmethod
    def _make_strategy(strategy_param: str):
        """전략 인스턴스 생성. 스레드별로 독립 인스턴스를 만들어 상태 공유를 피한다."""
        if strategy_param == 'KOSPI_2':
            return RecoStrategy()  # TODO : more strategy
        return RecoStrategy()

    @staticmethod
    def _build_chart_data(trade_data: list) -> list:
        """최근 CHART_DAYS 영업일의 OHLCV+SMA(5/20/60/120) 슬림 슬라이스.
        trade_data 는 compute_indicator_df() 가 만든 지표 20여 개 포함 전체 컬럼이라,
        간이차트(봉차트+이평선)에 불필요한 컬럼(MACD/BB/ATR/OBV 등)은 제외하고 필요한 것만 뽑는다."""
        rows = trade_data[-CHART_DAYS:]
        return [
            {
                "date": r.get(Literal.DATETIME),
                "open": r.get(Literal.OPEN),
                "high": r.get(Literal.HIGH),
                "low": r.get(Literal.LOW),
                "close": r.get(Literal.CLOSE),
                "volume": r.get(Literal.VOLUME),
                "ma20": r.get(Literal.EMA_20),
                "ma60": r.get(Literal.EMA_60),
                "ma120": r.get(Literal.EMA_120),
            }
            for r in rows
        ]

    @staticmethod
    def _split_even(items: list, n: int) -> list:
        """items 를 최대 n 개의 연속 청크로 단순 분할(부하 불균형은 무시)."""
        if n <= 1:
            return [items]
        size = (len(items) + n - 1) // n  # ceil
        return [items[i:i + size] for i in range(0, len(items), size)] or [[]]

    ####################################################
    # 배치 시작
    ####################################################
    def run_batch(self, **kwargs):
        # Variable Setting
        today = date.today()

        stock_list = self.stockServiceImpl.get_stock_master_list(self.session, 'batches')
        stock_option_meta: UserOptionMeta = self.userServiceImpl.get_user_options(self.session)

        end_date = kwargs.get('end_date', today.strftime('%Y-%m-%d'))
        start_date = kwargs.get('start_date', (datetime.strptime(end_date, '%Y-%m-%d') - timedelta(days=250)).strftime('%Y-%m-%d'))
        strategy_param = kwargs.get('strategy', 'KOSPI_1')
        ymd = end_date.replace('-', '')

        print(f'배치 대상 stock size : {len(stock_list)} (최종배치={self.FINAL_RUN})', flush=True)

        # ── KIS 토큰 제공 가능 유저 수 = 분할 병렬 수 (현재 2, 향후 3 등 가변) ──
        #   유저별 KIS_USER_ID 로 각각 다른 appkey(=독립 rate limit)의 KisEngine 을 만든다.
        #   유저가 없으면(=파일 단일 운영) KisEngine() 1개로 직렬 동작(기존과 동일).
        try:
            uids = list_kis_user_ids()
        except Exception as e:
            print(f"[run_batch] KIS 유저 조회 실패 → 파일 단일 엔진 fallback: {e}", flush=True)
            uids = []

        engines = []
        for uid in uids:
            try:
                engines.append((uid, KisEngine(user_id=uid)))
            except Exception as e:
                print(f"[run_batch] user_id={uid} 엔진 생성 실패 → 제외: {e}", flush=True)
        if not engines:
            # 유저 엔진이 하나도 없으면 파일 단일 엔진으로 직렬 동작(기존과 동일)
            engines = [(None, KisEngine())]

        n = len(engines)
        chunks = self._split_even(stock_list, n)
        print(f"병렬 분할: 유저 {n}명 → 청크 {[len(c) for c in chunks]}", flush=True)

        # ── 스레드는 KIS 조회+지표계산만 수행(무 DB). 결과(비-HOLD)만 리턴 ──
        result_list = []
        composite_pool = []
        buy_rule = self._wave2_buy_rule()
        print(f"[매수 기준] {buy_rule}", flush=True)
        wave2_pool = []
        wave2_universe = []      # 실전 게이트 모집단(vol20·above20) — ⚠ 비밀상회 실전 매매, 승인 없이 수정·삭제 금지(파일 상단 참고)
        train_rows = []
        miss_pool = []           # 눌림목 구간종목 화면용 — 2파 돌파했지만 사전 필터·거래량 배수에서 빠진 종목(매매 경로 아님)
        with ThreadPoolExecutor(max_workers=n) as ex:
            futures = []
            for (uid, engine), chunk in zip(engines, chunks):
                if not chunk:
                    continue
                futures.append(ex.submit(
                    self._process_chunk,
                    uid, engine, chunk, strategy_param, stock_option_meta,
                    start_date, end_date, ymd, buy_rule,
                ))
            for f in futures:
                try:
                    chunk_results, chunk_composite, chunk_train, chunk_wave2, chunk_univ, chunk_miss = f.result()
                    result_list.extend(chunk_results)
                    composite_pool.extend(chunk_composite)
                    train_rows.extend(chunk_train)
                    wave2_pool.extend(chunk_wave2)
                    wave2_universe.extend(chunk_univ)
                    miss_pool.extend(chunk_miss)
                except Exception as e:
                    print(f"[run_batch] 워커 실패: {e}", flush=True)

        # ── shape 재학습 학습셋 적재 (전종목, append-only) ──────────────────
        #   라벨(net_edge_fwd)은 향후 5봉이 필요하므로 여기서는 비워두고
        #   ShapeLabelJob 이 나중에 채운다(엠바고 5봉).
        #   실패해도 매수추천 본류를 막지 않는다 — 학습셋은 부가 산출물이다.
        #   장중 갱신은 미확정 봉이라 적재하지 않는다(FINAL_RUN 주석 참고).
        if self.FINAL_RUN:
            try:
                saved = self.shapeTrainDaoImpl.upsert_daily_bulk(self.session, train_rows)
                self.session.commit()
                print(f"학습셋 적재 완료: {saved}행 (trade_shape_train_daily)", flush=True)
            except Exception as e:
                self.session.rollback()
                print(f"[학습셋 적재 실패 — 매수추천은 계속 진행] {e}", flush=True)
        else:
            print(f"장중 갱신 → 학습셋 적재 생략 ({len(train_rows)}행)", flush=True)

        # 해당 ymd 기존 추천 삭제 — **조회가 끝난 뒤, 저장 직전**에 한다.
        #   예전엔 배치 시작 때 지워서 조회가 도는 14분 동안 오늘 목록이 비어 있었다.
        #   하루 한 번(20:00)일 땐 문제가 없었지만, 장중 매시 갱신에서는 그 사이
        #   화면·worker(get_latest_buy_target_ymd)가 오늘 목록을 못 보고 전날 목록으로 떨어진다.
        deleted_cnt = self.stockServiceImpl.clean_buy_target_stock_by_ymd(self.session, ymd)
        self.stockServiceImpl.clean_buy_target_basic_by_ymd(self.session, ymd)
        deleted_chart_cnt = self.stockServiceImpl.clean_buy_target_chart_by_ymd(self.session, ymd)
        self.session.commit()
        print(f'[{ymd}] 기존 데이터 {deleted_cnt}건(차트 {deleted_chart_cnt}건) 삭제 완료', flush=True)

        # ── 2단계(top10→모멘텀 재정렬) — watch 게이트와 병행 저장 ──────────
        #   watch 게이트를 안 거친 종목이어도 trade_buy_target_stock 행은 OHLCV/지표가
        #   항상 채워져 있어야 한다 — 그래서 "전체 행" upsert(save_buy_target_stocks_bulk)
        #   를 먼저 태우고, composite 전용 필드(momentum_composite/composite_rank_no)는
        #   그 다음에 별도 upsert 한다. 이 전체 행 upsert를 **watch 게이트 저장(아래)보다
        #   먼저** 실행해야 한다 — 같은 종목이 양쪽 다 해당되는 날, watch 게이트 쪽이
        #   나중에 real score/rank_no/재무정보로 다시 덮어써야 하기 때문이다(순서 반대면
        #   watch 게이트가 채운 score/rank_no 를 이 블록이 NULL 로 되돌려버린다).
        composite_top10 = []
        composite_rows = []          # 저장된 종합순위 행(재무 포함) — 기본 추천 보류 시 메일 본문
        try:
            composite_top10 = self._select_top10(composite_pool, wave2_pool, ymd, wave2_universe, buy_rule)
            if composite_top10:
                empty_fin = {'eps': None, 'pbr': None, 'per': None, 'roe': None, 'peg': None}
                # 재무(PER/PBR 등) — watch 게이트 종목만 스레드에서 조회해 왔기 때문에 2단계로만 뽑힌 종목은
                # 비어 있었다(2026-10-11: 기본 정렬 top10 중 8종목 PER/PBR 공란). 10종목뿐이라 여기서 직렬 조회.
                fin_engine = engines[0][1]
                fin_map = {}
                for item in composite_top10:
                    try:
                        fin_map[item['stock_code']] = fin_engine.get_finance_info(item['stock_code']) or empty_fin
                    except Exception as e:
                        print(f"[2단계 재무 조회 실패] {item['stock_code']}: {e}", flush=True)
                full_rows = [
                    {
                        'ymd': item['ymd'],
                        'stock_code': item['stock_code'],
                        'stock_name': item['stock_name'],
                        'action_type': item['action_type'],
                        'todayStock': item['todayStock'],
                        'indicator': item['indicator'],
                        'fin': fin_map.get(item['stock_code'], empty_fin),
                        'chart_data': item['chart_data'],
                        'shape_proba': item['shape_proba'],
                    }
                    for item in composite_top10
                ]
                self.stockServiceImpl.save_buy_target_stocks_bulk(self.session, full_rows)
                self.stockServiceImpl.save_buy_target_chart_bulk(self.session, full_rows)
                self.stockServiceImpl.save_composite_top10(self.session, composite_top10)
                self.session.commit()
                composite_rows = full_rows
                print(f"2단계 top10 저장 완료: {len(composite_top10)}건 (OHLCV/지표 포함) "
                      f"(1위: {composite_top10[0]['stock_name']}({composite_top10[0]['stock_code']}))", flush=True)
            else:
                print("종합순위 대상 없음 → composite_rank_no 미생성(WAVE2: worker 는 최우선타겟만 매수, MOMENTUM: score 순 폴백)", flush=True)
        except Exception as e:
            self.session.rollback()
            print(f"[2단계 top10 저장 실패, watch 게이트 결과는 유지됨] {e}", flush=True)

        # ── 눌림목 구간종목: 2파 신호 전체 + 게이트 결과(화면 표시용 별도 테이블, 2026-12-14) ──
        #   실전 게이트·순위 산정(_select_top10)과 별개다. 실패해도 배치는 계속된다.
        self._save_wave2_signals(wave2_pool, wave2_universe, composite_top10, ymd, miss_pool, buy_rule)

        # ── 메인 스레드: 후보 전체 모은 뒤 랭크 산정 → 한 번에 저장 ──
        #   기본 단계(옛 기계식 watch 게이트)는 항상 저장하되, 워커가 읽는 trade_buy_target_stock 이 아니라
        #   별도 테이블 trade_buy_target_basic 에 저장한다(매매 경로와 분리). 서버(RecoLevel)가 기본 단계 목록으로 쓴다.
        #   예외: BUY_RANK_MODE=MOMENTUM 은 워커가 score 순 폴백에 이 종목들을 쓰므로 예전처럼 원래 테이블에도 저장한다.
        if result_list:
            try:
                recent_codes = self.stockServiceImpl.get_recent_target_codes(
                    self.session, ymd, REPEAT_PENALTY_DAYS)
            except Exception as e:
                print(f"[run_batch] 최근 추천 이력 조회 실패(재추천 페널티 미적용): {e}", flush=True)
                recent_codes = set()
            result_list = self.stockServiceImpl.assign_ranks(result_list, recent_codes=recent_codes)
            try:
                self.stockServiceImpl.save_buy_target_basic_bulk(self.session, result_list)
                if self._buy_rank_mode() == 'MOMENTUM':
                    self.stockServiceImpl.save_buy_target_stocks_bulk(self.session, result_list)
                self.session.commit()
                print(f"기본 단계 추천 저장 완료: {len(result_list)}건 (trade_buy_target_basic, 랭크 포함)", flush=True)
            except Exception as e:
                self.session.rollback()
                print(f"[일괄 저장 실패] {e}", flush=True)
                raise

            # 간이차트 저장은 부가기능이라 실패해도 본 배치(매수타겟/이메일)를 막지 않는다.
            try:
                self.stockServiceImpl.save_buy_target_chart_bulk(self.session, result_list)
                self.session.commit()
                print(f"매수타겟 간이차트 저장 완료: {len(result_list)}건", flush=True)
            except Exception as e:
                self.session.rollback()
                print(f"[간이차트 저장 실패, 매수타겟 저장은 유지됨] {e}", flush=True)

        return_result = {
            'status': 'SUCCESS',
            'batch_cnt': len(stock_list),
            'desc': '매수 기대기준에 충족하는 종목이 없습니다.' if len(result_list) == 0 else f'매수 기대기준에 충족하는 종목은 총 {len(result_list)}개 입니다.'
        }
        print(f"result ==> {len(result_list)}", flush=True)

        # 추천 종목 메일 발송은 폐기했다(2026-11). 메일 전송 로직(send_mail_buy_target_stock 등)은
        # 비밀번호 초기화·가입 인증 메일에 쓸 수 있어 남겨 둔다.
        return return_result

    def _buy_rank_mode(self) -> str:
        """공통코드 stock/setting/batch/BUY_RANK_MODE. 없거나 읽기 실패면 기본(WAVE2)."""
        try:
            row = self.session.execute(text(
                "SELECT `desc` FROM master_codes WHERE `system` = 'stock' AND source = 'setting' "
                " AND category = 'batch' AND code = 'BUY_RANK_MODE'")).first()
            v = (row[0] if row else '') or ''
            v = v.strip().upper()
            return v if v in ('WAVE2', 'MOMENTUM') else BUY_RANK_MODE_DEFAULT
        except Exception as e:
            print(f"[종합순위] BUY_RANK_MODE 조회 실패 → 기본 {BUY_RANK_MODE_DEFAULT}: {e}", flush=True)
            return BUY_RANK_MODE_DEFAULT

    def _wave2_buy_rule(self) -> str:
        """공통코드 stock/setting/batch/WAVE2_BUY_RULE. 없거나 이상하거나 읽기 실패면 기본(EYE). ⚠ 실전 매수 기준."""
        try:
            row = self.session.execute(text(
                "SELECT `desc` FROM master_codes WHERE `system` = 'stock' AND source = 'setting' "
                " AND category = 'batch' AND code = 'WAVE2_BUY_RULE'")).first()
            v = str((row[0] if row else '') or '').strip().upper()
            return v if v in ('EYE', 'PREMIUM') else WAVE2_BUY_RULE_DEFAULT
        except Exception as e:
            print(f"[매수 기준] WAVE2_BUY_RULE 조회 실패 → 기본 {WAVE2_BUY_RULE_DEFAULT}: {e}", flush=True)
            return WAVE2_BUY_RULE_DEFAULT

    def _wave2_rank(self) -> str:
        """공통코드 stock/setting/batch/WAVE2_RANK. 없거나 이상하거나 읽기 실패면 기본(EYE_SCORE). ⚠ 실전 매수 순서."""
        try:
            row = self.session.execute(text(
                "SELECT `desc` FROM master_codes WHERE `system` = 'stock' AND source = 'setting' "
                " AND category = 'batch' AND code = 'WAVE2_RANK'")).first()
            v = str((row[0] if row else '') or '').strip().upper()
            return v if v in ('EYE_SCORE', 'VOLUME') else WAVE2_RANK_DEFAULT
        except Exception as e:
            print(f"[매수 순서] WAVE2_RANK 조회 실패 → 기본 {WAVE2_RANK_DEFAULT}: {e}", flush=True)
            return WAVE2_RANK_DEFAULT

    def _score_by_eye(self, wave2_pool: list) -> bool:
        """후보마다 ox_score(0~1, 차트 O/X 최신 모델이 O 라고 볼 확률)를 채운다. 모델을 못 쓰면 False(거래량순으로 간다). ⚠ 실전 매수 순서."""
        try:
            row = self.session.execute(text("SELECT model_id, model_json FROM chart_ox_model ORDER BY model_id DESC LIMIT 1")).first()
            model = json.loads(row[1]) if row else None
            if not model or model.get('names') != chart_ox.NAMES:
                print('[매수 순서] 눈 점수 모델이 없거나 지금 특징과 맞지 않음 → 거래량순', flush=True)
                return False
            scores = {}
            for r in wave2_pool:
                p = float(chart_ox.predict(model, r['ox_x'])[0]) if r.get('ox_x') else None
                scores[r['stock_code']] = p if p is not None and np.isfinite(p) else None
            for r in wave2_pool:
                r['ox_score'] = scores[r['stock_code']]
            print(f"[매수 순서] 눈 점수 모델 {row[0]}번 · 점수 {sum(v is not None for v in scores.values())}/{len(scores)}건", flush=True)
            return True
        except Exception as e:
            print(f"[매수 순서] 눈 점수 계산 실패 → 거래량순: {e}", flush=True)
            return False

    def _setting_float(self, code: str, default: float) -> float:
        """공통코드 stock/setting/batch/<code> 숫자. 없거나 숫자가 아니거나 0~1 밖이면 기본값.
        ⚠ 실전 게이트 기준값을 읽는다 — 비밀상회 실전 매매, 승인 없이 수정·삭제 금지(파일 상단 참고)."""
        try:
            row = self.session.execute(text(
                "SELECT `desc` FROM master_codes WHERE `system` = 'stock' AND source = 'setting' "
                " AND category = 'batch' AND code = :c"), {'c': code}).first()
            if row and row[0] is not None and str(row[0]).strip() != '':
                v = float(str(row[0]).strip())
                if 0.0 <= v <= 1.0:
                    return v
        except Exception as e:
            print(f"[종합순위] {code} 조회 실패 → 기본 {default}: {e}", flush=True)
        return default

    def _select_top10(self, composite_pool: list, wave2_pool: list, ymd: str, wave2_universe: list = None,
                      buy_rule: str = 'PREMIUM') -> list:
        """종합순위 산정 방식 선택(BUY_RANK_MODE). WAVE2 산정이 실패하면 MOMENTUM 으로 폴백.
        WAVE2 는 실전 매수 게이트(변동성 백분위·시장 폭)를 먼저 건다 — 게이트로 0건이 된 날은 폴백하지 않는다(쉬는 날)."""
        mode = self._buy_rank_mode()
        if mode == 'WAVE2':
            try:
                # ⚠ 실전 게이트(비밀상회 실전 매매) — 승인 없이 수정·삭제 금지. 게이트로 0건인 날은 쉬는 날이다(폴백 금지).
                min_vol = self._setting_float('WAVE2_MIN_VOL_PCT', WAVE2_MIN_VOL_PCT_DEFAULT)
                min_br = self._setting_float('WAVE2_MIN_BREADTH', WAVE2_MIN_BREADTH_DEFAULT)
                rank = self._wave2_rank() if buy_rule == 'EYE' else 'VOLUME'
                if rank == 'EYE_SCORE' and wave2_pool and not self._score_by_eye(wave2_pool):
                    rank = 'VOLUME'
                pool, info = wave2_breakout.buy_pool(wave2_pool, wave2_universe or [], min_vol, min_br, buy_rule, rank)
                n2 = sum(1 for r in wave2_pool if r.get('wave2', True))
                br = '모집단 없음(게이트 생략)' if info['breadth'] is None else f"{info['breadth'] * 100:.1f}%"
                print(f"[실전 게이트] 모집단 {info['universe']}종목 · 시장 폭 {br}(하한 {min_br * 100:.0f}%) · "
                      f"변동성 백분위 하한 {min_vol:.2f} → 2파 신호 {n2}건 중 {info['kept']}건"
                      + (' · 시장 폭 미달로 2파는 쉼' if info['skipped_day'] else ''), flush=True)
                top = self._compute_wave2_top10(pool, ymd)
                print(f"[종합순위] WAVE2({buy_rule}·{rank}) — 신호 {len(wave2_pool)}건 → {len(top)}건 순위 부여", flush=True)
                return top
            except Exception as e:
                print(f"[종합순위] WAVE2 산정 실패 → MOMENTUM 폴백: {e}", flush=True)
        top = self._compute_composite_top10(composite_pool, ymd)
        print(f"[종합순위] MOMENTUM — {len(top)}건", flush=True)
        return top

    def _save_wave2_signals(self, wave2_pool: list, wave2_universe: list, composite_top10: list, ymd: str,
                            miss_pool: list | None = None, buy_rule: str = 'PREMIUM') -> None:
        """눌림목 구간종목(trade_buy_target_wave2) 저장 — 그날 2파 신호 전체에 실전 게이트 결과를 붙인다.

        게이트를 다시 걸지 않는다. gate_pool 을 하한 0 으로 불러 **종목별 변동성 백분위·시장 폭 값만** 얻고,
        통과 여부는 실전과 같은 기준값(_setting_float)과 비교해 표시한다. 실제로 사는 목록(composite_rank_no)은
        _select_top10 결과를 그대로 옮겨 적는다. 이 함수는 실전 매매 경로에 아무것도 쓰지 않는다.

        miss_pool(2026-12-19): 2파 추세선 돌파는 했지만 사전 필터·거래량 배수에서 빠진 종목(wave2_breakout.breakout_miss).
          gate_pass='N', gate_note='빠짐 · 이유…' 로 같은 테이블에 함께 저장한다(아깝게 빠진 종목을 보기 위한 화면용).
        """
        try:
            min_vol = self._setting_float('WAVE2_MIN_VOL_PCT', WAVE2_MIN_VOL_PCT_DEFAULT)
            min_br = self._setting_float('WAVE2_MIN_BREADTH', WAVE2_MIN_BREADTH_DEFAULT)
            scored, info = wave2_breakout.gate_pool(wave2_pool, wave2_universe or [], 0.0, 0.0)
            pct_map = {r['stock_code']: r.get('vol_pct') for r in scored}
            breadth = info['breadth']
            ranks = ({r['stock_code']: r['composite_rank_no'] for r in composite_top10 or []}
                     if self._buy_rank_mode() == 'WAVE2' else {})
            rows = []
            for r in wave2_pool:
                code = r['stock_code']
                pct = pct_map.get(code)
                if breadth is None:
                    passed, note = True, '통과(모집단 없음 · 게이트 생략)'
                elif breadth < min_br:
                    passed, note = False, '시장 폭 미달'
                elif pct is None:
                    passed, note = False, '변동성 값 없음'
                elif pct < min_vol:
                    passed, note = False, '변동성 미달'
                else:
                    passed, note = True, '통과'
                if not r.get('wave2', True):
                    passed, note = False, ''
                if buy_rule == 'EYE':
                    if passed and not r.get('vol_ok'):
                        passed, note = False, '거래량 조건 미달'
                    if not passed and r.get('eye'):
                        passed, note = True, '통과'
                if passed and r.get('ox_score') is not None:
                    note = f"{note} · 눈 점수 {r['ox_score'] * 100:.0f}"
                if passed and code not in ranks:
                    note = f'{note} · 순위 {WAVE2_TOP_N}위 밖'
                ts = r.get('today_stock') or {}
                rows.append({
                    'ymd': ymd, 'stock_code': code, 'stock_name': r['stock_name'],
                    'open': ts.get('open'), 'high': ts.get('high'), 'low': ts.get('low'),
                    'close': ts.get('close', r['close']), 'volume': ts.get('volume'), 'rate': ts.get('rate'),
                    'vol_ratio': round(float(r['vol_ratio']), 4),
                    'retr': round(float(r['retr']), 4) if r.get('retr') is not None else None,
                    'since_h1': r.get('since_h1'),
                    'to_h1': round(float(r['to_h1']), 4) if r.get('to_h1') is not None else None,
                    'vol_pct': round(float(pct), 4) if pct is not None else None,
                    'breadth': round(float(breadth), 4) if breadth is not None else None,
                    'gate_pass': 'Y' if passed else 'N', 'gate_note': note,
                    'composite_rank_no': ranks.get(code),
                    'shape_proba': round(float(r['proba']), 4) if r.get('proba') is not None else None,
                })
            # ── 아깝게 빠진 종목(사전 필터·거래량 배수 미달) — 빠진 이유를 gate_note 에 ──
            #   '아깝게' = 못 넘은 조건 WAVE2_MISS_MAX_REASONS 개 이하. 덜 빠진 순(조건 수 → 거래량 배수 큰 순)으로 WAVE2_MISS_TOP_N 개.
            seen = {x['stock_code'] for x in rows}
            miss_pool = sorted([m for m in (miss_pool or [])
                                if m['stock_code'] not in seen and len(m['reasons']) <= WAVE2_MISS_MAX_REASONS],
                               key=lambda m: (len(m['reasons']), -(m.get('vol_ratio') or 0), m['stock_code']))[:WAVE2_MISS_TOP_N]
            miss_scored, _ = wave2_breakout.gate_pool(
                [m for m in miss_pool if m.get('vol20') is not None], wave2_universe or [], 0.0, 0.0)
            miss_pct = {r['stock_code']: r.get('vol_pct') for r in miss_scored}
            for m in miss_pool:
                pct = miss_pct.get(m['stock_code'])
                why = list(m['reasons'])
                if breadth is not None and breadth < min_br:
                    why.append('시장 폭')
                if pct is not None and pct < min_vol:
                    why.append('변동성')
                note = ('빠짐 · ' + ' · '.join(why))[:45]          # gate_note VARCHAR(45)
                ts = m['today_stock']
                rows.append({
                    'ymd': ymd, 'stock_code': m['stock_code'], 'stock_name': m['stock_name'],
                    'open': ts['open'], 'high': ts['high'], 'low': ts['low'], 'close': ts['close'],
                    'volume': ts['volume'], 'rate': ts['rate'],
                    'vol_ratio': round(float(m['vol_ratio']), 4) if m.get('vol_ratio') is not None else None,
                    'retr': round(float(m['retr']), 4), 'since_h1': m['since_h1'], 'to_h1': round(float(m['to_h1']), 4),
                    'vol_pct': round(float(pct), 4) if pct is not None else None,
                    'breadth': round(float(breadth), 4) if breadth is not None else None,
                    'gate_pass': 'N', 'gate_note': note, 'composite_rank_no': None, 'shape_proba': None,
                })
            self.stockServiceImpl.replace_wave2_signals(self.session, ymd, rows)
            # 미니 차트 — 같은 날 차트 테이블에 없는 종목만 보태진다(upsert, 이미 있으면 같은 값)
            self.stockServiceImpl.save_buy_target_chart_bulk(
                self.session, [{'ymd': ymd, 'stock_code': r['stock_code'], 'chart_data': r.get('chart_data')}
                               for r in list(wave2_pool) + miss_pool])
            self.session.commit()
            print(f"눌림목 구간종목 저장: 2파 신호 {len(wave2_pool)}건(게이트 통과 "
                  f"{sum(1 for x in rows if x['gate_pass'] == 'Y')}건) · 빠진 종목 {len(miss_pool)}건", flush=True)
        except Exception as e:
            self.session.rollback()
            print(f"[눌림목 구간종목 저장 실패 — 매수추천은 계속 진행] {e}", flush=True)

    @staticmethod
    def _compute_wave2_top10(wave2_pool: list, ymd: str) -> list:
        """buy_pool 이 순위 순으로 준 매수 후보에 1~10위를 매긴다.
        momentum_composite 칸에는 거래량 배수(신호 강도)를 넣는다 — 화면에 쓰이지 않는 칸이라 컬럼을 늘리지 않았다."""
        ranked = wave2_pool[:WAVE2_TOP_N]          # 순서는 wave2_breakout.buy_pool 이 정한다
        return [
            {
                'ymd': ymd,
                'stock_code': r['stock_code'],
                'stock_name': r['stock_name'],
                'close': r['close'],
                'shape_proba': round(float(r['proba']), 4) if r['proba'] is not None else None,
                'momentum_composite': round(float(r['vol_ratio']), 4),
                'composite_rank_no': k,
                'action_type': r['action_type'],
                'todayStock': r['today_stock'],
                'indicator': r['indicator'],
                'chart_data': r['chart_data'],
            }
            for k, r in enumerate(ranked, 1)
        ]

    @staticmethod
    def _compute_composite_top10(composite_pool: list, ymd: str) -> list:
        """2단계 후보 pool 전체(안정성 필터 통과분)에서 top10 을 추리고 모멘텀
        합성점수로 재정렬한다. z-score 는 그날 pool 전체 기준(top10 으로 좁히기 전)
        이어야 한다 — 리서치 검증 당시와 동일 조건."""
        if not composite_pool:
            return []

        pool = pd.DataFrame(composite_pool).dropna(subset=['proba'] + COMPOSITE_MOMENTUM_COLS + ['ind_rsi14'])
        if pool.empty:
            return []

        def _zscore(s: pd.Series) -> pd.Series:
            std = s.std()
            return (s - s.mean()) / std if std and std > 0 else s * 0.0

        for col in COMPOSITE_MOMENTUM_COLS:
            pool[f'z_{col}'] = _zscore(pool[col])
        pool['z_rsi_centered'] = _zscore(pool['ind_rsi14'] - 50)
        z_cols = [f'z_{c}' for c in COMPOSITE_MOMENTUM_COLS] + ['z_rsi_centered']
        pool['momentum_composite'] = pool[z_cols].mean(axis=1)

        top10 = pool.sort_values('proba', ascending=False).head(COMPOSITE_TOP_N)
        top10 = top10.sort_values('momentum_composite', ascending=False).reset_index(drop=True)
        top10['composite_rank_no'] = range(1, len(top10) + 1)

        return [
            {
                'ymd': ymd,
                'stock_code': r['stock_code'],
                'stock_name': r['stock_name'],
                'close': r['close'],
                'shape_proba': round(float(r['proba']), 4),
                'momentum_composite': round(float(r['momentum_composite']), 4),
                'composite_rank_no': int(r['composite_rank_no']),
                # watch 게이트를 안 거쳤어도 OHLCV/지표는 항상 채워야 한다 — 아래에서
                # save_buy_target_stocks_bulk(전체 행 upsert)에 그대로 넘길 원본.
                'action_type': r['action_type'],
                'todayStock': r['today_stock'],
                'indicator': r['indicator'],
                'chart_data': r['chart_data'],
            }
            for _, r in top10.iterrows()
        ]

    @staticmethod
    def _build_train_row(stock_code: str, row_raw) -> dict | None:
        """재학습 학습셋 1행. **fillna(0.0) 이전** raw 행에서 떠야 한다.

        결측을 0 으로 채워 쌓으면 "lookback 부족"이 "관측값 0"으로 학습된다
        (16_shape_train_daily_ddl.sql 설계 포인트 1 참고). NaN 은 None 으로 넘긴다.
        """
        dt = row_raw.get('datetime')
        if dt is None or pd.isna(dt):
            return None
        dt = str(pd.Timestamp(dt).date())

        def _v(col):
            v = row_raw.get(col)
            if v is None or pd.isna(v):
                return None
            return float(v)

        out = {'coin': stock_code, 'datetime': dt}
        for c in SHAPE_FEATURE_COLUMNS:
            out[c] = _v(c)
        out['shape_ret_1d_today'] = _v('shape_ret_1d_today')
        for c in ('open', 'high', 'low', 'close', 'volume'):
            out[c] = _v(c)
        return out

    @staticmethod
    def _composite_eligible(computed: pd.DataFrame, stock: dict) -> bool:
        """2단계(top10→모멘텀 재정렬) 후보 안정성 필터. watch 게이트와 무관하게 별도 평가한다."""
        if str(stock.get('admin_issue') or 'N').upper() == 'Y':
            return False
        if str(stock.get('trading_halt') or 'N').upper() == 'Y':
            return False
        if len(computed) < COMPOSITE_SMA20_TREND_BARS + 1:
            return False

        last = computed.iloc[-1]
        close = float(last.get(Literal.CLOSE) or 0)
        if close <= 0:
            return False

        ema20_now = float(last.get(Literal.EMA_20) or 0)
        ema20_prev = float(computed.iloc[-1 - COMPOSITE_SMA20_TREND_BARS].get(Literal.EMA_20) or 0)
        if not (ema20_now > ema20_prev):
            return False

        # 장기 추세 필터: 저가(low) > sma120(ema120 필드). 매수 필수 조건(reco.py와 동일).
        low_today = float(last.get(Literal.LOW) or 0)
        ema120_now = float(last.get(Literal.EMA_120) or 0)
        if ema120_now <= 0 or not (low_today > ema120_now):
            return False

        atr_ratio = float(last.get(Literal.ATR) or 0) / close
        if atr_ratio > COMPOSITE_ATR_RATIO_MAX:
            return False

        recent = computed.tail(COMPOSITE_EXTREME_LOOKBACK + 1)[Literal.CLOSE].astype(float)
        daily_ret_pct = recent.pct_change().abs() * 100
        if (daily_ret_pct >= COMPOSITE_EXTREME_MOVE_PCT).any():
            return False

        if bool(last.get('shape_exhaustion_flag', False)):
            return False

        return True

    ####################################################
    # 청크 워커 (스레드) — KIS 조회 + 지표계산만. DB 접근 금지.
    #   각 스레드는 자기 KisEngine(고유 appkey) 과 독립 KisService/전략 인스턴스를 사용한다.
    #   반환: (watch게이트 결과 dict 리스트, 2단계 후보 lightweight dict 리스트) 튜플.
    ####################################################
    def _krx_ohlcv_for_eye(self, engine: KisEngine, code: str, ohlcv: pd.DataFrame) -> pd.DataFrame | None:
        """눈 모양 판정용 한국거래소(KRX) 일봉. 오늘 신호가 날 수 없는 종목이면 None. ⚠ 실전 매수 기준

        배치 본류의 ohlcv 는 통합(UN, NXT 포함) 시세라 종가·거래량이 KRX 와 다르다. 눈 모양 신호는 KRX 일봉
        (stock_ohlcv_daily)으로 검증했으므로 같은 시세로 판정한다. 전 종목을 두 번 조회하지 않도록 저장된 일봉의
        전일까지 모양으로 먼저 거르고(eye_ready), 남은 종목만 KIS 에서 KRX 시세를 새로 받는다.
        저장된 일봉이 밀렸거나 수정주가가 바뀌었으면 거르지 않고 바로 새로 받는다."""
        days = pd.to_datetime(ohlcv['datetime']).dt.date
        today = days.iloc[-1]
        with Session(dbConn.engine) as session:
            old = StockOhlcvDailyDao().select_bars(session, code, days.iloc[0], today - timedelta(days=1))
        if len(old) >= wave2_breakout.MIN_BARS and str(old[-1]['trade_date'])[:10] == str(days.iloc[-2]):
            h, l, c = ([float(r[k]) for r in old] for k in ('high_price', 'low_price', 'close_price'))
            same_scale = abs(c[-1] / float(ohlcv['close'].iloc[-2]) - 1) < 0.1
            if same_scale and not wave2_breakout.eye_ready(np.array(h), np.array(l), np.array(c)):
                return None
        return self._fetch_krx_daily(engine, code, today)

    @staticmethod
    def _fetch_krx_daily(engine: KisEngine, code: str, today: date) -> pd.DataFrame | None:
        """오늘까지의 한국거래소(KRX) 일봉. 오늘 KRX 거래가 없으면 None."""
        start = (today - timedelta(days=int(OHLCV_MIN_BARS * 1.6))).strftime('%Y%m%d')
        for attempt in range(3):
            try:
                bars = engine.fetch_daily_bars(code, start, today.strftime('%Y%m%d'), call_gap=0.3)
                break
            except Exception as e:
                if attempt == 2:
                    raise
                print(f"[눈 모양] {code} KRX 시세 재시도: {e}", flush=True)
                time.sleep(1)
        if not bars or bars[-1]['trade_date'] != today:
            return None                    # 오늘 KRX 거래가 없는 종목
        df = pd.DataFrame(bars[-OHLCV_MIN_BARS:]).rename(columns={
            'trade_date': 'datetime', 'open_price': 'open', 'high_price': 'high', 'low_price': 'low', 'close_price': 'close'})
        return df

    def _process_chunk(self, uid, engine: KisEngine, chunk: list, strategy_param: str,
                       stock_option_meta: UserOptionMeta, start_date: str, end_date: str, ymd: str,
                       buy_rule: str = 'PREMIUM'):
        tag = f"u{uid}" if uid is not None else "file"
        kis_service = KisService()          # 스레드 로컬
        strategy = self._make_strategy(strategy_param)
        results = []
        composite_pool = []
        wave2_pool = []          # 2파 하락 추세선 돌파 + 거래량 2배↑ 신호(종합순위 WAVE2 모드)
        univ_rows = []           # 실전 게이트 모집단(2파 사전 필터 통과 종목의 vol20·above20) — ⚠ 비밀상회 실전 매매, 승인 없이 수정·삭제 금지
        train_rows = []          # 재학습 학습셋(전종목, 게이트 통과 무관)
        miss_rows = []           # 눌림목 구간종목 화면용 '빠진 종목'(매매 경로 아님)
        idx = 0

        def _collect_miss(ohlcv, stock, code, name):
            """2파 추세선 돌파인데 사전 필터·거래량 배수에서 빠졌으면 miss_rows 에 담는다. 실패해도 무시."""
            try:
                bad = (str(stock.get('admin_issue') or 'N').upper() == 'Y'
                       or str(stock.get('trading_halt') or 'N').upper() == 'Y')
                m = wave2_breakout.breakout_miss(ohlcv, stock.get('listed_shares'), bad, code,
                                                 vol_limit=float(stock_option_meta.vol_limit or 0))
                if m is None:
                    return
                last, prev = ohlcv.iloc[-1], ohlcv.iloc[-2]
                rate = f"{round((float(last['close']) - float(prev['close'])) / float(prev['close']) * 100, 2)}%"
                chart = ohlcv.tail(CHART_DAYS + 120).copy()
                for p, col in ((20, 'ma20'), (60, 'ma60'), (120, 'ma120')):
                    chart[col] = chart['close'].rolling(p).mean()
                chart = chart.tail(CHART_DAYS)
                m.update({
                    'stock_code': code, 'stock_name': name,
                    'today_stock': {'open': float(last['open']), 'high': float(last['high']),
                                    'low': float(last['low']), 'close': float(last['close']),
                                    'volume': int(last['volume']), 'rate': rate},
                    'chart_data': [
                        {'date': r['datetime'], 'open': float(r['open']), 'high': float(r['high']),
                         'low': float(r['low']), 'close': float(r['close']), 'volume': int(r['volume']),
                         'ma20': None if pd.isna(r['ma20']) else float(r['ma20']),
                         'ma60': None if pd.isna(r['ma60']) else float(r['ma60']),
                         'ma120': None if pd.isna(r['ma120']) else float(r['ma120'])}
                        for r in chart.to_dict(orient='records')],
                })
                miss_rows.append(m)
                print(f"[{tag}] 2파 돌파(빠짐) {name}({code}) — {' · '.join(m['reasons'])}", flush=True)
            except Exception as e:
                print(f"[{tag}] 빠진 종목 판정 실패 {code}: {e}", flush=True)

        while idx < len(chunk):
            stock = chunk[idx]
            stock_code = stock.get('stock_code')
            stock_name = stock.get('stock_name')
            print(f"[{tag}][{idx}] {stock_name}({stock_code})", flush=True)

            try:
                time.sleep(1.5)

                # 매수추천배치 일봉 조회: 국내주식기간별시세 API(FHKST03010100) 사용
                ohlcv = engine.get_daily_ohlcv(stock_code, start_date, end_date, min_days=OHLCV_MIN_BARS)
                if ohlcv is None:
                    print(f"[{tag}] 조회 불가 종목 ==> {stock_name}({stock_code})", flush=True)
                    idx += 1
                    continue

                last_close = ohlcv.iloc[-1]['close']
                if last_close < COMPOSITE_PENNY_PRICE_MIN:
                    print(f"[{tag}] skip ==> 1000원 이하 종목", flush=True)
                    _collect_miss(ohlcv, stock, stock_code, stock_name)
                    idx += 1
                    continue

                # 눈 모양 신호(EYE) — 조용히 돌파하는 종목을 잡으므로 당일 거래량 하한(vol_limit) 앞에서 판정한다. ⚠ 실전 매수 기준
                bad = (str(stock.get('admin_issue') or 'N').upper() == 'Y'
                       or str(stock.get('trading_halt') or 'N').upper() == 'Y')
                eye = krx = None
                if buy_rule == 'EYE':
                    try:
                        krx = self._krx_ohlcv_for_eye(engine, stock_code, ohlcv)
                        if krx is not None:
                            eye = wave2_breakout.eye_signal(krx, stock.get('listed_shares'), bad, stock_code)
                    except Exception as e:
                        print(f"[{tag}] 눈 모양 판정 실패 {stock_code}: {e}", flush=True)

                last_volume = ohlcv.iloc[-1]['volume']
                # 하한 미달이어도 눈 모양 신호면 계속 간다. 단 기본 추천·학습셋·모집단·2파 판정에는 넣지 않는다(기존과 같음)
                low_vol = last_volume < stock_option_meta.vol_limit
                if low_vol and eye is None:
                    print(f"[{tag}] skip ==> 거래량 미달 / volume={last_volume}", flush=True)
                    _collect_miss(ohlcv, stock, stock_code, stock_name)
                    idx += 1
                    continue

                computed = kis_service.compute_indicator_df(ohlcv, user_info=stock_option_meta)
                # 2단계 소진게이트 판정은 fillna(0.0) 전에(0으로 뭉개지면 오탐 발생) 미리 해둔다.
                last_row_raw = computed.iloc[-1]
                # ── 재학습 학습셋 스냅샷: 아래 fillna(0.0) 을 타기 **전에** 뜬다 ──
                train_row = self._build_train_row(stock_code, last_row_raw)
                is_exh = bool(
                    (last_row_raw.get('shape_bars_since_min', 0) or 0) >= 13
                    and (last_row_raw.get('shape_total_ret_14', 0) or 0) >= 0.25
                    and (last_row_raw.get('shape_ret_1d_today', 0) or 0) >= 0.10
                )
                computed['shape_exhaustion_flag'] = False
                computed.iloc[-1, computed.columns.get_loc('shape_exhaustion_flag')] = is_exh

                computed.fillna(0.0, inplace=True)
                trade_data = computed.to_dict(orient='records')

                result = strategy.get_result_with_action(trade_data, stock_option_meta)

                # shape+OBV proba 는 watch 게이트 통과 여부와 무관하게 항상 계산한다
                # (2단계 병행 후보 선정에 필요 — 2026-09 세션 후속 리서치).
                last_features = {c: trade_data[-1].get(c) for c in SHAPE_FEATURE_COLUMNS}
                shape_proba = shape_score(last_features)

                if result['action_type'] != 'HOLD' and not low_vol:
                    fin_result = engine.get_finance_info(stock_code)
                    result['stock_code'] = stock_code
                    result['stock_name'] = stock_name
                    result['ymd'] = ymd
                    result['fin'] = fin_result
                    result['chart_data'] = self._build_chart_data(trade_data)
                    result['shape_proba'] = shape_proba
                    pprint.pprint(result)
                    results.append(result)

                # 2단계 후보 적격 여부 — 학습셋 컬럼에도 그대로 기록한다.
                #   (trade_shape_scan_stock 에 ema120 이 없어 오프라인에서 재현 못 했던
                #    "low > sma120" 필터 결과가 여기 보존된다)
                is_eligible = self._composite_eligible(computed, stock)

                if train_row is not None and not low_vol:
                    train_row['shape_proba_at_scan'] = shape_proba
                    train_row['composite_eligible'] = 'Y' if is_eligible else 'N'
                    train_row['action_type'] = result.get('action_type')
                    train_rows.append(train_row)

                # 2파 하락 추세선 돌파 신호 — 오늘(마지막 봉)이 돌파일이고 거래량 2배↑ 인 종목만.
                #   판정 실패는 이 종목만 건너뛴다(다른 후보·기존 순위에 영향 없음).
                try:
                    w2 = None if low_vol else wave2_breakout.today_signal(ohlcv, stock.get('listed_shares'), bad, stock_code)
                except Exception as e:
                    print(f"[{tag}] 2파 판정 실패 {stock_code}: {e}", flush=True)
                    w2 = None
                # ⚠ 실전 게이트 모집단 수집(비밀상회 실전 매매) — 승인 없이 수정·삭제 금지. 모든 종목 지표 저장 등으로
                #   구조를 바꾸더라도 '2파 사전 필터 통과 종목 전체의 vol20·above20' 이 같은 값으로 게이트에 들어가야 한다.
                try:
                    ustat = wave2_breakout.universe_stats(ohlcv, stock.get('listed_shares'), bad, stock_code)
                except Exception as e:
                    print(f"[{tag}] 실전 게이트 모집단 계산 실패 {stock_code}: {e}", flush=True)
                    ustat = None
                if ustat is not None and not low_vol:
                    univ_rows.append({'stock_code': stock_code, **ustat})
                if w2 is None and eye is None:
                    _collect_miss(ohlcv, stock, stock_code, stock_name)   # 화면용, 게이트·순위와 무관
                sig = w2 or eye
                if sig is not None:
                    # 눈 점수 입력 — 모델이 KRX 일봉으로 배웠으므로 같은 시세로 만든다. 실패하면 점수 없이 뒤 순서로 간다
                    ox_x = None
                    if buy_rule == 'EYE':
                        try:
                            if krx is None:
                                krx = self._fetch_krx_daily(engine, stock_code, pd.to_datetime(ohlcv['datetime']).dt.date.iloc[-1])
                            if krx is not None:
                                ox_x = chart_ox.features(krx.rename(columns={k: f'{k}_price' for k in ('open', 'high', 'low', 'close')}).to_dict('records'))
                        except Exception as e:
                            print(f"[{tag}] 눈 점수 입력 실패 {stock_code}: {e}", flush=True)
                    wave2_pool.append({
                        'ox_x': ox_x,
                        'wave2': w2 is not None, 'eye': eye is not None,
                        'vol_ok': w2 is not None and wave2_breakout.premium_volume_ok(ohlcv),
                        'stock_code': stock_code,
                        'stock_name': stock_name,
                        'close': float(last_close),
                        'proba': shape_proba,
                        'vol_ratio': sig['vol_ratio'],
                        'vol20': ustat['vol20'] if ustat else None,
                        # 눌림목 구간종목 화면 표시용(게이트·순위 산정에는 쓰지 않는다)
                        'retr': sig['retr'], 'since_h1': sig['since_h1'], 'to_h1': sig['to_h1'],
                        'action_type': result['action_type'],
                        'today_stock': result['todayStock'],
                        'indicator': result['indicator'],
                        'chart_data': self._build_chart_data(trade_data),
                    })
                    print(f"[{tag}] {'2파 돌파' if w2 else '눈 모양(' + eye['kind'] + ')'} 신호 {stock_name}({stock_code}) "
                          f"거래량 {sig['vol_ratio']:.1f}배 · 되돌림 {sig['retr']:.2f} · H1까지 {sig['to_h1'] * 100:+.1f}%", flush=True)

                if shape_proba is not None and is_eligible and not low_vol:
                    # watch 게이트 통과 여부와 무관하게, trade_buy_target_stock 에 들어갈
                    # 행은 항상 OHLCV/지표가 채워져 있어야 한다 — result['todayStock']/
                    # ['indicator'] 는 이미 매 종목 계산돼 있으니(위 get_result_with_action)
                    # 그대로 참조만 하면 된다(재계산/재조회 불필요).
                    composite_pool.append({
                        'stock_code': stock_code,
                        'stock_name': stock_name,
                        'close': float(last_close),
                        'proba': shape_proba,
                        'obv_gap_norm': last_features.get('obv_gap_norm'),
                        'obv_slope3': last_features.get('obv_slope3'),
                        'ind_vol_ratio_today': last_features.get('ind_vol_ratio_today'),
                        'ind_macd_hist_norm': last_features.get('ind_macd_hist_norm'),
                        'ind_rsi14': last_features.get('ind_rsi14'),
                        'action_type': result['action_type'],
                        'today_stock': result['todayStock'],
                        'indicator': result['indicator'],
                        'chart_data': self._build_chart_data(trade_data),
                    })

                idx += 1

            except ConnectionError:
                print(f"[{tag}][{idx}] 네트워크 오류 → 3초 후 재시도...\n", flush=True)
                time.sleep(3)
                continue  # idx 유지 → 동일 종목 재시도

            except Exception as e:
                print(f"[{tag}] {str(e)}\n", flush=True)
                if "API 호출 횟수를 초과" in str(e):
                    print(f"[{tag}] 한번 더 호출....", flush=True)
                    time.sleep(1)
                    continue  # idx 유지 → 재시도
                idx += 1
                continue

        print(f"[{tag}] 청크 완료: watch게이트 후보 {len(results)}건 / 2단계 pool {len(composite_pool)}건 "
              f"/ 2파 돌파 {len(wave2_pool)}건(빠짐 {len(miss_rows)}건) / 학습셋 {len(train_rows)}건", flush=True)
        return results, composite_pool, train_rows, wave2_pool, univ_rows, miss_rows


    # smtpUtils.py 파일에서 emailUtils 객체를 임포트한다고 가정합니다.
    # from smtpUtils import emailUtils

    def send_mail_buy_target_stock(self, email_body: str, email_to: str, data_len: int):

        subject = f"[자동알림] 매수 타겟 종목 분석 결과 (총 {data_len}건)"
        # 4. 메일 발송
        # emailUtils 인스턴스 환경에 맞게 호출
        response = emailUtils.sendMail(subject=subject, body=email_body, receipt=email_to)

        if response.get('result') == 'success':
            print(f"✅ 성공적으로 '{email_to}' 주소로 분석 결과를 발송했습니다.", flush=True)
        else:
            print(f"❌ 메일 발송 실패: {response.get('msg')}", flush=True)


class StockBuyCheckIntradayJob(StockBuyCheckJob):
    """매수추천 장중 갱신 — 평일 10:00~20:00 매시 정각(batch_job_master STOCK_BUY_CHECK_INTRADAY_JOB).

    로직은 최종 배치와 같고, 학습셋 적재·메일·시작/종료 push 만 뺀다(StockBuyCheckJob.FINAL_RUN 참고).
    진행 중인 오늘 봉으로 판정하므로 거래량 하한(vol_limit)은 이른 시각일수록 덜 채워져
    후보 수가 적게 나온다 — 하루가 갈수록 최종 배치 결과에 가까워진다.
    """
    FINAL_RUN = False

    def __init__(self):
        super().__init__()
        self.job_name = 'StockBuyCheckIntradayJob'
        self.push_notify = False
