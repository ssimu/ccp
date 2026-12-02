"""메뉴 추천 — 남은 양이 바닥난 칸이 있는 계정은 리셋이 가까워도 추천하지 않는다(합성 계정만)."""
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def row(w, wm, s, sm, mp=None):
    # 숫자는 '쓴 양'(%) — 화면은 100-값(남은 양)으로 그린다. s=None 은 세션 미보고.
    model = ('Fable', str(mp)) if mp is not None else ('', '')
    return [str(w), str(wm), '' if s is None else str(s), '' if sm is None else str(sm),
            model[0], model[1], 'ok', '', '', '10080', '300', '']


def render(tmp_path, accounts):
    for i, (_, raw) in enumerate(accounts):
        (tmp_path / str(i)).write_text('\t'.join(raw))
    env = dict(os.environ, HOME=str(tmp_path), CCP_CONFIG_DIR=str(tmp_path), CCP_LANG='ko')
    out = subprocess.run([sys.executable, str(ROOT / 'ccp_render.py'), str(tmp_path), '-', '', *[s for s, _ in accounts]],
                         env=env, text=True, capture_output=True, check=True).stdout
    meta = dict(l.split('\t') for l in (tmp_path / '_meta').read_text().splitlines() if l.startswith('rec'))
    return int(meta['rec']), out


def test_리셋이_가까워도_Fable_10퍼센트_남은_계정은_추천하지_않는다(tmp_path):
    # 2026-11-18 실제 사례(이름만 가짜): 주간 22%·세션 미보고·Fable 10% 남은 계정이 리셋이 가장 가깝다는 이유로 추천됐다.
    rec, out = render(tmp_path, [
        ('claude:alpha', row(78, 3 * 60, None, None, 90)),      # 남음 22/–/10, 3시간 뒤 리셋
        ('claude:beta', row(16, 4 * 1440, 4, 200, 27)),         # 남음 84/96/73
        ('claude:gamma', row(3, 5 * 1440, 6, 250, 2)),          # 남음 97/94/98
    ])
    assert rec in (1, 2)
    alpha = next(l for l in out.splitlines() if 'alpha' in l)
    assert '← 추천' not in alpha and '15% 이하라 추천 안 함' in alpha     # 왜 빠졌는지가 그 줄에 보인다


def test_쓸_수_있는_양이_큰_쪽을_먼저(tmp_path):
    # 리셋 시각이 같으면 min(주간, 세션, Fable) 이 큰 계정 — 주간은 넉넉해도 세션이 빠듯하면 뒤로.
    rec, _ = render(tmp_path, [
        ('claude:alpha', row(10, 2 * 1440, 80, 100, 10)),       # 쓸 수 있는 양 20
        ('claude:beta', row(40, 2 * 1440, 10, 100, 40)),        # 쓸 수 있는 양 60
    ])
    assert rec == 1


def test_세션_미보고는_제한_없음으로_본다(tmp_path):
    rec, _ = render(tmp_path, [
        ('claude:alpha', row(50, 2 * 1440, 50, 100, 50)),       # 50
        ('claude:beta', row(30, 2 * 1440, None, None, 30)),     # 세션 없음 → 70
    ])
    assert rec == 1


def test_모두_15퍼센트_이하면_추천_없음과_이유(tmp_path):
    rec, out = render(tmp_path, [
        ('claude:alpha', row(78, 3 * 60, None, None, 90)),      # Fable 10%
        ('claude:beta', row(20, 4 * 1440, 88, 100, 30)),        # 세션 12%
    ])
    assert rec == -1
    reason = [l for l in out.splitlines() if '⚠' in l]
    assert len(reason) == 1 and '15%' in reason[0]


def test_codex_도_같은_원칙(tmp_path):
    rec, _ = render(tmp_path, [
        ('codex:alpha', row(90, 60, None, None)),     # 주간 10% 남음, 1시간 뒤 리셋
        ('codex:beta', row(40, 5 * 1440, None, None)),
    ])
    assert rec == 1
