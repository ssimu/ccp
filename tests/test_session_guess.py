"""세션 칸이 빈칸(API 미보고)인 계정은 화면에서만 '0% 추정'으로 보인다 — 저장값과 고르기 판단은 그대로(합성 계정만)."""
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import ccp_i18n
import ccp_usage

GUESS = '리셋됨 · 추정'


def row(w, wm, s, sm, state='ok', note=''):
    return [str(w), str(wm), '' if s is None else str(s), '' if sm is None else str(sm),
            '', '', state, '', '', '10080', '300', note]


EMPTY = lambda state, note='': [''] * 6 + [state] + [''] * 4 + [note]


def render(tmp_path, accounts, view='graph', lang='ko'):
    for i, (_, raw) in enumerate(accounts):
        (tmp_path / str(i)).write_text('\t'.join(raw))
    (tmp_path / 'view').write_text(view)
    # 한도별 칸(주간·5시간·모델)은 'd'(자세히) 화면에 있다 — 기본 화면은 계정마다 숫자 하나(test_render_simple.py)
    env = dict(os.environ, HOME=str(tmp_path), CCP_CONFIG_DIR=str(tmp_path), CCP_LANG=lang, CCP_RENDER_VIEW='detail')
    out = subprocess.run([sys.executable, str(ROOT / 'ccp_render.py'), str(tmp_path), '-', '', *[s for s, _ in accounts]],
                         env=env, text=True, capture_output=True, check=True).stdout
    return out, (tmp_path / '_meta').read_text()


def plain(s):
    return re.sub(r"\033\[[0-9;]*m", "", s)


def dw(s):
    import unicodedata
    return sum(2 if unicodedata.east_asian_width(c) in 'WF' else 1 for c in s)


def line(out, name):
    return [l for l in out.splitlines() if name in l][-1]   # 타임라인 줄 다음에 오는 계정 줄


@pytest.mark.parametrize('view', ['graph', 'table'])
def test_빈칸은_남음_100퍼센트와_추정_글로_보인다(tmp_path, view):
    out, _ = render(tmp_path, [('claude:alpha', row(40, 3000, None, None))], view)
    l = line(out, 'alpha')
    assert GUESS in l and l.count('100%') == 1
    assert '미보고' not in out and '새 창' not in out


@pytest.mark.parametrize('view', ['graph', 'table'])
def test_API가_준_0은_추정_표시_없이_새_창(tmp_path, view):
    out, _ = render(tmp_path, [('claude:alpha', row(40, 3000, 0, None))], view)
    l = line(out, 'alpha')
    assert '100%' in l and '새 창' in l and '추정' not in out


@pytest.mark.parametrize('view', ['graph', 'table'])
def test_값이_있는_줄은_그대로(tmp_path, view):
    out, _ = render(tmp_path, [('claude:alpha', row(40, 3000, 12, 200))], view)
    l = line(out, 'alpha')
    assert ' 88%' in l and '추정' not in out and '~' not in l


@pytest.mark.parametrize('view', ['graph', 'table'])
def test_nologin_fail_줄은_그대로(tmp_path, view):
    out, _ = render(tmp_path, [('claude:alpha', EMPTY('nologin')), ('claude:beta', EMPTY('fail')),
                               ('claude:gamma', row(40, 3000, 12, 200))], view)
    assert '추정' not in out
    assert '미로그인' in line(out, 'alpha') and '%' not in line(out, 'alpha')
    assert '조회 실패' in line(out, 'beta') and '%' not in line(out, 'beta')


def test_codex_줄도_세션이_비면_추정이다(tmp_path):
    # codex 에도 5시간 한도가 있다(2026-12-02 리뷰) — 빈칸은 '한도 없음'(확정)이 아니라 미보고(추정)
    # 표(table)에는 5시간 칸이 있어 '추정'으로 보인다. 그래프(graph)의 codex 줄은 주간 막대만 그린다(5시간 칸 없음).
    out, _ = render(tmp_path, [('codex:alpha', row(40, 3000, None, None))], 'table')
    assert '추정' in out


def render_tty(tmp_path, accounts, view, lang, cols, rows=60):
    """진짜 터미널(pty)에 폭을 지정해 그린다 — 파이프로는 폭이 무한대라 줄 자르기가 돌지 않는다."""
    import fcntl, pty, struct, termios
    for i, (_, raw) in enumerate(accounts):
        (tmp_path / str(i)).write_text('\t'.join(raw))
    (tmp_path / 'view').write_text(view)
    env = dict(os.environ, HOME=str(tmp_path), CCP_CONFIG_DIR=str(tmp_path), CCP_LANG=lang, TERM='xterm-256color', CCP_RENDER_VIEW='detail')
    env.pop('COLUMNS', None); env.pop('LINES', None)      # 있으면 터미널 크기보다 먼저 읽힌다
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', rows, cols, 0, 0))
    proc = subprocess.Popen([sys.executable, str(ROOT / 'ccp_render.py'), str(tmp_path), '-', '', *[s for s, _ in accounts]],
                            env=env, stdin=subprocess.DEVNULL, stdout=slave, stderr=subprocess.PIPE)
    os.close(slave)
    buf = b''
    while True:
        try: chunk = os.read(master, 65536)
        except OSError: break                              # 리눅스는 상대가 닫히면 EIO
        if not chunk: break
        buf += chunk
    os.close(master)
    assert proc.wait() == 0, proc.stderr.read().decode()
    return [plain(l) for l in buf.decode().replace('\r', '').split('\n')]


EST = {'ko': '추정', 'en': r'est(\.|imated)', 'ja': '推定', 'zh': '估算'}     # 어느 길이의 문구에도 들어 있는 '추정' 글(정규식)
WIDTHS = (60, 72, 79, 80, 81, 90, 100, 110, 115, 116, 119, 120, 140, 160, 200)


def test_문구_후보는_모두_추정_글을_담고_점점_짧아진다():
    for lang in ccp_i18n.LANGS:
        full, short, tiny = (ccp_i18n.t(k, lang) for k in ('sess_guess_full', 'sess_guess_short', 'sess_guess_tiny'))
        assert all(re.search(EST[lang], c) for c in (full, short, tiny))
        assert dw(tiny) <= dw(short) <= dw(full)


def test_넓은_칸에는_긴_표기(tmp_path):
    out, _ = render(tmp_path, [('claude:alpha', row(40, 3000, None, None))], lang='en')
    assert 'reset · estimated' in line(out, 'alpha')


@pytest.mark.parametrize('lang', ccp_i18n.LANGS)
@pytest.mark.parametrize('view', ['table', 'graph'])
def test_좁은_화면에서도_추정_글이_잘리지_않는다(tmp_path, view, lang):
    # 2026-11-24 리뷰: 80열·table·ja 에서 'セッション 100% リセット済…' — 칸 폭(31)으로 문구를 골라 줄 자르기에 '推定'이 잘렸다.
    for cols in WIDTHS:
        lines = render_tty(tmp_path, [('claude:alpha', row(40, 3000, None, None))], view, lang, cols)
        where = f'{lang} {view} {cols}열'
        sess = [l for l in lines if ' 60%' in l and '100%' in l]     # 주간 남음 60% · 세션 남음 100%(추정)이 같이 있는 계정 줄
        assert len(sess) == 1 and re.search(EST[lang], sess[0]), where + ': ' + repr(sess)
        assert dw(sess[0]) <= cols - 1, where                        # 줄바꿈되면 화살표 재그리기가 어긋난다


def test_좁은_화면_재현_사례(tmp_path):
    lines = render_tty(tmp_path, [('claude:alpha', row(40, 3000, None, None))], 'table', 'ja', 80)
    l = [l for l in lines if ' 60%' in l and '100%' in l][0]
    assert 'セッション 100% 推定' in l and 'リセット済…' not in l


def test_표시가_추천_판단에_새지_않는다(tmp_path):
    # 빈칸 계정이 섞인 메뉴의 그룹·추천(_meta)은 표시 변경 전과 같아야 한다: 빈칸은 '제한 없음'으로 견준다.
    accounts = [('claude:alpha', row(60, 3000, None, None)),     # 남음 40 / 빈칸
                ('claude:beta', row(30, 3000, 95, 100)),         # 남음 70 / 5 → 세션이 빠듯해 뒤로
                ('claude:gamma', row(30, 3000, None, None))]     # 남음 70 / 빈칸 → 추천
    _, meta = render(tmp_path, accounts)
    assert meta == '2\t0\n0\t0\n1\t0\nrec\t2\n'
    # 빈칸 줄은 낡음(stale)으로 바뀌지 않는다 — 낡음은 정렬에서 뒤로 밀린다.
    assert ccp_usage.normalize(row(60, 3000, None, None))[6] == 'ok'
    assert ccp_usage.normalize(row(60, 3000, None, None))[2] == ''


def test_fleet_pick_은_빈칸을_그대로_본다():
    path = str(ROOT / 'fleet' / 'fleet-pick')
    spec = importlib.util.spec_from_loader('fleet_pick_guess', importlib.machinery.SourceFileLoader('fleet_pick_guess', path))
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    best, rows = mod.choose([{'profile': 'alpha', 'weekly': '40', 'session': '', 'state': 'ok'},
                             {'profile': 'beta', 'weekly': '50', 'session': '0', 'state': 'ok'}], [], 95)
    assert best['profile'] == 'alpha' and rows[0]['session'] == '' and rows[0]['skip'] == ''


# ── 상태줄 ──────────────────────────────────────────────────────────────────
NOW = time.time()
WEEK = {"used_percentage": 38, "resets_at": NOW + 2 * 86400}


def statusline(tmp_path, limits, conf='', lang='ko'):
    (tmp_path / 'statusline.conf').write_text('model_quota_bg = no\nsegments = quota\n' + conf)
    env = dict(os.environ, CCP_CONFIG_DIR=str(tmp_path), CCP_LANG=lang, CLAUDE_CONFIG_DIR='/nonexistent', HOME=str(tmp_path))
    payload = json.dumps({"rate_limits": limits} if limits is not None else {})
    return subprocess.run([sys.executable, str(ROOT / 'ccp_statusline.py')], input=payload, env=env,
                          text=True, capture_output=True, check=True).stdout


def test_상태줄_빈칸은_0퍼센트_추정으로_흐리게(tmp_path):
    # five_hour 키는 왔는데 값이 빈 경우만 '모름 → 추정'이다. 키 자체가 없으면 '5h 없음'(test_usage_accuracy.py, 2026-11-27).
    blank = {"seven_day": WEEK, "five_hour": {}}
    out = statusline(tmp_path, blank)
    seg = out.split('  ')[-1]
    assert plain(seg) == '5h ░░░░░░ 0% · 리셋됨·추정'
    assert seg.startswith('\033[2m') and seg.count('\033[') == 2      # 조각 전체가 흐림 한 색
    assert '100% · ' in plain(statusline(tmp_path, blank, 'percent = left\n'))
    assert 'reset · est.' in statusline(tmp_path, blank, lang='en')


def test_상태줄_API가_준_0은_추정_표시_없음(tmp_path):
    out = plain(statusline(tmp_path, {"seven_day": WEEK, "five_hour": {"used_percentage": 0, "resets_at": None}}))
    assert out.endswith('5h ░░░░░░ 0%') and '추정' not in out


def test_상태줄_값이_있으면_그대로(tmp_path):
    out = plain(statusline(tmp_path, {"seven_day": WEEK, "five_hour": {"used_percentage": 12, "resets_at": NOW + 6000}}))
    assert out.endswith('12%') and '추정' not in out


def test_상태줄_한도가_아예_없으면_안내_그대로(tmp_path):
    for limits in (None, {}):
        out = plain(statusline(tmp_path, limits))
        assert '추정' not in out and '5h' not in out and out == ccp_i18n.t('sl_no_limits', 'ko')
