"""
운용 상태(run_state) 계산 단위 검증 — DB 불필요.

실행
    cd py-project/py-secret-api
    PYTHONPATH=. python -m app.test.test_run_state_unit
"""
from stock_shared.trade_mode import resolve_run_state

CASES = [
    # active_mode, enabled_flag, 보유여부, 기대값
    ('RECO', 'Y', False, 'ARMED'),
    ('RECO', 'Y', True, 'HOLDING'),
    ('HALT', 'Y', False, 'IDLE'),
    ('HALT', 'Y', True, 'HOLDING'),
    ('M0', 'Y', False, 'IDLE'),
    ('RECO', 'N', False, 'IDLE'),
    (None, 'N', False, 'IDLE'),
]

if __name__ == '__main__':
    for mode, flag, held, expected in CASES:
        actual = resolve_run_state(mode, flag, held)
        assert actual == expected, f'{mode}/{flag}/{held}: {actual} != {expected}'
    print(f'OK {len(CASES)}건')
