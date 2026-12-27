"""
router_chart_ox.py — 차트 O/X 문제. **비밀상회 전용**. url_prefix /api/v1/chart-ox

종목명을 가린 최근 120일 일봉을 보고 '20일 정도 지켜볼 만한 모양'인지 고른다. 표: sql/stock/015_chart_ox.sql
    GET  /            내가 답한 문제 목록과 결과(최근 것부터)
    GET  /next?skip=  아직 답하지 않은 문제 하나를 무작위로. 없으면 null. 개수 제한은 없다 — 문제는 배치 ChartOxTrainJob 이 채운다
    GET  /<id>        차트. 답하기 전에는 0~1000 으로 바꾼 값 120봉만, 답한 뒤에는 실제 가격 140봉 + 결과
    PUT  /<id>        body {answer: O|X|?} — 처음 고른 답(first_answer)은 바꾸지 않는다. 응답은 GET /<id> 와 같다
    GET  /model       배운 모델의 요약(여러 사람 답을 함께 배운다)(없으면 null). 학습은 배치 ChartOxTrainJob
    PUT  /<id>/note   body {note?, after_note?} — 답한 문제에만 적는다

⚠ 답하기 전 응답에는 종목코드·종목명·날짜·실제 가격·이후 시세·AI 판단을 넣지 않는다(개발자도구로 답을 볼 수 없게).
"""
import json
import logging

from flask import Blueprint, request, g
from sqlalchemy import text

from stock_shared.ml import chart_ox
from web_shared.auth.decorators import require_auth
from web_shared.http.response import ApiResponse

chart_ox_bp = Blueprint("chart_ox", __name__)

ANSWERS = ('O', 'X', '?')
BARS, AFTER, LEAD = chart_ox.BARS, chart_ox.AFTER, chart_ox.LEAD
NOTE_MAX = 1000
MINE_MIN = 30          # 내 답이 이만큼 배워졌을 때부터 '나와 같은 답' 비율을 보여 준다


def _avg(closes: list, k: int) -> list:
    return [None if i < k - 1 else sum(closes[i - k + 1:i + 1]) / k for i in range(len(closes))]


def _band(closes: list, k: int = 20) -> tuple[list, list]:
    up, lo = [], []
    for i, m in enumerate(_avg(closes, k)):
        if m is None:
            up.append(None); lo.append(None)
            continue
        sd = (sum((c - m) ** 2 for c in closes[i - k + 1:i + 1]) / k) ** 0.5
        up.append(m + 2 * sd); lo.append(m - 2 * sd)
    return up, lo


def build_chart(before: list, after: list) -> dict:
    """before: 기준일까지의 일봉(오름차순, 앞쪽 LEAD 봉은 이동평균 계산용), after: 이후 봉.
    after 가 비면(답하기 전) 화면에 보이는 고가·저가 범위를 0~1000 으로 바꿔 실제 가격을 숨긴다."""
    bars = before + after
    closes = [float(b['close_price']) for b in bars]
    up, lo = _band(closes)
    cols = {'o': [float(b['open_price']) for b in bars], 'h': [float(b['high_price']) for b in bars],
            'l': [float(b['low_price']) for b in bars], 'c': closes,
            'ma20': _avg(closes, 20), 'ma60': _avg(closes, 60), 'bbu': up, 'bbl': lo}
    cut = max(0, len(before) - BARS)
    cols = {k: v[cut:] for k, v in cols.items()}
    vol = [float(b['volume'] or 0) for b in bars][cut:]
    if not after:
        hi, low = max(cols['h']), min(cols['l'])
        span = (hi - low) or 1.0
        cols = {k: [None if x is None else round((x - low) / span * 1000, 1) for x in v] for k, v in cols.items()}
        top = max(vol) or 1.0
        vol = [round(x / top * 1000) for x in vol]
    else:
        cols = {k: [None if x is None else round(x, 1) for x in v] for k, v in cols.items()}
    return {**cols, 'v': vol, 'bars': len(before) - cut}


def _question(qid: int):
    return g.db.execute(text("""
        SELECT q.question_id, q.stock_code, q.stock_name, q.base_date,
               CASE WHEN a.ai_answer IS NULL THEN q.ai_answer ELSE a.ai_answer END AS ai_answer,
               CASE WHEN a.ai_answer IS NULL THEN q.ai_good ELSE a.ai_good END AS ai_good,
               CASE WHEN a.ai_answer IS NULL THEN q.ai_bad ELSE a.ai_bad END AS ai_bad,
               a.first_answer, a.answer, a.note, a.after_note
          FROM chart_ox_question q
          LEFT JOIN chart_ox_answer a ON a.question_id = q.question_id AND a.user_id = :u
         WHERE q.question_id = :q AND q.enabled_flag = 'Y'"""), {'u': g.current_user_id, 'q': qid}).mappings().first()


def _bars(code: str, base, after: bool) -> list:
    cond, order, n = ('> :d', 'ASC', AFTER) if after else ('<= :d', 'DESC', BARS + LEAD)
    rows = g.db.execute(text(f"""
        SELECT trade_date, open_price, high_price, low_price, close_price, volume FROM stock_ohlcv_daily
         WHERE stock_code = :c AND trade_date {cond} ORDER BY trade_date {order} LIMIT {n}"""),
        {'c': code, 'd': base}).mappings().all()
    return [dict(r) for r in (rows if after else reversed(rows))]


def _view(q) -> dict:
    out = {'id': q['question_id'], 'answer': q['answer']}
    before = _bars(q['stock_code'], q['base_date'], False)
    if len(before) < BARS:
        raise ValueError('차트 데이터가 부족합니다.')
    if not q['answer']:
        return {**out, 'chart': build_chart(before, [])}
    after = _bars(q['stock_code'], q['base_date'], True)
    if len(after) < AFTER:
        raise ValueError('이후 시세가 부족합니다.')
    dates = [str(b['trade_date'])[:10] for b in before[-BARS:] + after]
    return {**out, 'first_answer': q['first_answer'], 'note': q['note'] or '', 'after_note': q['after_note'] or '',
            'stock_code': q['stock_code'], 'stock_name': q['stock_name'], 'base_date': str(q['base_date'])[:10],
            'ai': {'answer': q['ai_answer'], 'good': q['ai_good'] or '', 'bad': q['ai_bad'] or ''},
            'result': chart_ox.outcome(after), 'chart': {**build_chart(before, after), 'd': dates}}


def _model_judge(q) -> dict:
    """답하는 순간 학습 모델의 판단. 이 답을 배우기 전 값이라 AI 가 얼마나 맞히는지 정직하게 남는다. 실패해도 답 저장은 막지 않는다."""
    try:
        m = g.db.execute(text("SELECT model_json FROM chart_ox_model ORDER BY model_id DESC LIMIT 1")).mappings().first()
        x = chart_ox.features(_bars(q['stock_code'], q['base_date'], False)) if m else None
        return chart_ox.judge(json.loads(m['model_json']), x) if x else {}
    except Exception as e:  # noqa: BLE001
        logging.error(f"[chart-ox] 모델 판단 실패: {e}")
        return {}


def _fail(e: Exception, message: str):
    g.db.rollback()
    logging.error(f"[chart-ox] {e}")
    return ApiResponse.error(message)


@chart_ox_bp.route('', methods=['GET'])
@require_auth
def get_list():
    try:
        rows = g.db.execute(text("""
            SELECT q.question_id, q.stock_name, q.base_date, COALESCE(a.ai_answer, q.ai_answer) AS ai_answer, q.result_type, q.result_day, q.result_pct,
                   a.first_answer, a.answer, a.note, a.after_note
              FROM chart_ox_question q
              JOIN chart_ox_answer a ON a.question_id = q.question_id AND a.user_id = :u
             WHERE q.enabled_flag = 'Y' ORDER BY a.answered_at DESC, q.question_id DESC"""), {'u': g.current_user_id}).mappings().all()
        items = [{'id': r['question_id'], 'answer': r['answer'], 'first_answer': r['first_answer'], 'stock_name': r['stock_name'],
                  'base_date': str(r['base_date'])[:10], 'ai_answer': r['ai_answer'], 'has_note': bool(r['note'] or r['after_note']),
                  'result': {'type': r['result_type'], 'day': r['result_day'], 'pct': float(r['result_pct'])}} for r in rows]
        return ApiResponse.success(items)
    except Exception as e:  # noqa: BLE001
        return _fail(e, '문제를 불러오지 못했어요.')


@chart_ox_bp.route('/next', methods=['GET'])
@require_auth
def get_next():
    try:
        r = g.db.execute(text("""
            SELECT q.question_id FROM chart_ox_question q
              LEFT JOIN chart_ox_answer a ON a.question_id = q.question_id AND a.user_id = :u
             WHERE q.enabled_flag = 'Y' AND a.question_id IS NULL AND q.question_id <> :s ORDER BY RAND() LIMIT 1"""),
            {'u': g.current_user_id, 's': request.args.get('skip', 0, type=int)}).mappings().first()
        return ApiResponse.success(_view(_question(r['question_id'])) if r else None)
    except Exception as e:  # noqa: BLE001
        return _fail(e, '차트를 불러오지 못했어요.')


@chart_ox_bp.route('/model', methods=['GET'])
@require_auth
def get_model():
    try:
        m = g.db.execute(text("""
            SELECT n_o, n_x, match_rate, base_rate, match_by_user, lessons, trained_at FROM chart_ox_model
             ORDER BY model_id DESC LIMIT 1""")).mappings().first()
        # 내 답이 충분히 들어간 모델이면 나와 얼마나 같은지, 아니면 전체 점수
        mine = json.loads(m['match_by_user']).get(str(g.current_user_id)) if m else None
        mine = mine if mine and mine[0] >= MINE_MIN else None
        return ApiResponse.success({'count': m['n_o'] + m['n_x'], 'mine': bool(mine),
                                    'match': mine[1] if mine else float(m['match_rate']), 'base': mine[2] if mine else float(m['base_rate']),
                                    'lessons': m['lessons'], 'trained_at': str(m['trained_at'])[:16]} if m else None)
    except Exception as e:  # noqa: BLE001
        return _fail(e, '학습 결과를 불러오지 못했어요.')


@chart_ox_bp.route('/<int:qid>', methods=['GET'])
@require_auth
def get_question(qid):
    try:
        q = _question(qid)
        return ApiResponse.success(_view(q)) if q else ApiResponse.error('없는 문제입니다.', status=404)
    except Exception as e:  # noqa: BLE001
        return _fail(e, '차트를 불러오지 못했어요.')


@chart_ox_bp.route('/<int:qid>', methods=['PUT'])
@require_auth
def put_answer(qid):
    answer = (request.get_json(silent=True) or {}).get('answer')
    if answer not in ANSWERS:
        return ApiResponse.error('답은 O, X, ? 중 하나여야 합니다.', status=400)
    try:
        q = _question(qid)
        if not q:
            return ApiResponse.error('없는 문제입니다.', status=404)
        ai = {} if q['answer'] else _model_judge(q)      # 다시 고를 때는 처음 판단을 그대로 둔다
        g.db.execute(text("""
            INSERT INTO chart_ox_answer (user_id, question_id, first_answer, answer, ai_answer, ai_good, ai_bad, answered_at, answer_changed_at, updated_at)
            VALUES (:u, :q, :a, :a, :ai, :good, :bad, NOW(), NOW(), NOW())
            ON DUPLICATE KEY UPDATE answer_changed_at = IF(answer = :a, answer_changed_at, NOW()), answer = :a, updated_at = NOW()"""), {'u': g.current_user_id, 'q': qid, 'a': answer,
                                                                                    'ai': ai.get('answer'), 'good': ai.get('good'), 'bad': ai.get('bad')})
        g.db.commit()
        return ApiResponse.success(_view(_question(qid)))
    except Exception as e:  # noqa: BLE001
        return _fail(e, '답을 저장하지 못했어요.')


@chart_ox_bp.route('/<int:qid>/note', methods=['PUT'])
@require_auth
def put_note(qid):
    body = request.get_json(silent=True) or {}
    vals = {k: body[k].strip()[:NOTE_MAX] for k in ('note', 'after_note') if isinstance(body.get(k), str)}
    if not vals:
        return ApiResponse.error('저장할 의견이 없습니다.', status=400)
    try:
        q = _question(qid)
        if not q or not q['answer']:
            return ApiResponse.error('답을 고른 뒤에 적을 수 있어요.', status=400)
        g.db.execute(text(f"UPDATE chart_ox_answer SET {', '.join(f'{k} = :{k}' for k in vals)}, updated_at = NOW() "
                          "WHERE user_id = :u AND question_id = :q"), {**vals, 'u': g.current_user_id, 'q': qid})
        g.db.commit()
        return ApiResponse.success(vals)
    except Exception as e:  # noqa: BLE001
        return _fail(e, '의견을 저장하지 못했어요.')
