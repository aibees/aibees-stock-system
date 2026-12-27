from __future__ import annotations
from decimal import Decimal
from typing import Any, Dict, List, Optional, Union

from stock_shared.vo.userCoinInfo import UserCoinInfo


def _to_plain(obj: Any) -> Any:
    """
    객체를 JSON 직렬화-friendly 한 형태(dict/list/primitive)로 변환합니다.
    - to_dict()가 있으면 사용
    - __dict__가 있으면 dict로 변환
    - list/tuple/set은 list로 변환 후 재귀
    - dict는 value를 재귀
    - 그 외는 그대로 반환 (json.dumps에서 실패하면 default=str 등으로 처리)
    """
    if obj is None:
        return None

    if hasattr(obj, "to_dict") and callable(getattr(obj, "to_dict")):
        return obj.to_dict()

    if isinstance(obj, Decimal):
        return float(obj)

    if isinstance(obj, dict):
        return {k: _to_plain(v) for k, v in obj.items()}

    if isinstance(obj, (list, tuple, set)):
        return [_to_plain(v) for v in obj]

    if hasattr(obj, "__dict__"):
        return {k: _to_plain(v) for k, v in obj.__dict__.items()}

    return obj


class UserOptionMeta:
    def __init__(self) -> None:
        self.email = ''
        self.user_name = ''
        self.user_id = ''
        self.access_key = ''
        self.secret_key = ''

        # 메신저 설정
        self.tele_bot_id          = ''
        self.tele_chat_id         = ''
        self.stock_sell_mail_flag = 'N'
        self.stock_sell_tele_flag = 'N'

        self.krw_balance = 0.0
        self.coin_amount = 0.0
        self.has_position = False
        self.avg_price = 0.0

        self.coin_list: Optional[List[UserCoinInfo]] = None

        self.time_frame = ''

        self.delay_date = 3 # 몇 일 전 데이터까지 검토해볼지
        self.cooldown_bars = 0
        self.regime_bull_only_flag = True
        self.adx_threshold = 0.0
        self.bb_width_threshold = 0.0
        self.breakout_n = 0

        self.macd_recent_day = 0
        self.bb_over_recent_day = 0
        self.vol_limit = 0
        self.vol_surge = 3.0

        self.thresholds_buy_entry = 0.0
        self.thresholds_buy_confirm = 0.0
        self.thresholds_sell_entry = 0.0
        self.thresholds_sell_confirm = 0.0

        self.ratio_trend = 0.0
        self.ratio_momentum = 0.0
        self.ratio_volatility = 0.0
        self.ratio_volume = 0.0

        # volume memory
        self.max_volume = 0.0
        self.max_volume_open = 0.0
        self.max_volume_close = 0.0

        # 포지션 상태 (매도 판별용 — 진입 시 세팅, 보유 중 매 봉 갱신)
        self.entry_price = 0.0   # 진입 평균단가
        self.entry_atr = 0.0     # 진입 시점 ATR (초기 손절/목표 고정용)
        self.peak_high = 0.0     # 진입 이후 장중 최고가 (트레일링 기준)
        self.peak_close = 0.0    # 진입 이후 종가 최고가 (꼬리 노이즈에 둔감한 트레일링 기준)
        self.bars_since_peak = 0 # 신고가(peak_high) 갱신 후 경과 봉수 (#4 동적 타임스탑용)
        self.bars_held = 0       # 보유 봉수

        self.upper_check_history = False

        # ── RecoStrategy 파라미터 (None이면 전략 클래스 기본값 사용) ────────
        self.reco_stop_loss_pct         = None
        self.reco_take_profit_pct       = None
        self.reco_max_hold_bars         = None
        self.reco_rsi_overbought        = None
        self.reco_rsi_ideal_low         = None
        self.reco_rsi_ideal_high        = None
        self.reco_vol_ma_window         = None
        self.reco_vol_ma_mult           = None
        self.reco_regime_window         = None
        self.reco_regime_threshold      = None
        self.reco_strict_need_macd_up   = None
        self.reco_loose_need_vol_surge  = None
        self.reco_surge_relax_mult      = None
        self.reco_downtrend_surge_bypass = None
        self.reco_surge_bypass_mult     = None
        self.reco_use_trailing          = None
        self.reco_trail_basis           = None
        self.reco_trail_activate_pct    = None
        self.reco_k_trail_atr           = None
        self.reco_trail_floor_pct       = None
        self.reco_trail_drawdown_pct    = None   # 고점 대비 단순 -x% 라인 (0.05=-5%). None=미사용
        self.reco_trail_giveback_pct    = None   # 평가이익 중 x% 반납 시 청산 (0.38=38%). None=미사용
        self.reco_trail_dual            = None   # 1=ATR 라인까지 포함해 먼저 닿는 쪽 0=ATR 제외
        self.reco_trail_fib_use         = None   # 피보나치 되돌림 트레일 사용 여부 (1/0)
        self.reco_trail_fib_level       = None   # 되돌림 비율: 0.382 | 0.5 | 0.618
        self.reco_trail_step_use        = None   # 계단식 익절 사용 여부 (1/0). 켜면 익절·다른 트레일 라인을 대신한다
        self.reco_trail_step_start_pct  = None   # 첫 계단 수익률 (0.10=+10%)
        self.reco_trail_step_pct        = None   # 계단 간격 (0.05=5%)
        self.reco_trail_step_max_pct    = None   # 도달 즉시 전량 매도하는 마지막 계단 (0.50=+50%)
        self.reco_time_stop_extend      = None
        self.reco_time_stop_band        = None
        self.reco_time_stop_grace       = None
        self.reco_max_hold_bars_hard    = None

        # ── RecoStrategy 매수 필터 on/off 스위치 (None이면 기본값 True 사용) ──
        self.reco_enable_macd_filter      = None
        self.reco_enable_rsi_filter       = None
        self.reco_enable_bb_upper_filter  = None
        self.reco_enable_vol_avg_filter   = None
        self.reco_enable_regime_gate      = None
        self.reco_enable_shape_exhaustion_filter = None  # 2026-09 세션 리서치. None이면 기본값 True
        self.reco_enable_avg_vol_filter   = None  # None이면 기본값 True
        self.reco_avg_vol_min             = None  # None이면 기본값 500,000
        self.reco_enable_sma120_filter    = None  # 2026-09 세션, 저가>sma120 필수조건. None이면 기본값 True

        # ── core 진입 신호 mode (None이면 기본값 'golden' 사용) ──
        # 'off'(사용안함) / 'golden'(골든크로스 여부) / 'slope'(기울기 상승여부)
        self.reco_macd_signal_mode        = None
        self.reco_obv_signal_mode         = None
        self.reco_ma20_signal_mode        = None

        # ── worker 매수타겟 정렬 순서 (None이면 "score:desc,rank_no:asc") ──
        # "필드[:방향],..." 형식. 앞 키 동률일 때만 다음 키로 tie-break.
        #   예) "score:desc,volume:desc,rate:desc"
        # 허용 필드는 trade_worker/repository.py 의 _ORDER_FIELDS 참조.
        # ※ 전략 판정이 아니라 '후보 중 무엇을 먼저 살지'를 정한다.
        #   BuyExecutor 는 이 순서의 첫 종목을 사므로 1순위 = 매수 종목.
        self.reco_buy_order               = None

        # ── worker 정규장 매수 시가갭 차단 기준 (None이면 0.02 = 2%) ──
        # |시가 − 전일종가| ÷ 전일종가 > 이 값이면 그 후보를 건너뛴다. 유저별 개인화.
        self.reco_gap_block_pct           = None

        # ── worker 실시간 매수 (1=사용, None/0=미사용) ──
        # 정규장 중 계좌 보유가 0종목이 되면 가장 최신 매수타겟으로 매수 라운드를 다시 연다.
        self.reco_realtime_buy            = None

        # ── worker 분산매수 칸 수 (None/1 = 1포지션) ──
        # 2 이상이면 계좌 보유 종목 수가 이 값보다 적을 때 빈 칸 수만큼 매수타겟 위에서부터 산다.
        # 칸당 금액 = min(예수금, 평가 총자산 ÷ N). docs_slot_buy_spec.md 참고.
        self.reco_max_slots               = None

        # ── EtfSwitchStrategy 파라미터 (None이면 전략 클래스 기본값 사용) ────────
        # ETF_SWITCH: KODEX 코스피100 / 인버스를 **각각 독립적으로** 매매. 30분봉 기준.
        #   진입 = MACD↑ · OBV↑ · MA20↑ · RSI<x  가 confirm_bars 봉 연속
        #   청산 = 가격라인(손절/익절/트레일링) 또는 모멘텀이탈(MACD↓·OBV↓·RSI↓)
        self.etf_switch_long_code              = None   # 정방향 ETF (기본 237350)
        self.etf_switch_short_code             = None   # 인버스 ETF (기본 114800)
        # 진입
        self.etf_switch_confirm_bars           = None   # 연속확인 봉수 (기본 3)
        self.etf_switch_rsi_overbought         = None   # 진입차단 RSI (기본 70)
        self.etf_switch_enable_macd_up         = None
        self.etf_switch_enable_obv_up          = None
        self.etf_switch_enable_ma20_up         = None
        self.etf_switch_enable_rsi_filter      = None
        # 청산 — 모멘텀 이탈
        self.etf_switch_exit_on_reverse        = None   # 사용 여부 (기본 1)
        self.etf_switch_exit_macd_down         = None
        self.etf_switch_exit_obv_down          = None
        self.etf_switch_exit_rsi_down          = None
        # 청산 — 가격 라인 (30분봉 스케일. 일봉용 -5% 는 거의 안 걸린다)
        self.etf_switch_stop_loss_pct          = None   # 기본 0.02 (-2%)
        self.etf_switch_take_profit_pct        = None   # 기본 미사용
        self.etf_switch_use_trailing           = None   # 기본 0
        self.etf_switch_trail_activate_pct     = None
        self.etf_switch_trail_drawdown_pct     = None

    def to_dict(self) -> Dict[str, Any]:
        return {k: _to_plain(v) for k, v in self.__dict__.items()}
