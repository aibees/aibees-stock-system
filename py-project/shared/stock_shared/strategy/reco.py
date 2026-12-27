"""
reco.py — RECO (추천매수) 전략. **실전 worker 현행 전략.**

운용모드 RECO: 20:00 배치가 만든 trade_buy_target_stock 의 1순위를 익일 전량 매수하고,
손절 > 익절 > 트레일링 > 타임스탑 순으로 매도 판정한다.

ETF_SWITCH 와 달리 유일하게 로직이 구현되어 있다. 여기를 고치면 실매매 판정이 즉시 바뀐다.
(구 reco.py / RecoStrategy 에서 이름만 옮겨온 것 — 로직 변경 없음)
"""
from stock_shared.vo.userCoinInfo import UserCoinInfo
from stock_shared.dto.userOptionMeta import UserOptionMeta
from stock_shared.strategy.base import StockStrategy, Action
from stock_shared.ml.shape_features import is_exhaustion_risk


class RecoStrategy(StockStrategy):

    MODE_CODE = 'RECO'

    def __init__(self):
        super().__init__()
        # ── 005070 백테스트 결론 반영 ─────────────────────────────
        # 진입 엣지: MACD + OBV '동시' 골든크로스 (단독 신호는 동전던지기)
        # 청산 우선순위: 1.손절(-5%) > 2.익절(+30%)
        #             > 3.트레일링(고점-k*ATR) > 4.동적 타임스탑(12봉)
        self.stop_loss_pct = 0.05      # -5% 손절
        self.take_profit_pct = 0.30    # +30% 익절 (전량)
        self.max_hold_bars = 12         # 12봉 보유 한도(동적 타임스탑 기준)
        self.rsi_overbought = 70       # 과매수 진입 차단 기준
        self.vol_ma_window = 20        # 평균 거래량 산정 기간
        # 진입 최소 거래량 = 20일 평균 * 배수.
        # 005070 검증상 엣지 신호가 '평균 이하' 거래량에서 나와, 1.0(평균 이상)은
        # 신호를 거의 다 죽임 → 죽은 거래량만 거르는 하한선(0.5)으로 설정.
        self.vol_ma_mult = 0.5

        # ── 066430(상승)·048910(하락) 비교분석 결론: 적응형 추세국면 게이트 ──
        # 기존 단일 is_uptrend(ema20>ema60)는 종목 성격을 구분 못해,
        #   · 상승종목(066430): 급등 초입(ema 약세배열)까지 차단 → 최대 수익 +63% 거래 누락
        #   · 하락종목(048910): 약한 반등에도 통과 → 떨어지는 칼 매수
        # 해결: 최근 N봉 close<ema60 비율(downtrend_ratio)로 국면을 먼저 분류한 뒤
        #   게이트 강도를 바꾼다. 격자탐색 최적값 = 윈도우 90봉 / 임계값 0.70.
        #   (066430 max ratio 0.62 → 항상 느슨, 048910 60% 구간 → 엄격 라우팅)
        self.regime_window = 90          # 분류기 봉 길이 (백테스터/라이브가 ratio 주입)
        self.regime_threshold = 0.70     # 이 이상이면 하락국면 → 엄격 게이트
        self.strict_need_macd_up = True  # 엄격: macd >= signal 모멘텀 확인 요구
        self.loose_need_vol_surge = True # 느슨: 거래량 급증 동반 진입만 허용(급등 초입 포착)
        self.surge_relax_mult = 2.0      # 상승국면 느슨 게이트의 완화 급증 배수(전봉 대비). 3배 vol_surge_n 보완
        # 하락국면 거래량-급증 우회: 하락국면이라도 '전봉 대비 N배' 거래량 급증 + 단기선 위면
        #   엄격 배열요건(ema20>ema60)을 면제하고 진입 허용 → 급반등 초입 포착(예: 109070 03-11)
        self.downtrend_surge_bypass = True
        self.surge_bypass_mult = 2.0     # 급증 판정 배수 (전봉 거래량 대비). 2.0 = 2배

        # ── #1 트레일링(샹들리에) 스탑 ───────────────────────────────────────
        # 고점 - k*ATR 아래로 내려오면 전량 청산. 진입 직후·초기 변동성에서의
        # 휩쏘를 막기 위해 '고점 기준 수익 +activate%' 도달 이후에만 활성화.
        #
        # 고점 기준은 **peak_high 단일**이다(구 trail_basis 'close'/'high' 선택 제거).
        # 라이브에서는 SellExecutor 가 소켓 체결가로 peak_high 를 실시간 갱신하고,
        # 백테스트에서는 각 봉의 high 로 갱신한다. 종가 고점 개념은 쓰지 않는다.
        # ※ user_option_reco.trail_basis 컬럼은 롤백 대비로 남겨두되 참조하지 않는다.
        self.use_trailing       = True
        self.trail_activate_pct = 0.08     # 고점수익 +8% 도달해야 트레일링 ON
        self.k_trail_atr        = 3.0      # 고점 - k*ATR (작을수록 타이트=빨리 매도). 종목 튜닝 포인트
        self.trail_floor_pct    = 0.10     # ATR 미산출 시 대체: 고점 대비 -10%
        # 고점 대비 단순 % 트레일. 예) 0.05 = 고점에서 -5% 빠지면 청산.
        #   drawdown 라인 = 고점 * (1 - trail_drawdown_pct)
        # None 이면 기존 ATR 방식(고점 - k_trail_atr*ATR)만 쓴다.
        # 활성 조건은 ATR 라인과 동일하게 trail_activate_pct 게이트를 따른다.
        self.trail_drawdown_pct = None
        # 이익반납(giveback) 라인. 고점까지 벌어둔 **평가이익 중 x% 를 반납**하면 청산.
        #   giveback 라인 = 진입가 + (1 - pct) * (고점 - 진입가)
        #                 = 고점 - pct * (고점 - 진입가)
        # 예) 0.38 · 진입 10,000 · 고점 12,000
        #     → 이익 2,000 중 38%(760) 반납 시점 = 11,240 에서 매도
        # drawdown 라인과 달리 **진입가 아래로 내려가지 않아** 번 이익을 지킨다.
        # 고점이 진입가 이하면(이익 없음) 이 라인은 쓰지 않는다.
        self.trail_giveback_pct = None
        # 이중화 스위치 (drawdown/giveback 설정 시에만 의미).
        #   True  : 설정된 라인들을 **모두 감시**. 고점에서 내려올 때
        #           먼저 닿는 쪽(=가장 높은 값)에서 매도. → max(라인들)
        #   False : ATR 라인을 빼고 drawdown/giveback 만 사용.
        self.trail_dual = True

        # 피보나치 되돌림 허용 라인. 고점에서 진입가까지의 상승폭 중
        # 되돌림 비율(38.2%/50%/61.8%)만큼 내려와도 매도하지 않고 버틴다.
        #   fib 라인 = 고점 - trail_fib_level * (고점 - 진입가)
        # giveback 라인과 계산식은 동일하되, 자유 입력이 아닌 3개 프리셋 중
        # 선택하는 전용 옵션으로 화면에 노출한다(사용자 요청: 되돌림 스탑 별도 토글).
        # 고점이 진입가 이하면(이익 없음) 이 라인은 쓰지 않는다.
        self.trail_fib_use   = False   # 사용 여부 (기본 미사용)
        self.trail_fib_level = 0.382   # 0.382 | 0.5 | 0.618

        # ── 계단식 익절 (2026-12-27, 사용자 지시) ─────────────────────────────
        # 고점수익이 start(+10%)에 닿으면 매도선을 +10%에 두고, 이후 step(+5%)마다 한 칸씩
        # 올린다(+15% 도달 → 매도선 +15%). 매도선으로 되밀리면 전량, max(+50%) 도달 시 전량.
        # 켜면 익절(take_profit_pct)과 다른 트레일링 라인(ATR·하락폭·반납·피보나치)을 **대신한다**.
        # 손절·타임스탑은 그대로다. 적용 방식은 _apply_trail_step 참고.
        self.trail_step_use       = False
        self.trail_step_start_pct = 0.10
        self.trail_step_pct       = 0.05
        self.trail_step_max_pct   = 0.50

        # ── #4 동적 타임스탑 ────────────────────────────────────────────────
        # 보유한도(max_hold_bars) 도달해도 (1) 의미있는 수익 + (2) 추세유지(20일선 위)
        # + (3) 최근 grace봉 내 신고가 갱신(추세가 살아있음) 이면 매도를 보류하고
        # 트레일링/손절에 위임한다. 정체·약세면 즉시 타임스탑. 무한 연장 방지를 위해
        # hard cap(max_hold_bars_hard)을 둔다.
        self.time_stop_extend   = True
        self.time_stop_band     = 0.02     # 정체 판정 수익밴드(이 이하면 정체로 보고 타임스탑)
        self.time_stop_grace    = 3        # 신고가 갱신이 이 봉수 이내여야 연장 허용
        self.max_hold_bars_hard = 20       # 연장 포함 절대 보유 한도

        # ── 하드코딩에서 변수화된 항목 ───────────────────────────────────
        self.rsi_ideal_low      = 40       # RSI 신뢰구간 하한
        self.rsi_ideal_high     = 65       # RSI 신뢰구간 상한

        # ── 매수 필터 on/off 스위치 ─────────────────────────────────────
        # 각 매수 게이트를 개별적으로 켜고 끈다. False면 해당 필터를 건너뛴다.
        self.enable_macd_filter      = True  # macd_ok (양권/음권 급등/갭축소)
        self.enable_rsi_filter       = True  # 과매수(rsi>=overbought) 진입 차단
        self.enable_bb_upper_filter  = True  # BB 상단 추격 금지
        self.enable_vol_avg_filter   = True  # 20일 평균 거래량 이상
        self.enable_regime_gate      = True  # 적응형 추세국면 게이트

        # ── 유동성 하한(절대치) ────────────────────────────────────────
        # 기존 vol_limit(=오늘 하루 거래량 > 사용자 하한)과 다르다 — 그건 하루 반짝
        # 거래량 튄 저유동성 종목도 통과시킨다. 이건 20일 평균 거래량 자체가
        # 기준 미달이면 그날 거래량과 무관하게 차단한다(진짜 유동성 필터).
        self.enable_avg_vol_filter   = True
        self.avg_vol_min             = 500_000  # 20일 평균 거래량 이 미만이면 진입 차단

        # ── 대조군 분석 반영 (2026-08-08, WIN 34건 vs CONTROL 470건 비교) ──────
        # trade_buy_target_stock 전체 504건 중 30%+ 도달 34건과 나머지를 비교한
        # 결과를 게이트/스코어에 반영한다. (근거: 매수추천_성공패턴_대조군분석.xlsx)
        #
        # 1) 변동성(ATR/종가): WIN 평균 11.8% vs CONTROL 평균 8.9% — 가장 유의한 차이.
        #    너무 잔잔한 종목(저변동성)은 대박 확률이 낮다 → 하한 게이트 + 스코어 가점.
        self.enable_atr_filter     = True   # atr_pct(ATR/종가) 하한 게이트 on/off
        self.atr_ratio_min         = 0.05   # 이 미만이면 진입 차단(CONTROL 평균 8.9%보다 낮게 설정, 과도한 컷 방지)
        self.atr_ratio_full_score  = 0.12   # 스코어 만점 기준(WIN 평균 11.8% 부근)

        # 2) 고점 대비 눌림(dip_from_high): WIN -19.3% vs CONTROL -12.1%.
        #    신고가 갱신 직후보다 눌림목 재진입이 유리 → 스코어 가점만(게이트는 아님,
        #    너무 깊은 눌림은 추세이탈일 수 있어 하드 필터로 쓰지 않는다).
        self.dip_from_high_min_pct  = 0.03   # 고점대비 -3% 미만(거의 신고가)이면 0점
        self.dip_from_high_full_pct = 0.15   # 고점대비 -15% 이상이면 만점

        # 3) is_vol_limit(당일 거래량 > user_options.vol_limit): WIN 34건 전원(100%) 충족,
        #    CONTROL 88.7% → 사실상 필요조건. 배치 단계(StockBuyCheckJob)에서 이미
        #    같은 기준으로 종목을 거르지만, 전략 계층에도 명시적 게이트를 둬서
        #    (백테스터 등 사전 스킵을 거치지 않는 경로에서도) 안전하게 강제한다.
        self.enable_vol_limit_filter = True

        # ── SMA120 위치 필터 (2026-09 세션, 필수조건) ─────────────────────
        # 저가(low)가 sma120(ema120 필드, 실제론 120일 단순이평)보다 낮으면 진입 금지.
        # 장기추세선 아래로 하루 중 한 번이라도 흔들린 종목(불안정한 장기추세)을 배제한다.
        self.enable_sma120_filter = True

        # ── 소진(exhaustion) 게이트 (2026-09 세션 리서치, 손실 감소 조건) ─────
        # "14봉 내내 눌림 없이 이미 크게 올랐고, 오늘도 또 급등" 상태에서 진입하면
        # 익일 급반전 확률이 높았다(사례: 유티아이 2026-09-01 → 익일 -25.3%).
        # 임계값은 stock_shared.ml.shape_features 에 있다(모델 없이도 항상 동작).
        self.enable_shape_exhaustion_filter = True

        # ── core 진입 신호 mode (MACD/OBV Optional) ─────────────────────
        # 각각 'off'(사용안함) / 'golden'(골든크로스 여부) / 'slope'(기울기 상승여부).
        #   기본값 'golden' = 기존 동작(MACD+OBV 동시 골든크로스)과 동일.
        #   both_now = macd_sig AND obv_sig. 둘 다 'off'면 core 조건 없이 필터만으로 진입.
        # freshness(신규신호 판정): golden mode는 직전 봉 크로스로 엄격 적용,
        #   slope mode는 직전 봉 기울기를 알 수 없어(prev_prev 미전달) 억제하지 않고
        #   cooldown_bars에 간격 제어를 위임한다.
        self.macd_signal_mode = 'slope'   # 'off' | 'golden' | 'slope'
        self.obv_signal_mode  = 'golden'   # 'off' | 'golden' | 'slope'

        # ── MA20(ema20 필드, 실제론 20일 단순이평) 기울기 게이트 ────────────
        # macd/obv와 달리 자기 자신과의 '골든크로스' 개념이 없어 off/slope 2가지뿐.
        # 'off'   : 미사용(기존 동작과 동일 — 위치만 보고 기울기는 안 봄)
        # 'slope' : 오늘 ema20 > 전봉 ema20 이어야 진입 허용(추가 게이트, core 신호와 별개 AND 조건)
        self.ma20_signal_mode = 'off'   # 'off' | 'slope'

    def configure(self, user_info: UserOptionMeta) -> None:
        """user_option_reco 값(UserOptionMeta.reco_*)이 있으면 __init__ 기본값을 덮어씁니다."""
        def _f(val, cast=float):
            """None이 아니면 cast 변환해서 반환, None이면 None 반환"""
            return cast(val) if val is not None else None

        def _bool(val):
            """TINYINT(1) → bool 변환. None이면 None."""
            return bool(int(val)) if val is not None else None

        overrides = {
            'stop_loss_pct':          _f(user_info.reco_stop_loss_pct),
            'take_profit_pct':        _f(user_info.reco_take_profit_pct),
            'max_hold_bars':          _f(user_info.reco_max_hold_bars, int),
            'rsi_overbought':         _f(user_info.reco_rsi_overbought, int),
            'rsi_ideal_low':          _f(user_info.reco_rsi_ideal_low, int),
            'rsi_ideal_high':         _f(user_info.reco_rsi_ideal_high, int),
            'vol_ma_window':          _f(user_info.reco_vol_ma_window, int),
            'vol_ma_mult':            _f(user_info.reco_vol_ma_mult),
            'regime_window':          _f(user_info.reco_regime_window, int),
            'regime_threshold':       _f(user_info.reco_regime_threshold),
            'strict_need_macd_up':    _bool(user_info.reco_strict_need_macd_up),
            'loose_need_vol_surge':   _bool(user_info.reco_loose_need_vol_surge),
            'surge_relax_mult':       _f(user_info.reco_surge_relax_mult),
            'downtrend_surge_bypass': _bool(user_info.reco_downtrend_surge_bypass),
            'surge_bypass_mult':      _f(user_info.reco_surge_bypass_mult),
            'use_trailing':           _bool(user_info.reco_use_trailing),
            # reco_trail_basis 는 더 이상 참조하지 않는다(peak_high 단일 기준).
            'trail_activate_pct':     _f(user_info.reco_trail_activate_pct),
            'k_trail_atr':            _f(user_info.reco_k_trail_atr),
            'trail_floor_pct':        _f(user_info.reco_trail_floor_pct),
            'trail_drawdown_pct':     _f(user_info.reco_trail_drawdown_pct),
            'trail_giveback_pct':     _f(user_info.reco_trail_giveback_pct),
            'trail_dual':             _bool(user_info.reco_trail_dual),
            'trail_fib_use':          _bool(user_info.reco_trail_fib_use),
            'trail_fib_level':        _f(user_info.reco_trail_fib_level),
            'trail_step_use':         _bool(user_info.reco_trail_step_use),
            'trail_step_start_pct':   _f(user_info.reco_trail_step_start_pct),
            'trail_step_pct':         _f(user_info.reco_trail_step_pct),
            'trail_step_max_pct':     _f(user_info.reco_trail_step_max_pct),
            'time_stop_extend':       _bool(user_info.reco_time_stop_extend),
            'time_stop_band':         _f(user_info.reco_time_stop_band),
            'time_stop_grace':        _f(user_info.reco_time_stop_grace, int),
            'max_hold_bars_hard':     _f(user_info.reco_max_hold_bars_hard, int),
            # 매수 필터 on/off 스위치
            'enable_macd_filter':     _bool(user_info.reco_enable_macd_filter),
            'enable_rsi_filter':      _bool(user_info.reco_enable_rsi_filter),
            'enable_bb_upper_filter': _bool(user_info.reco_enable_bb_upper_filter),
            'enable_vol_avg_filter':  _bool(user_info.reco_enable_vol_avg_filter),
            'enable_regime_gate':     _bool(user_info.reco_enable_regime_gate),
            'enable_shape_exhaustion_filter': _bool(user_info.reco_enable_shape_exhaustion_filter),
            'enable_sma120_filter':   _bool(user_info.reco_enable_sma120_filter),
            'enable_avg_vol_filter':  _bool(user_info.reco_enable_avg_vol_filter),
            'avg_vol_min':            _f(user_info.reco_avg_vol_min, int),
            # core 진입 신호 mode
            'macd_signal_mode':       user_info.reco_macd_signal_mode if user_info.reco_macd_signal_mode else None,
            'obv_signal_mode':        user_info.reco_obv_signal_mode  if user_info.reco_obv_signal_mode  else None,
            'ma20_signal_mode':       user_info.reco_ma20_signal_mode if user_info.reco_ma20_signal_mode else None,
        }
        for attr, val in overrides.items():
            if val is not None:
                setattr(self, attr, val)
        self._apply_trail_step()

    def _apply_trail_step(self) -> None:
        """계단식 익절이 켜져 있으면 트레일링·익절 설정을 계단 값으로 바꾼다.

        실시간 고점 추적·라인 재계산·일봉 평가가 모두 use_trailing / trail_activate_pct /
        take_profit_pct / _trail_line_of 만 보므로, 여기 한 곳만 바꾸면 전 경로에 같이 적용된다.
        """
        if not self.trail_step_use:
            return
        if self.trail_step_start_pct <= 0 or self.trail_step_pct <= 0 \
                or self.trail_step_max_pct <= self.trail_step_start_pct:
            # 잘못된 값으로 매도선이 엉뚱한 곳에 서지 않게 기본값으로 되돌린다.
            self.trail_step_start_pct, self.trail_step_pct, self.trail_step_max_pct = 0.10, 0.05, 0.50
        self.use_trailing = True
        self.trail_activate_pct = self.trail_step_start_pct - 1e-9   # 정확히 +10% 도달이 부동소수 오차로 빠지지 않게
        self.take_profit_pct = self.trail_step_max_pct

    def get_action(self, trade_data: list[dict], user_info: UserOptionMeta) -> Action:
        pass

    def get_action_with_prev(self, position_type: str, prev_info: UserCoinInfo, coin_info: UserCoinInfo, user_info: UserOptionMeta):
        self.configure(user_info)

        if position_type == 'watch':
            return self.get_action_in_watch(prev_info, coin_info, user_info)

        if position_type == 'active':
            return self.get_action_in_active(prev_info, coin_info, user_info)

        return None

    def _trail_line_of(self, entry: float, peak: float, atr: float):
        """트레일링 기준선 계산. 반환 (trail_line, 근거태그).

        세 종류의 라인:
          · ATR 라인      = 고점 - k_trail_atr * ATR
                            (ATR 미산출 시 고점 * (1 - trail_floor_pct))
          · drawdown 라인 = 고점 * (1 - trail_drawdown_pct)          [설정 시]
          · giveback 라인 = 고점 - trail_giveback_pct * (고점 - 진입가) [설정 시]
          · fib 라인      = 고점 - trail_fib_level * (고점 - 진입가)   [trail_fib_use=True 시]

        조합 규칙:
          drawdown/giveback/fib 모두 미설정 → ATR 라인 단독 (기존 동작)
          trail_dual=True  (기본)       → 설정된 라인 + ATR 라인 중 **최댓값**.
              고점에서 내려오는 중이므로 값이 큰 라인에 먼저 닿는다.
              = 여러 라인 중 먼저 도달하는 쪽에서 매도.
          trail_dual=False              → ATR 라인 제외, 설정된 라인들의 최댓값.

          trail_step_use=True           → 위 라인을 모두 무시하고 계단 라인만 쓴다.
              = 진입가 * (1 + 고점이 도달한 가장 높은 계단)

        반환 태그: 'atr' | 'floor' | 'drawdown' | 'giveback' | 'fib' | 'step'

        ※ 활성 여부(trail_activate_pct 게이트)는 호출부에서 판정한다.
          이 메서드는 라인 값만 산출한다.
        """
        if self.trail_step_use and entry:
            gain = min((peak - entry) / entry, self.trail_step_max_pct)
            n = max(int((gain - self.trail_step_start_pct) / self.trail_step_pct + 1e-9), 0)
            return entry * (1 + self.trail_step_start_pct + n * self.trail_step_pct), 'step'

        if atr and atr > 0:
            atr_line, atr_src = peak - self.k_trail_atr * atr, 'atr'
        else:
            atr_line, atr_src = peak * (1 - self.trail_floor_pct), 'floor'

        cands = []
        if self.trail_drawdown_pct:
            cands.append((peak * (1 - self.trail_drawdown_pct), 'drawdown'))
        if self.trail_giveback_pct and entry and peak > entry:
            # 이익이 난 상태에서만 의미. 반납분 = pct * (고점 - 진입가)
            cands.append((peak - self.trail_giveback_pct * (peak - entry), 'giveback'))
        if self.trail_fib_use and self.trail_fib_level and entry and peak > entry:
            # 피보나치 되돌림 라인. giveback과 계산식은 같고 프리셋 비율만 다르다.
            cands.append((peak - self.trail_fib_level * (peak - entry), 'fib'))

        if not cands:
            return atr_line, atr_src
        if self.trail_dual:
            cands.append((atr_line, atr_src))

        # 고점에서 하락 시 가장 높은 라인에 먼저 닿는다
        return max(cands, key=lambda x: x[0])

    # ──────────────────────────────────────────────────────────────────
    # 매도 판별 (전량 매도 정책 / 분할 없음)
    #  우선순위: 1.손절(-5%) > 2.익절(+30%)
    #          > 3.트레일링(#1, max(고점-k*ATR, 고점*(1-dd%))) > 4.동적 타임스탑(#4)
    #  포지션 상태(entry_price/bars_held/peak_high/bars_since_peak)는
    #  백테스트 엔진이 진입 시 세팅하고 매 봉 갱신해야 한다.
    #
    #  OBV 데드크로스 단독 손절(SELL_OBV_DEAD)은 검토 후 폐기(2026-09).
    #  가격이 손절선 근처에도 안 갔는데(심지어 수익 중에도) 매도되는 오탐이 잦아
    #  신뢰할 수 있는 매도 신호가 아니라고 판단했다. is_obv_dead 자체는 더 이상
    #  매도 판정에 쓰이지 않는다.
    # ──────────────────────────────────────────────────────────────────
    def get_action_in_active(self, prev_info: UserCoinInfo, coin_info: UserCoinInfo, user_info: UserOptionMeta) -> dict:
        close = coin_info.close
        entry = user_info.entry_price if user_info.entry_price > 0 else user_info.avg_price

        profit_pct = (close - entry) / entry if entry > 0 else 0.0
        stop_price = entry * (1 - self.stop_loss_pct)     # -5% 손절선
        target_price = entry * (1 + self.take_profit_pct) # +30% 익절선
        is_above_ema20 = close > coin_info.ema20 if coin_info.ema20 else False  # 20일선 위

        # 가격 손절: -5% 하회하더라도 20일선 위에 있으면 유지
        price_stop_valid = (close <= stop_price) and not is_above_ema20

        # ── 트레일링(#1) 기준선 산출 ──────────────────────────────
        # 고점은 peak_high 단일 기준. 라이브는 소켓 체결가로, 백테스트는 봉 high 로
        # 갱신된 값이 들어온다.
        peak = user_info.peak_high or close
        atr = float(coin_info.atr) if (coin_info.atr and float(coin_info.atr) > 0) \
              else float(user_info.entry_atr or 0)
        trail_line, trail_src = self._trail_line_of(entry, peak, atr)
        peak_gain = (peak - entry) / entry if entry > 0 else 0.0
        trail_on = self.use_trailing and peak_gain >= self.trail_activate_pct
        trail_valid = trail_on and (close <= trail_line)

        # ── 1. 손절 (최우선) : 가격이 실제로 손절선을 하회한 경우만 ──────
        if price_stop_valid:
            return self._build_sell(coin_info, user_info, Action.SELL_STOP_LOSS, profit_pct,
                                    stop_price, target_price,
                                    extra={'is_above_ema20': 'Y' if is_above_ema20 else 'N'})

        # ── 2. 익절 : +30% 도달 ───────────────────────────────────
        if close >= target_price:
            return self._build_sell(coin_info, user_info, Action.SELL_PROFIT, profit_pct,
                                    stop_price, target_price)

        # ── 3. 트레일링 스탑(#1) : 활성화 후 고점-k*ATR 하회 시 전량 청산 ──
        if trail_valid:
            return self._build_sell(coin_info, user_info, Action.SELL_TRAIL, profit_pct,
                                    stop_price, target_price,
                                    extra={'peak': round(peak, 2),
                                           'trail_line': round(trail_line, 2),
                                           'trail_src': trail_src,
                                           'peak_gain': str(round(peak_gain * 100, 2)) + '%',
                                           'trail_basis': 'peak_high'})

        # ── 4. 동적 타임스탑(#4) : 보유한도 도달 시에만 평가 ───────────────
        #  추세 생존(수익+20일선 위+최근 신고가) 이면 보류→트레일/손절에 위임,
        #  정체·약세 또는 hard cap 초과면 즉시 타임스탑.
        if user_info.bars_held >= self.max_hold_bars:
            bars_since_peak = getattr(user_info, 'bars_since_peak', 0)
            trend_alive = (profit_pct > self.time_stop_band) and is_above_ema20 \
                          and (bars_since_peak <= self.time_stop_grace)
            over_hard = user_info.bars_held >= self.max_hold_bars_hard
            if self.time_stop_extend and trend_alive and not over_hard:
                # 매도 보류: 트레일링/손절이 청산을 책임진다
                return self._build_sell(coin_info, user_info, Action.HOLD, profit_pct,
                                        stop_price, target_price,
                                        extra={'time_stop': 'EXTENDED',
                                               'bars_since_peak': bars_since_peak})
            return self._build_sell(coin_info, user_info, Action.SELL_TIME, profit_pct,
                                    stop_price, target_price,
                                    extra={'bars_since_peak': bars_since_peak,
                                           'over_hard': 'Y' if over_hard else 'N'})

        return self._build_sell(coin_info, user_info, Action.HOLD, profit_pct,
                                stop_price, target_price)

    def _build_sell(self, coin_info: UserCoinInfo, user_info: UserOptionMeta, action: Action,
                    profit_pct: float, stop_price: float, target_price: float,
                    extra: dict = None) -> dict:
        sell_ctx = {
            'profit_pct':   str(round(profit_pct * 100, 2)) + "%",
            'entry_price':  user_info.entry_price,
            'bars_held':    user_info.bars_held,
            'stop_price':   round(stop_price, 2),
            'target_price': round(target_price, 2),
        }
        if extra:
            sell_ctx.update(extra)
        return {
            'stock_code':    coin_info.coin_code,
            'stock_name':    '',
            'action_type':   action.name,
            'result_action': action,
            'todayStock': {
                'open':   coin_info.open,
                'high':   coin_info.high,
                'low':    coin_info.low,
                'close':  coin_info.close,
                'volume': coin_info.volume,
            },
            'sell_ctx': sell_ctx,
        }

    def get_action_in_watch(self, prev_info: UserCoinInfo, coin_info: UserCoinInfo, user_info: UserOptionMeta) -> dict:
        result_action = Action.HOLD

        # ── 공통 지표 사전 계산 ────────────────────────────────────────────
        rate_str = str(round((coin_info.close - prev_info.close) / prev_info.close * 100, 2)) + "%" \
            if prev_info.close > 0 else "0%"

        # ── 핵심 신호: MACD/OBV 각각 mode(off/golden/slope) 조합 ──────────────
        is_macd_g = coin_info.macd_g_cross_n == 'G'
        is_obv_g  = coin_info.obv_g_cross_n  == 'G'
        macd_slope_up = float(coin_info.macd) > float(prev_info.macd)  # MACD 기울기 상승
        obv_slope_up  = float(coin_info.obv)  > float(prev_info.obv)   # OBV 기울기 상승
        ma20_slope_up = bool(coin_info.ema20 and prev_info.ema20 and
                              float(coin_info.ema20) > float(prev_info.ema20))  # MA20(ema20) 기울기 상승

        # MACD 갭 축소 조건: 갭이 좁혀지는 중(크로스 임박) & 기울기 양수 (macd_ok 필터/지표용)
        curr_macd_gap = float(coin_info.macd) - float(coin_info.macd_s)
        prev_macd_gap = float(prev_info.macd)  - float(prev_info.macd_s)
        is_macd_gap_closing = (curr_macd_gap > prev_macd_gap) and \
                              (float(coin_info.macd) > float(prev_info.macd))
        is_macd_signal = is_macd_g or is_macd_gap_closing  # 지표(indicator)·참고용

        def _signal_ok(mode, is_golden, is_slope_up):
            """core 진입 신호 mode 판정. off=조건없음(통과)."""
            if mode == 'slope':  return is_slope_up
            if mode == 'off':    return True
            return is_golden     # 'golden'(기본)

        macd_sig = _signal_ok(self.macd_signal_mode, is_macd_g, macd_slope_up)
        obv_sig  = _signal_ok(self.obv_signal_mode,  is_obv_g,  obv_slope_up)
        both_now = macd_sig and obv_sig

        # freshness: 직전 봉이 이미 동일 core 신호 + 필터를 통과했으면 신규 아님.
        #   golden mode → 직전 봉 크로스 flag로 엄격 판정.
        #   slope mode  → 직전 봉 기울기 불가지(prev_prev 미전달) → False로 두어 억제하지 않음
        #                 (연속 재진입 간격은 cooldown_bars가 담당).
        #   off mode    → 조건 없음 → 직전에도 '통과'로 간주(True).
        def _prev_signal_ok(mode, prev_is_golden):
            if mode == 'slope':  return False   # 알 수 없음 → 억제 안 함
            if mode == 'off':    return True    # 조건 없음 → 중립(AND에 영향 X)
            return prev_is_golden               # 'golden'
        # core 신호가 하나도 없으면(둘 다 off) freshness 억제 대상이 없다 →
        # 매 봉 필터만으로 판정('그냥 허용'). 연속 재진입은 cooldown_bars가 담당.
        has_core_signal = (self.macd_signal_mode != 'off') or (self.obv_signal_mode != 'off')
        if has_core_signal:
            prev_macd_sig = _prev_signal_ok(self.macd_signal_mode, prev_info.macd_g_cross_n == 'G')
            prev_obv_sig  = _prev_signal_ok(self.obv_signal_mode,  prev_info.obv_g_cross_n  == 'G')
            both_prev = prev_macd_sig and prev_obv_sig
            prev_full_pass = both_prev \
                and (prev_info.rsi < self.rsi_overbought) \
                and (prev_info.close <= prev_info.bb_upper) \
                and ((prev_info.vol_avg <= 0) or (prev_info.volume >= prev_info.vol_avg * self.vol_ma_mult))
        else:
            prev_full_pass = False
        is_dual_fresh = both_now and not prev_full_pass

        # ── 보조 필터 ────────────────────────────────────────────────────
        candle_center = (coin_info.open + coin_info.close) / 2

        is_rsi_overbought  = coin_info.rsi >= self.rsi_overbought   # 과매수 진입 차단
        is_rsi_ideal       = self.rsi_ideal_low <= coin_info.rsi <= self.rsi_ideal_high  # 신뢰 구간
        is_macd_above_zero = coin_info.macd > 0                     # 상승추세 확인(0선 위)
        is_vol_surge       = coin_info.vol_surge_n > 0              # 거래량 급증(강화 신호)
        is_under_bb_upper  = coin_info.close <= coin_info.bb_upper  # 상단 추격 금지
        # 평균 거래량 기준 — 20일 평균 대비 이상이어야 진입 (종목 편차에 강함)
        is_vol_above_avg   = (coin_info.vol_avg <= 0) or \
                             (coin_info.volume >= coin_info.vol_avg * self.vol_ma_mult)

        # ── 대조군 분석(2026-08-08) 반영 지표 ────────────────────────────
        is_vol_limit  = coin_info.volume > user_info.vol_limit        # 당일 거래량 > 사용자 하한(필수조건에 가까움)
        # 20일 평균 거래량 자체가 유동성 하한 미달이면 그날 거래량과 무관하게 차단.
        # vol_avg<=0 은 lookback 부족(신규상장 등) → 판단 보류(통과).
        is_avg_vol_ok = (coin_info.vol_avg <= 0) or (coin_info.vol_avg >= self.avg_vol_min)
        # atr_pct 필드는 라이브(compute_indicator_df)에만 채워지고 trade_candle_data
        # DB 컬럼엔 없어(백테스터/DB 재생 경로에서 0으로 빠짐) atr/close 로 직접 계산한다.
        atr_ratio     = (float(coin_info.atr or 0.0) / float(coin_info.close)) if coin_info.close else 0.0
        is_atr_ok     = atr_ratio >= self.atr_ratio_min
        recent_high   = float(coin_info.recent_high or 0.0)
        # DB(trade_candle_data) 경로에선 close 가 Decimal 로 온다(라이브는 float) — 혼합연산 방지 위해 float 캐스팅.
        dip_from_high = ((float(coin_info.close) - recent_high) / recent_high) if recent_high > 0 else 0.0  # <=0. 눌림목 깊이
        # 음권 골든크로스 허용 조건: macd > macd_s(이미 골든크로스 상태) + 기울기 양수(전봉 대비 상승)
        is_macd_rising_fast = (coin_info.macd > coin_info.macd_s) and \
                              (coin_info.macd > prev_info.macd)
        # 소진(exhaustion) 게이트 — 2026-09 세션 리서치. shape_* 는 compute_indicator_df 가
        # 채운다(백테스터/DB 재생 경로처럼 안 채워졌으면 전부 0.0 → 조건 미달로 항상 False).
        is_shape_exhausted = is_exhaustion_risk(
            coin_info.shape_bars_since_min,
            coin_info.shape_total_ret_14,
            coin_info.shape_ret_1d_today,
        )
        # MACD 조건: 양권(0선 위) OR 음권이지만 빠르게 상승 중 OR 크로스 임박(갭 축소 중)
        macd_ok = is_macd_above_zero or is_macd_rising_fast or is_macd_gap_closing
        # 중기 추세 필터: ema20 > ema60 (상승 정렬). 매수 필수 조건.
        is_uptrend = bool(coin_info.ema20 and coin_info.ema60 and coin_info.ema20 > coin_info.ema60)
        # 장기 추세 필터: 저가(low) > sma120(ema120 필드). 매수 필수 조건.
        is_above_sma120 = bool(coin_info.ema120 and coin_info.low > coin_info.ema120)

        # ── 적응형 추세국면 게이트 (구 is_uptrend 단일 게이트 대체) ──────────
        # 1) 국면 분류: 최근 N봉 중 close<ema60 비율로 하락국면 여부 판정
        dt_ratio = float(coin_info.downtrend_ratio or 0.0)
        is_downtrend_regime = dt_ratio >= self.regime_threshold

        above_ema20  = bool(coin_info.ema20 and coin_info.close > coin_info.ema20)
        above_ema60  = bool(coin_info.ema60 and coin_info.close > coin_info.ema60)
        ema_stack_up = is_uptrend                                   # ema20 > ema60
        macd_ge_sig  = float(coin_info.macd) >= float(coin_info.macd_s)

        # 거래량 급증(완화 기준): 당일 거래량 >= 전봉 거래량 * surge_relax_mult(기본 2배)
        #   3배짜리 vol_surge_n 이 못 잡는 2배대 돌파(예: 015760 01-12 ≈2.1배)를 보완
        prev_vol = float(prev_info.volume or 0)
        is_surge_relaxed = prev_vol > 0 and float(coin_info.volume) >= prev_vol * self.surge_relax_mult

        if is_downtrend_regime:
            # 하락국면 → 방어: 완전한 상승배열 + 모멘텀 확인된 경우만 진입(떨어지는 칼 차단)
            strict_ok = above_ema60 and ema_stack_up and (macd_ge_sig or not self.strict_need_macd_up)
            # 단, 거래량 급증(2배) 동반 + 단기선 위면 배열요건 면제하고 진입 허용(급반등 초입)
            surge_bypass = self.downtrend_surge_bypass and above_ema20 and is_surge_relaxed
            regime_gate = strict_ok or surge_bypass
            regime_label = 'DOWN'
        else:
            # 상승국면 → 수익 극대화: 단기선 위 + 거래량 급증(3배 vol_surge_n OR 완화 2배)
            #   → 3배에 못 미치는 돌파(예: 015760 01-12, 약 2.1배)도 포착
            regime_gate = above_ema20 and (is_vol_surge or is_surge_relaxed or not self.loose_need_vol_surge)
            regime_label = 'UP'

        # ── 공통 indicator 빌더 ───────────────────────────────────────────
        def _build_result(action: Action, extra: dict = None) -> dict:
            indicator = {
                'macd_cross':           coin_info.macd_g_cross_n,
                'obv_cross':            coin_info.obv_g_cross_n,
                'is_dual_cross':        'Y' if both_now              else 'N',
                'is_dual_fresh':        'Y' if is_dual_fresh         else 'N',
                'macd_mode':            self.macd_signal_mode,
                'obv_mode':             self.obv_signal_mode,
                'macd_sig':             'Y' if macd_sig              else 'N',
                'obv_sig':              'Y' if obv_sig               else 'N',
                'macd_slope_up':        'Y' if macd_slope_up         else 'N',
                'obv_slope_up':         'Y' if obv_slope_up          else 'N',
                'ma20_mode':            self.ma20_signal_mode,
                'ma20_slope_up':        'Y' if ma20_slope_up         else 'N',
                'ma20_slope':           round(float(coin_info.ema20 or 0) - float(prev_info.ema20 or 0), 4),
                'is_macd_signal':       'Y' if is_macd_signal        else 'N',
                'is_macd_gap_closing':  'Y' if is_macd_gap_closing   else 'N',
                'is_vol_above_avg':     'Y' if is_vol_above_avg      else 'N',
                'is_macd_above_zero':   'Y' if is_macd_above_zero    else 'N',
                'is_macd_rising_fast':  'Y' if is_macd_rising_fast   else 'N',
                'macd_ok':              'Y' if macd_ok               else 'N',
                'is_uptrend':           'Y' if is_uptrend            else 'N',
                'regime':               regime_label,
                'downtrend_ratio':      round(dt_ratio, 2),
                'regime_gate':          'Y' if regime_gate           else 'N',
                'is_surge_relaxed':     'Y' if is_surge_relaxed      else 'N',
                'is_under_bb_upper':    'Y' if is_under_bb_upper     else 'N',
                'is_vol_surge':         'Y' if is_vol_surge          else 'N',
                # 저장(DAO)용 지표 — 리팩터링 때 누락됐던 키 복구
                'is_vol_limit':         'Y' if is_vol_limit          else 'N',  # 오늘 거래량 > user_options.vol_limit
                'is_over_on_mid':       'Y' if above_ema20           else 'N',  # 종가 > ema20(20일선 위)
                'is_bb_mid_breakout':   'Y' if (coin_info.bb_mid_breakout or 0) > 0 else 'N',    # bb_mid 돌파
                'is_rsi_ideal':         'Y' if is_rsi_ideal          else 'N',
                'is_rsi_overbought':    'Y' if is_rsi_overbought     else 'N',
                'rsi':                  round(coin_info.rsi, 2),
                'macd':                 round(float(coin_info.macd), 4),
                'macd_slope':           round(float(coin_info.macd) - float(prev_info.macd), 4),
                'macd_gap':             round(curr_macd_gap, 4),
                'macd_gap_delta':       round(curr_macd_gap - prev_macd_gap, 4),
                # ── 대조군 분석(2026-08-08) 반영 지표 ─────────────────────
                'atr_ratio':            round(atr_ratio, 4),                    # ATR/종가(변동성)
                'is_atr_ok':            'Y' if is_atr_ok             else 'N',
                'dip_from_high':        round(dip_from_high, 4),                # 고점 대비 눌림 깊이(<=0)
                # ── shape 소진게이트(2026-09 세션 리서치) ─────────────────
                'shape_exhaustion':     'Y' if is_shape_exhausted    else 'N',
                'shape_total_ret_14':   round(float(coin_info.shape_total_ret_14 or 0), 4),
                'shape_bars_since_min': coin_info.shape_bars_since_min,
                'is_avg_vol_ok':        'Y' if is_avg_vol_ok         else 'N',   # 20일 평균거래량 하한
                'vol_avg':              round(float(coin_info.vol_avg or 0), 0),
                'is_above_sma120':      'Y' if is_above_sma120       else 'N',   # 저가 > sma120(장기추세)
                'ema120':               round(float(coin_info.ema120 or 0), 2),
            }
            if extra:
                indicator.update(extra)
            return {
                'stock_code': coin_info.coin_code,
                'stock_name': '',
                'action_type': action.name,
                'todayStock': {
                    'open':   coin_info.open,
                    'high':   coin_info.high,
                    'low':    coin_info.low,
                    'close':  coin_info.close,
                    'volume': coin_info.volume,
                    'rate':   rate_str,
                },
                'indicator': indicator,
            }

        # ── [core] MACD/OBV mode 조합 신호 (신선) ────────────────────────
        # macd_signal_mode·obv_signal_mode(off/golden/slope) 조합. 둘 다 off면
        # core 조건 없이(both_now=True) 아래 필터만으로 진입.
        if not is_dual_fresh:
            return _build_result(Action.HOLD)

        # ── [필터] 각 매수 기준을 enable_* 스위치로 개별 on/off ──────────────
        # MACD 조건 / 과매수 회피 / 상단 추격 금지 / 평균거래량
        if self.enable_macd_filter and not macd_ok:
            return _build_result(Action.HOLD)

        if self.enable_rsi_filter and is_rsi_overbought:
            return _build_result(Action.HOLD)

        if self.enable_bb_upper_filter and not is_under_bb_upper:
            return _build_result(Action.HOLD)

        if self.enable_vol_avg_filter and not is_vol_above_avg:
            return _build_result(Action.HOLD)

        # ── [유동성 하한] 20일 평균 거래량이 avg_vol_min 미만이면 매수 금지 ──
        if self.enable_avg_vol_filter and not is_avg_vol_ok:
            return _build_result(Action.HOLD)

        # ── [소진 게이트] 눌림 없이 이미 크게 오른 데다 당일도 급등 중이면 매수 금지 ──
        if self.enable_shape_exhaustion_filter and is_shape_exhausted:
            return _build_result(Action.HOLD)

        # ── [MA20 기울기 게이트] 'slope' 모드일 때만 오늘 ema20 > 전봉 ema20 요구 ──
        if self.ma20_signal_mode == 'slope' and not ma20_slope_up:
            return _build_result(Action.HOLD)

        # ── [대조군 분석 반영 게이트] ATR 변동성 하한 / 거래량 하한(필수조건 승격) ──
        if self.enable_atr_filter and not is_atr_ok:
            return _build_result(Action.HOLD)

        if self.enable_vol_limit_filter and not is_vol_limit:
            return _build_result(Action.HOLD)

        # ── [장기 추세 게이트] 저가(low) > sma120 필수조건 ──────────────────
        if self.enable_sma120_filter and not is_above_sma120:
            return _build_result(Action.HOLD)

        # ── [추세국면 게이트] 구 is_uptrend 단일 게이트 대체 ──────────────────
        # 하락국면이면 엄격(상승배열+모멘텀), 상승국면이면 느슨(단기선 위+급등)만 통과.
        if self.enable_regime_gate and not regime_gate:
            return _build_result(Action.HOLD)

        # ── [진입] 거래량 급증 동반 시 BUY_SURGE, 아니면 BUY ──────────────
        result_action = Action.BUY_SURGE if is_vol_surge else Action.BUY
        return _build_result(result_action)