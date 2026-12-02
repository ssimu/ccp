"""기본 화면(계정마다 숫자 하나 + 이유 한 마디)·같은 계정 합치기·d/t/x 키 — 합성 계정만 쓴다."""
import base64
import datetime as dt
import json
import os
import pty
import re
import select
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import ccp_codex  # noqa: E402
import ccp_usage  # noqa: E402

ANSI = re.compile(r'\033\[[0-9;?]*[A-Za-z]')


def stamp(mins):
    return (dt.datetime.now() + dt.timedelta(minutes=mins)).strftime('%m/%d %H:%M')


def row(w, wm, s=None, sm=None, mp=None, st='ok', note=''):
    # 숫자는 '쓴 양'(%). 화면은 남은 양(100-값). s=None 은 세션 미보고(codex 는 주간만).
    return [str(w), str(wm), '' if s is None else str(s), '' if sm is None else str(sm),
            'Fable' if mp is not None else '', '' if mp is None else str(mp), st,
            stamp(wm), stamp(sm) if sm else '', '10080', '300', note]


def setup(tmp_path, accounts, ids=None):
    for i, (_, raw) in enumerate(accounts):
        (tmp_path / str(i)).write_text('\t'.join(raw))
    for i, ident in (ids or {}).items():
        (tmp_path / f'{i}.id').write_text(ident + '\n')
    return [s for s, _ in accounts]


def render(tmp_path, accounts, ids=None, view=None, mode='num', lang='ko', cur=''):
    specs = setup(tmp_path, accounts, ids)
    env = dict(os.environ, HOME=str(tmp_path), CCP_CONFIG_DIR=str(tmp_path), CCP_LANG=lang)
    env.pop('CCP_RENDER_VIEW', None)
    if view:
        env['CCP_RENDER_VIEW'] = view
    out = subprocess.run([sys.executable, str(ROOT / 'ccp_render.py'), str(tmp_path), mode, cur, *specs],
                         env=env, text=True, capture_output=True, check=True).stdout
    meta = dict(l.split('\t', 1) for l in (tmp_path / '_meta').read_text().splitlines() if l.startswith('rec'))
    return int(meta['rec']), out


def line_of(out, name):
    return next(l for l in out.splitlines() if re.search(rf'\) {re.escape(name)}\b', l))


# ── 숫자 하나 = 세 한도 중 가장 적게 남은 것 ────────────────────────────────

def test_큰_숫자는_세_한도의_최소이고_막는_한도에만_화살표(tmp_path):
    _, out = render(tmp_path, [
        ('claude:alpha', row(38, 5000, 20, 100, 57)),     # 남음 62 / 80 / 43 → 43, Fable
        ('claude:beta', row(4, 7000, 10, 200, 6)),        # 남음 96 / 90 / 94 → 90, 5시간
        ('claude:gamma', row(30, 6000, 5, 200, 10)),      # 남음 70 / 95 / 90 → 70, 주간
    ])
    a, b, g = line_of(out, 'alpha'), line_of(out, 'beta'), line_of(out, 'gamma')
    # 큰 숫자 하나(%) + 한도 셋의 남은 양(주간 · 5시간 · Fable). 막는 한도 숫자 뒤에만 ◀
    assert re.search(r' 43% .* 62% .* 80% .* 43%◀', a), a
    assert re.search(r' 90% .* 96% .* 90%◀.* 94% ', b), b
    assert re.search(r' 70% .* 70%◀.* 95% .* 90% ', g), g
    for l in (a, b, g):
        assert l.count('◀') == 1 and len(re.findall(r'\d+%', l)) == 4 and '✕' not in l   # 큰 숫자 + 한도 셋


def test_리셋은_24시간_안이면_N시간_뒤_넘으면_요일_시각(tmp_path):
    _, out = render(tmp_path, [
        ('claude:near', row(50, 4 * 60 + 10, 10, 100, 10)),     # 주간이 막음, 4시간 뒤
        ('claude:far', row(50, 3 * 1440, 10, 100, 10)),         # 주간이 막음, 3일 뒤
        ('claude:sess', row(5, 3 * 1440, 60, 90, 5)),           # 5시간이 막음, 2시간 뒤 '풀림'
    ])
    assert line_of(out, 'near').rstrip().endswith('↻4시간')
    far = dt.datetime.now() + dt.timedelta(minutes=3 * 1440)
    wd = '월화수목금토일'[far.weekday()]
    assert re.search(rf'{wd} \d\d:\d\d$', line_of(out, 'far').rstrip())
    assert line_of(out, 'sess').rstrip().endswith('↻2시간')               # 막는 한도(5시간)의 것
    assert '·' not in line_of(out, 'far')                                  # '3일12시간 뒤 · 12/7(월)' 같은 긴 표기는 없다


def test_기본_화면에는_달력과_범례가_없고_리셋_시각이_한_번만_나온다(tmp_path):
    rec, out = render(tmp_path, [
        ('claude:alpha', row(38, 3000, 20, 100, 57)),
        ('claude:beta', row(4, 7000, 10, 200, 6)),
    ])
    assert '주간 리셋 시점' not in out and '┼' not in out and '막대 =' not in out      # ┃ 는 이제 기본 화면에도(시간 눈금)
    # 리셋 시각은 줄마다 한 번(막는 한도의 것)
    for name in ('alpha', 'beta'):
        assert len(re.findall(r'\d\d:\d\d|↻\d+시간|↻\d+분', line_of(out, name))) == 1
    # 't' 는 달력 + 기본 목록, 'd' 는 한도별 막대
    _, cal = render(tmp_path, [('claude:alpha', row(38, 3000, 20, 100, 57)), ('claude:beta', row(4, 7000, 10, 200, 6))], view='cal')
    assert '주간 리셋 시점' in cal and '쓸 수 있음' in cal
    _, det = render(tmp_path, [('claude:alpha', row(38, 3000, 20, 100, 57)), ('claude:beta', row(4, 7000, 10, 200, 6))], view='detail')
    assert '┃' in det and '주간 리셋 시점' not in det


# ── 추천 이유 — 기준(rate)은 그대로, 말만 붙인다 ──────────────────────────

def test_리셋이_먼저인_계정을_추천하면_그_이유를_적는다(tmp_path):
    # 2026-12-01 화면(이름만 가짜): 96% 남은 계정 대신 43% 남은 계정을 추천해 틀려 보였다 — 리셋이 먼저라 안 쓰면 버려진다.
    rec, out = render(tmp_path, [
        ('claude:roomy', row(4, int(5.5 * 1440), 10, 200, 4)),     # 90%(5시간), 리셋 5일 뒤
        ('claude:soon', row(38, 1440 + 60, 20, 100, 57)),          # 43%(Fable), 리셋 하루 뒤
    ])
    assert rec == 1
    # 이유는 묶음 아래 따로 한 줄, 표 줄에는 '★' 만('▸' 는 선택 줄 표시)
    assert '  추천 1) soon — 리셋이 가장 먼저라 안 쓰면 버려짐' in out.splitlines()
    assert line_of(out, 'soon').lstrip().startswith('★') and '추천' not in line_of(out, 'soon')
    assert '추천' not in line_of(out, 'roomy') and not line_of(out, 'roomy').lstrip().startswith('★')


def test_리셋이_같으면_가장_많이_남음이_이유(tmp_path):
    rec, out = render(tmp_path, [
        ('claude:alpha', row(70, 3000, 10, 100, 70)),
        ('claude:beta', row(20, 3000, 10, 100, 20)),
    ])
    assert rec == 1 and '  추천 1) beta — 가장 많이 남음' in out.splitlines()


def test_쓸_수_있는_계정이_하나면_그렇게_적는다(tmp_path):
    rec, out = render(tmp_path, [
        ('codex:alpha', row(5, 4000)),
        ('codex:beta', row(100, 600)),
    ])
    assert rec == 0 and '  추천 0) alpha — 쓸 수 있는 곳이 여기뿐' in out.splitlines()
    beta = line_of(out, 'beta')
    assert re.search(r' 0% .*✕ 0%', beta) and beta.rstrip().endswith('↻10시간'), beta


def test_모델만_소진이면_다른_모델로_쓸_양을_적는다(tmp_path):
    _, out = render(tmp_path, [('claude:alpha', row(63, 900, 0, None, 100)), ('claude:beta', row(10, 3000, 10, 100, 10))])
    a = line_of(out, 'alpha')
    assert re.search(r' 0% .* 37% .*✕ 0%', a) and '↻15시간 · 다른 모델로는 37%' in a, a


# ── 같은 계정 ─────────────────────────────────────────────────────────────

def test_식별자가_같은_프로필은_한_줄로_합친다(tmp_path):
    accts = [('codex:기본', row(100, 600)), ('codex:bmc', row(100, 600)), ('codex:bmc2', row(5, 4000))]
    _, out = render(tmp_path, accts, ids={0: 'codex:aaaa', 1: 'codex:aaaa', 2: 'codex:bbbb'})
    assert re.search(r'0\) 기본 \(=1\)\s', line_of(out, '기본'))          # 이름 칸 옆 '(=1)'
    assert not any(re.search(r'\) bmc\s', l) for l in out.splitlines())


def test_숫자가_같아도_식별자가_없으면_합치지_않는다(tmp_path):
    accts = [('codex:기본', row(100, 600)), ('codex:bmc', row(100, 600))]
    _, out = render(tmp_path, accts)
    assert '(=' not in out and line_of(out, '기본') and line_of(out, 'bmc')
    _, out = render(tmp_path, accts, ids={0: 'codex:aaaa', 1: 'codex:cccc'})
    assert '(=' not in out


def test_도구가_다르면_식별자가_같아도_합치지_않는다(tmp_path):
    accts = [('claude:alpha', row(10, 3000, 10, 100, 10)), ('codex:alpha2', row(10, 3000))]
    _, out = render(tmp_path, accts, ids={0: 'x', 1: 'x'})
    assert '(=' not in out


def test_claude_식별자는_사용자와_조직이_둘_다_같아야_같다(tmp_path):
    def prof(name, acct, org):
        d = tmp_path / name
        d.mkdir()
        o = {'accountUuid': acct} if org is None else {'accountUuid': acct, 'organizationUuid': org}
        (d / '.claude.json').write_text(json.dumps({'oauthAccount': o}))
        return str(d)
    a = ccp_usage.ident(prof('a', 'user-1', 'org-1'))
    b = ccp_usage.ident(prof('b', 'user-1', 'org-1'))
    c = ccp_usage.ident(prof('c', 'user-1', 'org-2'))      # 같은 사람, 다른 조직 = 한도 따로
    assert a and a == b and a != c
    assert ccp_usage.ident(prof('d', 'user-1', None)) == ''
    assert ccp_usage.ident(str(tmp_path / 'none')) == ''
    assert 'user-1' not in a and 'org-1' not in a            # 원래 값은 내보내지 않는다


def test_codex_식별자는_워크스페이스와_사용자가_둘_다_같아야_같다(tmp_path):
    def prof(name, acct, user):
        d = tmp_path / name
        d.mkdir()
        claims = {'https://api.openai.com/auth': {'chatgpt_account_id': acct, 'chatgpt_user_id': user}}
        payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip('=')
        (d / 'auth.json').write_text(json.dumps({'tokens': {'account_id': acct, 'id_token': f'h.{payload}.s'}}))
        return str(d)
    a = ccp_codex.ident(prof('a', 'ws-1', 'u-1'))
    b = ccp_codex.ident(prof('b', 'ws-1', 'u-1'))
    c = ccp_codex.ident(prof('c', 'ws-2', 'u-1'))
    assert a and a == b and a != c and 'ws-1' not in a
    (tmp_path / 'key').mkdir()
    (tmp_path / 'key' / 'auth.json').write_text(json.dumps({'OPENAI_API_KEY': 'sk-x', 'tokens': None}))
    assert ccp_codex.ident(str(tmp_path / 'key')) == ''


# ── 좁은 화면·낡은 값 ─────────────────────────────────────────────────────

def test_80열에서도_줄이_넘치지_않고_낡은_값_표시는_남는다(tmp_path, monkeypatch):
    import contextlib
    import io
    import runpy
    import shutil
    import unicodedata

    class Terminal(io.StringIO):
        def isatty(self):
            return True
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('CCP_CONFIG_DIR', str(tmp_path))
    monkeypatch.setenv('CCP_LANG', 'ko')
    monkeypatch.delenv('CCP_RENDER_VIEW', raising=False)
    monkeypatch.setattr(shutil, 'get_terminal_size', lambda *a: os.terminal_size((80, 24)))
    for i in range(6):
        (tmp_path / str(i)).write_text('\t'.join(row(63, 900, 0, None, 100, st='stale', note='cache 12/01 08:00')))
    monkeypatch.setattr(sys, 'argv', [str(ROOT / 'ccp_render.py'), str(tmp_path), '-', ''] + [f'claude:sample{i}' for i in range(6)])
    out = Terminal()
    with contextlib.redirect_stdout(out), pytest.raises(SystemExit):
        runpy.run_path(str(ROOT / 'ccp_render.py'), run_name='__main__')
    lines = ANSI.sub('', out.getvalue()).splitlines()
    assert len(lines) <= 24
    assert all(sum(2 if unicodedata.east_asian_width(c) in 'WF' else 1 for c in l) < 80 for l in lines)
    assert sum('cache 12/01 08:00' in l for l in lines) == 6


# ── 키: d 자세히 · t 달력 · x 삭제 · 엔터 ───────────────────────────────────

def drive(tmp_path, accounts, keys, cols=120, raw=False, ids=None, lang='ko'):
    """가짜 터미널에서 메뉴를 띄우고 keys 를 하나씩 누른다. (화면 글, _meta) 를 돌려준다."""
    specs = setup(tmp_path, accounts, ids)
    env = dict(os.environ, HOME=str(tmp_path), CCP_CONFIG_DIR=str(tmp_path), CCP_LANG=lang, COLUMNS=str(cols), LINES='40')
    env.pop('CCP_RENDER_VIEW', None)
    pid, fd = pty.fork()
    if pid == 0:
        os.execve(sys.executable, [sys.executable, str(ROOT / 'ccp_render.py'), str(tmp_path), 'num', '', *specs], env)
    buf = b''

    def pump(wait):
        nonlocal buf
        end = time.time() + wait
        while time.time() < end:
            r, _, _ = select.select([fd], [], [], 0.05)
            if r:
                try:
                    chunk = os.read(fd, 65536)
                except OSError:
                    return
                if not chunk:
                    return
                buf += chunk
    pump(1.0)
    clean = (lambda b: b.decode('utf-8', 'replace')) if raw else (lambda b: ANSI.sub('', b.decode('utf-8', 'replace')))
    shots = [clean(buf)]   # shots[0] = 처음 그린 기본 화면
    for k in keys:
        mark = len(buf)
        os.write(fd, k.encode())
        pump(0.6)
        shots.append(clean(buf[mark:]))
    pump(1.0)
    os.waitpid(pid, 0)
    os.close(fd)
    return shots, (tmp_path / '_meta').read_text()


ACCTS = [('claude:기본', row(10, 3000, 10, 100, 10)), ('claude:alpha', row(5, 900, 5, 100, 5))]


def test_d_는_자세히_t_는_달력_다시_누르면_기본_화면(tmp_path):
    shots, meta = drive(tmp_path, ACCTS, ['d', 'd', 't', 'q'])
    assert '┃' in shots[1] and '주간 남음' in shots[1]                 # d: 한도별 막대
    assert '쓸 수 있음' in shots[2] and '막대 =' not in shots[2]         # d 다시: 기본 화면
    assert '주간 리셋 시점' in shots[3]                                 # t: 달력
    assert 'sel\t-1' in meta and 'act' not in meta                      # 아무것도 지우지 않았다


def test_x_는_고른_줄을_지우고_d_는_지우지_않는다(tmp_path):
    shots, meta = drive(tmp_path, ACCTS, ['d', 'x'])
    assert 'act\tdel\tclaude\talpha' in meta


def test_자세히_화면에서도_엔터는_고른_계정을_연다(tmp_path):
    _, meta = drive(tmp_path, ACCTS, ['d', '\r'])
    assert 'sel\t1' in meta and 'act' not in meta


def test_기본_화면_맨_아래는_키_안내_한_줄(tmp_path):
    shots, _ = drive(tmp_path, ACCTS, ['j', 'q'])
    tail = [l for l in shots[1].splitlines() if l.strip()][-1]
    assert '엔터 = 0) 기본' in tail and 'd 자세히' in tail and 't 리셋 달력' in tail and 'x 삭제' in tail


# ── 동시 소진 · 세션 미보고 · 좁은 화면의 키 안내와 달력 (2026-12-02 Codex 리뷰) ──────

def test_주간과_5시간이_함께_바닥나면_늦게_풀리는_쪽을_적는다(tmp_path):
    _, out = render(tmp_path, [
        ('claude:both', row(100, 60, 100, 240, 10)),        # 주간 1시간 뒤 · 5시간 4시간 뒤 리셋 → 4시간 뒤에야 쓸 수 있다
        ('claude:ok', row(10, 3000, 10, 100, 10)),
    ])
    b = line_of(out, 'both')
    assert b.rstrip().endswith('↻4시간') and '↻1시간' not in b and b.count('✕') == 2, b


def test_5시간과_모델이_함께_바닥나면_늦게_풀리는_쪽을_적는다(tmp_path):
    _, out = render(tmp_path, [
        ('claude:both', row(10, 600, 100, 60, 100)),         # 5시간 1시간 뒤 · Fable(주간 리셋과 같이) 10시간 뒤
        ('claude:ok', row(10, 3000, 10, 100, 10)),
    ])
    b = line_of(out, 'both')
    assert '↻10시간' in b and '↻1시간' not in b and b.count('✕') == 2, b
    assert '다른 모델로는' not in b                          # 5시간이 바닥이라 다른 모델로도 못 쓴다


def test_세션_미보고는_5시간_칸에_표식을_남기고_codex_도_같다(tmp_path):
    _, out = render(tmp_path, [
        ('claude:unrep', row(20, 3000)),                     # 주간 20% 사용 · 세션 빈칸 → 80% 는 추정
        ('claude:full', row(20, 3000, 10, 100, 10)),
        ('codex:cx', row(20, 3000)),                         # codex 에도 5시간 한도가 있다 — 빈칸은 미보고(추정)
        ('codex:cxs', row(20, 3000, 30, 100)),               # 조회값이 있으면 막대
    ])
    u = line_of(out, 'unrep')
    assert re.search(r' 80% .*·+ +\?', u) and '미보고' not in u          # 5시간 칸: 점선 + '?'
    assert '?' not in line_of(out, 'full')
    cx = line_of(out, 'cx')
    assert re.search(r'·+ +\?', cx) and '한도 없음' not in cx, cx
    assert re.search(r'[─┃]+[━┃]+  70%', line_of(out, 'cxs')) and '?' not in line_of(out, 'cxs')
    assert out.count('? = 5시간 사용량 미보고') == 1


def width(line):
    import unicodedata
    return sum(2 if unicodedata.east_asian_width(c) in 'WF' else 1 for c in line)


def last_frame(shot):
    # 마지막으로 그린 블록 = 맨 끝 키 안내 줄까지. 줄마다 '\r\033[2K' 로 시작하므로 \r 뒤만 본다.
    return [l.split('\r')[-1] for l in shot.replace('\r\n', '\n').split('\n') if l.split('\r')[-1].strip()]


@pytest.mark.parametrize('cols', [80, 40])
@pytest.mark.parametrize('keys', [[], ['d'], ['t']], ids=['기본', '자세히', '달력'])
def test_좁은_폭에서도_키_안내에_x_삭제와_q_닫기가_보인다(tmp_path, keys, cols):
    accts = [('claude:기본', row(10, 3000, 10, 100, 10)), ('claude:a-rather-long-name', row(5, 900, 5, 100, 5)),
             ('claude:unrep', row(20, 3000))]
    shots, _ = drive(tmp_path, accts, keys + ['q'], cols=cols)
    frame = last_frame(shots[-2])
    tail = frame[-1]
    assert 'x 삭제' in tail and ('q 닫기' in tail or 'Esc/q 취소' in tail), tail
    assert all(width(l) < cols for l in frame), [l for l in frame if width(l) >= cols]
    if keys != ['d'] and cols == 80:
        # 표식은 숫자 뒤 '?' 한 글자 — 표식 때문에 리셋 시각이 잘리지 않는다
        u = next(l for l in frame if ') unrep' in l)
        assert re.search(r'·+ +\?', u) and re.search(r'\d\d:\d\d$', u.rstrip()), u
        assert any('? = 5시간 사용량 미보고' in l for l in frame)


def test_달력_키_안내는_돌아가는_법을_한_번만(tmp_path):
    shots, _ = drive(tmp_path, ACCTS, ['t', 'q'], cols=120)
    tail = last_frame(shots[1])[-1]
    assert tail.count('리셋 달력') == 1 and tail.count('기본 화면') == 1 and 'x 삭제' in tail


@pytest.mark.parametrize('cols', [40, 80])
def test_좁은_폭에서도_달력_줄이_넘치지_않는다(tmp_path, cols):
    accts = [('claude:기본', row(10, 3000, 10, 100, 10)), ('claude:alpha', row(5, 900, 5, 100, 5)),
             ('codex:cx', row(30, 5000))]
    shots, _ = drive(tmp_path, accts, ['t', 'j', 'q'], cols=cols, raw=True)
    for shot in shots[1:3]:
        frame = last_frame(ANSI.sub('', shot))
        assert any('●' in l for l in frame)
        assert all(width(l) < cols for l in frame), [l for l in frame if width(l) >= cols]
    # j 로 다시 그릴 때 커서를 올리는 줄 수 = 달력 화면이 그린 줄 수(줄바꿈이 없어야 화면 줄 수와 같다)
    drawn = shots[1].count('\x1b[2K')
    assert re.findall(r'\x1b\[(\d+)A', shots[2]) == [str(drawn)]


# ── 추천 이유 줄 · 미보고 '?' · 같은 계정 '(=N)' (2026-12-02 마지막 손질) ──────────────

def no_session_row(w, wm, mp):
    r = row(w, wm, None, None, mp)
    ccp_usage.set_metadata(r, {'no_session': True, 'observed': time.time()})
    return r


FLEET = [('claude:alpha', row(20, 1500, 10, 120, 30)),            # 리셋이 가장 먼저 → 추천
         ('claude:bravo', row(55, 7000, None, None, 60)),          # 세션 미보고(추정)
         ('claude:charlie', no_session_row(30, 5000, 40)),         # 5시간 한도 없음(확정)
         ('claude:a-rather-long-name', row(100, 2500, 0, None, 100)),
         ('codex:main', row(40, 6000)), ('codex:work', row(40, 6000))]


@pytest.mark.parametrize('lang', ['ko', 'en', 'ja', 'zh'])
@pytest.mark.parametrize('cols', [120, 80, 40])
def test_추천_이유_줄은_어느_폭에서도_잘리지_않는다(tmp_path, cols, lang):
    import ccp_i18n
    shots, _ = drive(tmp_path, FLEET, ['q'], cols=cols, ids={4: 'acct-x', 5: 'acct-x'}, lang=lang)
    frame = last_frame(shots[0])
    assert all(width(l) < cols for l in frame), [l for l in frame if width(l) >= cols]
    assert not any('…' in l for l in frame if l.startswith('  ') and not l.startswith('   ')
                   and ccp_i18n.t('sv_rec_line', lang, who='', why='').split()[0] in l)
    head = ccp_i18n.t('sv_rec_line', lang, who='@@', why='##').split('@@')[0]
    for who, why_key in (('0) alpha', 'why_soonest'), ('4) main', 'why_only')):
        i = next(k for k, l in enumerate(frame) if l.startswith('  ' + head + who))
        # 접힌 줄을 이어 붙이면 이유 문구가 통째로 나온다
        joined = frame[i]
        for l in frame[i + 1:]:
            if not l.startswith('    ') or ') ' in l[:12]:
                break
            joined += ' ' + l.strip()
        why = ccp_i18n.t(why_key, lang)
        assert why.replace(' ', '') in joined.replace(' ', ''), (joined, why)
    assert not any('←' in l for l in frame)                  # 표 줄 끝의 '← 추천: …' 는 없다


def test_미보고_표식은_추정에만_붙고_한도_없음에는_없다(tmp_path):
    _, out = render(tmp_path, FLEET, ids={4: 'acct-x', 5: 'acct-x'})
    assert re.search(r' 40% .*·+ +\?', line_of(out, 'bravo'))          # 세션 빈칸 = 추정: 점선 + '?'
    assert '?' not in line_of(out, 'charlie') and '─ 한도 없음' in line_of(out, 'charlie')   # 5시간 한도 없음 = 확정
    assert '?' not in line_of(out, 'alpha') and re.search(r'·+ +\?', line_of(out, 'main'))   # codex 빈칸 = 미보고
    assert '세션 미보고' not in out and out.count('? = 5시간 사용량 미보고') == 1
    # 점선·'한도 없음'·막대가 같은 칸에 서서 리셋 칸이 같은 열에서 시작한다
    col = lambda l: width(l[:re.search(r'(\d\d:\d\d|↻\d+시간)\s*$', l).start()])
    assert col(line_of(out, 'alpha')) == col(line_of(out, 'bravo')) == col(line_of(out, 'charlie'))
    # 미보고 계정이 없으면 설명 줄도 없다
    _, out = render(tmp_path, [('claude:alpha', row(20, 1500, 10, 120, 30)), ('claude:charlie', no_session_row(30, 5000, 40))])
    assert '?' not in out


@pytest.mark.parametrize('cols', [120, 80])
def test_같은_계정_표식은_이름_옆이라_80열에서도_보인다(tmp_path, cols):
    shots, _ = drive(tmp_path, FLEET, ['q'], cols=cols, ids={4: 'acct-x', 5: 'acct-x'})
    frame = last_frame(shots[0])
    m = next(l for l in frame if ') main' in l)
    assert re.search(r'4\) main \(=5\)\s', m), m
    assert not any(') work' in l for l in frame)
    assert all(width(l) < cols for l in frame)



MIXED = [('claude:sample-personal', row(6, 1500, 10, 120, 30)),     # 12자 이름 + ' (=4)' — 이름 칸을 꽉 채우던 경우
         ('claude:bravo', row(55, 7000, None, None, 60)),            # 세션 미보고 '?'
         ('claude:charlie', row(30, 5000, 20, 200, 40)),
         ('claude:a-rather-long-name', row(70, 2500, 10, 100, 50)),  # 표식 없이도 NAMEW 보다 긴 이름
         ('claude:sample-again', row(6, 1500, 10, 120, 30))]          # 0) 과 같은 계정 → 0) 줄에 '(=4)'


@pytest.mark.parametrize('cols', [120, 80])
def test_같은_계정_표식이_섞여도_막대는_한_칸_띄우고_같은_열에서_시작한다(tmp_path, cols):
    shots, _ = drive(tmp_path, MIXED, ['q'], cols=cols, ids={0: 'acct-y', 4: 'acct-y'})
    frame = last_frame(shots[0])
    bars = [l for l in frame if re.search(r'\d\) \S', l) and re.search('[━─┃]', l)]
    assert any('(=4)' in l for l in bars) and any('(=' not in l for l in bars), bars
    assert len(bars) == 4, bars                                   # 4) 는 0) 줄로 합쳐진다
    starts = {width(l[:re.search('[━─┃]', l).start()]) for l in bars}
    assert len(starts) == 1, bars                                 # 막대 시작 열이 모두 같다
    for l in bars:
        assert l[re.search('[━─┃]', l).start() - 1] == ' ', l      # 이름(과 표식) 뒤 최소 한 칸
    assert all(width(l) < cols for l in frame)


# ── 기본 화면 표: 큰 숫자 + 한도 셋 막대 (2026-12-02 사용자: Fable·5시간도 같이 보이게) ─────────

GRID = [('claude:sample-a', row(38, 4000, 7, 45, 57)),         # Fable 이 막음 · 5시간 45분 뒤 풀림(↻)
        ('claude:sample-b', row(5, 300, 18, 200, 0)),           # 5시간이 막음
        ('claude:sample-c', no_session_row(5, 5000, 6)),        # 5시간 한도 없음(확정)
        ('claude:sample-d', row(63, 540, None, None, 100)),     # Fable 소진 · 5시간 미보고(추정)
        ('codex:cx-a', row(5, 6000)), ('codex:cx-b', row(80, 1000, 92, 30))]
BAR = re.compile('[━·─┃]')


def cells(line):
    # 막대·점선·'─' 덩어리가 시작하는 표시 열들
    out, prev = [], False
    for k, ch in enumerate(line):
        on = bool(BAR.match(ch))
        if on and not prev:
            out.append(width(line[:k]))
        prev = on
    return out


def test_막는_한도만_굵게_화살표_안_막는_한도는_흐리게(tmp_path):
    shots, _ = drive(tmp_path, GRID, ['j', 'q'], raw=True)    # j: 추천 줄에서 비켜서 색을 본다
    a = next(l for l in shots[1].split('\n') if 'sample-a' in l)
    # Fable 43 이 막는다: 숫자 굵게(남은 30 초과는 초록) + ◀. 주간 62·5시간 93 은 굵지 않은 초록.
    assert '\x1b[1;32m 43%◀' in a and '\x1b[32m 62% ' in a and '\x1b[32m 93% ' in a, repr(a)
    d = next(l for l in shots[1].split('\n') if 'sample-d' in l)
    assert '\x1b[1;31m✕ 0% ' in d, repr(d)                   # 소진은 굵은 빨강 '✕ 0%'
    plain = ANSI.sub('', shots[0])
    b = next(l for l in plain.split('\n') if 'sample-b' in l)
    assert re.search(r' 82%◀', b) and b.count('◀') == 1


def test_색은_남은_양_기준_30_이하_노랑_10_이하_빨강(tmp_path):
    shots, _ = drive(tmp_path, [('claude:sample-a', row(75, 4000, 95, 200, 10)),     # 25 · 5 · 90
                                ('claude:sample-b', row(5, 300, 18, 200, 0))], ['q'], raw=True)
    a = next(l for l in shots[0].split('\n') if 'sample-a' in l)          # 선택은 추천 줄 sample-b
    assert '\x1b[1;31m  5%◀' in a and '\x1b[33m 25% ' in a and '\x1b[32m 90% ' in a, repr(a)
    # 남은 양 ━ 도 같은 색(막대 오른쪽), 쓴 양 ─ 는 보이는 회색(90, 막대 왼쪽)
    assert '\x1b[90m─\x1b[0m\x1b[33m━━\x1b[0m' in a and '\x1b[90m─────\x1b[0m\x1b[31m━\x1b[0m' in a, repr(a)


def test_5시간_한도_없음과_미보고를_다르게_그린다(tmp_path):
    shots, _ = drive(tmp_path, GRID, ['q'])
    frame = last_frame(shots[0])
    c = next(l for l in frame if ') sample-c' in l)
    d = next(l for l in frame if ') sample-d' in l)
    assert '─ 한도 없음' in c and '?' not in c and '·' not in c   # 확정
    assert re.search(r'·{9} +\?', d) and '한도 없음' not in d     # 추정: 점선 + '?'
    assert any('? = 5시간 사용량 미보고' in l for l in frame)


def test_5시간이_1시간_안에_풀리면_숫자_뒤에_작게(tmp_path):
    shots, _ = drive(tmp_path, GRID, ['q'])
    frame = last_frame(shots[0])
    a = next(l for l in frame if ') sample-a' in l)
    assert ' 93%  ↻45분' in a and a.rstrip().endswith(':' + a.rstrip()[-2:])   # 리셋 칸은 막는 한도(Fable) 것 하나
    assert not re.search(r'%\s+↻\d+분', next(l for l in frame if ') sample-b' in l))   # 200분 뒤는 5시간 칸 표식 없음


def test_codex_는_fable_칸이_없고_리셋_칸은_같은_열(tmp_path):
    shots, _ = drive(tmp_path, GRID, ['q'])
    frame = last_frame(shots[0])
    heads = [l for l in frame if '쓸 수 있음' in l]
    assert len(heads) == 2 and 'Fable' in heads[0] and 'Fable' not in heads[1]
    col = lambda h: width(h[:h.index('리셋(막는 한도)')])        # 글자 수가 아니라 표시 폭으로(머리글에 한글 '남은 양')
    assert col(heads[0]) == col(heads[1])
    claude = next(l for l in frame if ') sample-b' in l)
    codex = next(l for l in frame if ') cx-a' in l)
    assert len(cells(claude)) == 3 and len(cells(codex)) == 2, (claude, codex)
    assert cells(codex) == cells(claude)[:2]
    assert re.search(r'·{10} +\?', codex) and '한도 없음' not in codex   # codex 5시간 빈칸 = 미보고(추정), 확정 아님
    assert re.search(r'[─┃]+[━┃]+   8%◀', next(l for l in frame if ') cx-b' in l))   # 조회값이 있으면 막대


@pytest.mark.parametrize('cols,barw', [(120, 10), (80, 6), (40, 0)])
def test_폭에_따라_막대_10칸_6칸_숫자만(tmp_path, cols, barw):
    accts = GRID + [('claude:sample-e', no_session_row(5, 5000, 6))]   # sample-c 와 같은 계정 → 'sample-c (=6)'
    shots, _ = drive(tmp_path, accts, ['q'], cols=cols, ids={2: 'acct-q', 6: 'acct-q'})
    frame = last_frame(shots[0])
    assert any(re.search(r'\) s\S* \(=6\) ', l) for l in frame), frame   # 40열은 이름이 줄어도 표식과 한 칸은 남는다
    # 40열은 이름이 'sample…' 로 잘려 번호로 찾는다(a=0 b=1 c=2 d=3)
    row_ = lambda n, i: next(l for l in frame if f') {n}' in l or (cols == 40 and f' {i}) ' in l))
    # 덧말은 통째로이거나 없다 — '· 다른 모델로…' 처럼 반쯤 잘리지 않는다
    d = row_('sample-d', 3)
    assert ('다른 모델로는 37%' in d) == (cols == 120) and not re.search(r'· [^·]*…', d), d
    assert all(width(l) < cols for l in frame), [l for l in frame if width(l) >= cols]
    b = row_('sample-b', 1)
    runs = re.findall('[━─┃]+', b)
    if barw:
        assert runs and all(len(x) == barw for x in runs), b
        starts = {tuple(cells(l)) for l in frame if re.match(r'[▸ ] [★ ] *\d\) sample-[abc]', l)}
        assert len(starts) == 1, starts                           # 모든 줄의 막대가 같은 열
    else:
        assert not runs and re.search(r' 82◀', b), b              # 40열: 막대 없이 숫자만('%' 도 뺀다)
        # 리셋 칸은 40열에서도 남는다 — 이름을 먼저 줄인다(2026-12-02 리뷰)
        for n, i in (('sample-a', 0), ('sample-b', 1), ('sample-c', 2), ('sample-d', 3)):
            assert re.search(r'(\d\d:\d\d|↻\d+(시간|분))$', row_(n, i).rstrip()), row_(n, i)
    if cols == 80:
        h = next(l for l in frame if l.startswith(' Claude'))
        assert h.rstrip().endswith('리셋') and '…' not in h, h            # 자리가 없으면 '리셋(막는 한도)' 대신 '리셋'
        assert all(re.search(r'(\d\d:\d\d|↻\d+(시간|분))$', l.rstrip()) for l in frame if re.match(r'[▸ ] [★ ] *\d\) sample-[abc]', l))


# ── 가는 선 막대 · 선택 줄 · 범례 (2026-12-02 사용자: 실제 터미널에서 막대가 색 덩어리로 보였다) ─────

def test_막대는_가는_선이고_숫자에_퍼센트가_붙는다(tmp_path):
    shots, _ = drive(tmp_path, GRID, ['q'])
    frame = last_frame(shots[0])
    a = next(l for l in frame if ') sample-a' in l)
    assert '█' not in shots[0] and '░' not in shots[0]                 # 굵은 블록은 줄끼리 붙어 판처럼 보였다
    assert re.search(r'[─┃]{4}[━┃]{6}  62% ', a) and re.search(r'[─┃]{6}[━┃]{4}  43%◀', a), a   # 막대 + 숫자가 한 묶음
    d = next(l for l in frame if ') sample-d' in l)
    assert re.search(r'[─┃]{10} ✕ 0% ', d), d                              # 소진: 빈 막대 + '✕ 0%'
    head = next(l for l in frame if l.startswith(' Claude'))
    assert '주간 남은 양' in head and '5시간 남은 양' in head and 'Fable 남은 양' in head, head


def test_선택_줄은_반전_없이_화살표와_굵은_밑줄_이름(tmp_path):
    shots, _ = drive(tmp_path, GRID, ['j', 'q'], raw=True)
    for shot in shots[:2]:
        assert '\x1b[7m' not in shot and ';7m' not in shot                 # 반전 배경 없음
    first = next(l for l in shots[0].split('\n') if 'sample-b' in l)     # 처음엔 추천 줄이 선택
    assert first.split('\x1b[2K')[-1].startswith('\x1b[1;32m▸ '), repr(first)
    assert '\x1b[1;32;1;4msample-b' in first, repr(first)              # 이름 굵게 + 밑줄
    assert '\x1b[32m━' in first and '\x1b[90m─' in first, repr(first)   # 선택 줄에도 막대 색이 그대로
    moved = next(l for l in shots[1].split('\n') if 'sample-c' in l)     # j: 다음 줄로
    assert '▸ ' in ANSI.sub('', moved) and '\x1b[1;4msample-c' in moved, repr(moved)
    plain = ANSI.sub('', shots[1])
    b = [x for l in plain.split('\n') for x in l.split('\r') if re.match(r'[▸ ] [★ ] +\d\) sample-b', x)][-1]
    assert b.startswith('  ★ ') and '▸' not in b, b                      # 추천 표시(★)는 남고 선택(▸)은 옮겨 갔다


@pytest.mark.parametrize('cols', [120, 80, 40])
def test_맨_위_범례는_폭이_되면_한_줄_통째로(tmp_path, cols):
    shots, _ = drive(tmp_path, GRID, ['q'], cols=cols)
    frame = last_frame(shots[0])
    # 맨 위(Claude 머리글 위) 한 줄. 120열은 눈금 읽는 법까지, 80열은 줄여서, 40열(막대 없음)은 표식만
    want = {120: '━ 남은 양 · ┃ 리셋까지 흐른 시간(끝 = 곧 리셋) · ┃ 가 ━ 위 = 남아서 버려질 양 있음 · ◀ 막는 한도 · ✕ 소진 · ? 미보고',
            80: '━ 남은 양 · ┃ 흐른 시간(━ 위 = 남음) · ◀ 막는 한도 · ✕ 소진 · ? 미보고',
            40: '◀ 막는 한도 · ✕ 소진 · ? 미보고'}[cols]
    assert frame[0].strip() == want and frame[1].startswith(' Claude'), frame[:2]
    if cols == 40:
        assert '┃' not in ''.join(frame)                                 # 막대가 없으면 눈금도 없다
    assert all(width(l) < cols for l in frame)


def test_tty_가_아니면_색_없이_같은_모양(tmp_path):
    _, out = render(tmp_path, GRID)
    assert '\x1b[' not in out
    assert out.splitlines()[0].strip().startswith('━ 남은 양 · ┃')
    a = line_of(out, 'sample-a')
    assert re.search(r'[─┃]+[━┃]+  62% ', a) and '43%◀' in a, a
    # 미보고가 없으면 범례에서 '? 미보고' 도 빠진다
    _, out = render(tmp_path, [('claude:alpha', row(20, 1500, 10, 120, 30))])
    assert '━ 남은 양' in out and '? 미보고' not in out


@pytest.mark.parametrize('cols', [40, 80])
def test_긴_한글_이름도_리셋_칸은_남는다(tmp_path, cols):
    accts = [('claude:아주아주긴한글프로필이름하나', row(10, 3000, 10, 100, 10)), ('claude:beta', row(5, 900, 5, 100, 5)),
             ('codex:긴한글코덱스프로필이름', row(20, 3000, 10, 100))]
    shots, _ = drive(tmp_path, accts, ['q'], cols=cols)
    frame = last_frame(shots[0])
    rows_ = [l for l in frame if re.match(r'[▸ ] [★ ✕] +\d\) ', l)]
    assert len(rows_) == 3 and all(re.search(r'(\d\d:\d\d|↻\d+(시간|분))$', l.rstrip()) for l in rows_), rows_
    assert all(width(l) < cols for l in frame)
    if cols == 80:
        assert all(re.search('━', l) for l in rows_), rows_              # 긴 이름 하나 때문에 막대를 잃지 않는다


def test_주간_소진은_흐린_줄에서도_굵은_빨강(tmp_path):
    shots, _ = drive(tmp_path, [('claude:sample-a', row(100, 600, 10, 100, 10)),       # 주간 소진(흐린 줄)
                                ('claude:sample-b', row(5, 300, 18, 200, 0))], ['q'], raw=True)
    a = next(l for l in shots[0].split('\n') if 'sample-a' in l)
    assert '\x1b[1;31m✕ 0% ' in a and re.search('\x1b\\[1;31m +0%', a), repr(a)    # 칸의 '✕ 0%' 와 큰 숫자 모두


# ── 시간 눈금 ┃ (2026-12-02 사용자: 리셋까지 남은 시간을 띠로 — 상태줄 눈금처럼) ─────────────────

def bar_of(line, k):
    # k 번째 막대(주간 0 · 5시간 1 · Fable 2)의 글자들
    return re.findall('[━─┃·]{10}', line)[k]


@pytest.mark.parametrize('wm,pos', [(10080 - 30, 0), (5040, 5), (20, 9)], ids=['창_시작', '중간', '리셋_직전'])
def test_시간_눈금은_창에서_흐른_만큼_왼쪽에서_오른쪽으로(tmp_path, wm, pos):
    shots, _ = drive(tmp_path, [('claude:sample-a', row(50, wm, 10, 150, 10))], ['q'])
    a = next(l for l in last_frame(shots[0]) if ') sample-a' in l)
    w = bar_of(a, 0)
    assert w.count('┃') == 1 and w.index('┃') == pos, (w, a)
    assert bar_of(a, 1).index('┃') == 5                                    # 5시간 창 300분 중 150분 남음 = 중간


def test_시간_눈금은_tty_에서_청록_한_칸이고_막대_색은_그대로(tmp_path):
    shots, _ = drive(tmp_path, [('claude:sample-a', row(50, 5040, 10, 150, 10))], ['q'], raw=True)
    a = next(l for l in shots[0].split('\n') if 'sample-a' in l)
    assert '\x1b[90m─────\x1b[0m\x1b[1;36m┃\x1b[0m\x1b[32m━━━━' in a, repr(a)   # 쓴 50% ─ · 남은 50% ━ · 눈금은 6번째 칸


def test_리셋이_지나_추정한_값에는_눈금이_없다(tmp_path):
    raw = row(40, 3000, 10, 100, 30)
    ccp_usage.set_metadata(raw, {'observed': time.time(), 'estimated': ['weekly', 'model']})
    shots, _ = drive(tmp_path, [('claude:sample-a', raw)], ['q'])
    a = next(l for l in last_frame(shots[0]) if ') sample-a' in l)
    assert '┃' not in bar_of(a, 0) and '┃' not in bar_of(a, 2), a        # 주간·Fable = 추정 → 생략
    assert '┃' in bar_of(a, 1), a                                         # 5시간은 조회값 → 눈금


def test_리셋_칸은_24시간_안이면_상대_시간(tmp_path):
    _, out = render(tmp_path, [('claude:near', row(50, 3 * 60, 10, 200, 10)), ('claude:far', row(50, 3 * 1440, 10, 200, 10))])
    assert line_of(out, 'near').rstrip().endswith('↻3시간') and not line_of(out, 'far').rstrip().endswith('시간')


def test_120열이면_codex_덧말이_모두_보이고_낡은_값_메모는_반쯤_잘리지_않는다(tmp_path):
    # 2026-12-02 지휘소 실제 화면: 120열에서 codex 덧말 'BMC 2 · Team · 리셋권 3' 이 통째로 빠졌다(폭 계산이 덧말을 안 셈)
    accts = [('claude:sample-long-a', row(64, 226, None, None, 100)), ('claude:sample-b', row(7, 8086, None, None, 6)),
             ('claude:sample-c', row(8, 7546, 6, 246, 16)), ('claude:sample-d', row(40, 2566, 11, 216, 57)),
             ('codex:cx-team-a', row(0, 10039, note='Work 2 · Team · 리셋권 3')),
             ('codex:cx-team-b', row(5, 9816, note='Work · Team · 리셋권 3')),
             ('codex:cx-pro', row(28, 9871, note='Pro · 리셋권 2'))]
    shots, _ = drive(tmp_path, accts, ['q'], cols=120)
    frame = last_frame(shots[0])
    for name, note in (('cx-team-a', 'Work 2 · Team · 리셋권 3'), ('cx-team-b', 'Work · Team · 리셋권 3'), ('cx-pro', 'Pro · 리셋권 2')):
        l = next(x for x in frame if f') {name}' in x)
        assert l.rstrip().endswith(note), l
    assert re.search('━━━━━━━━━━|[━─┃]{10}', next(x for x in frame if ') cx-pro' in x))   # 막대는 10칸 그대로
    assert all(width(l) < 120 for l in frame)


def test_낡은_값_메모가_안_들어가면_줄_끝이_아니라_아래_줄로(tmp_path):
    raw = row(40, 2566, 11, 216, 57)
    ccp_usage.set_metadata(raw, {'observed': time.time() - 4 * 60})       # 4분 전 값 → 메모가 붙는다
    shots, _ = drive(tmp_path, [('claude:sample-a', raw), ('claude:sample-b', row(10, 3000, 10, 100, 10))], ['q'], cols=80)
    frame = last_frame(shots[0])
    a = next(l for l in frame if ') sample-a' in l)
    assert '…' not in a and re.search(r'\d\d:\d\d$', a.rstrip()), a      # '금 12:00…' 처럼 반쯤 잘리지 않는다
    assert any(l.strip() == 'sample-a · 4분 전 값' for l in frame), frame  # 메모는 아래 줄에 통째로


def test_자리가_모자라면_15퍼센트_경고보다_codex_덧말을_남긴다(tmp_path):
    shots, _ = drive(tmp_path, GRID[:4] + [('codex:cx-a', row(5, 6000)),
                                           ('codex:cx-b', row(80, 1000, 92, 30, note='Pro · 리셋권 2'))], ['q'], cols=120)
    b = next(l for l in last_frame(shots[0]) if ') cx-b' in l)
    assert b.rstrip().endswith('Pro · 리셋권 2') and '…' not in b, b


# ── 막대 방향 (a): 왼쪽 ─ 쓴 양 · 오른쪽 ━ 남은 양, 눈금 ┃ 는 흐른 시간 (2026-12-02 결정) ─────────────

def tick_neighbors(bar):
    k = bar.index('┃')
    return {bar[j] for j in (k - 1, k + 1) if 0 <= j < len(bar)}


@pytest.mark.parametrize('used,on', [(10, '━'), (80, '─'), (100, '─'), (0, '━')],
                         ids=['많이_남음_눈금이_━_위', '빨리_씀_눈금이_─_위', '0%_남음', '100%_남음'])
def test_막대는_쓴_양이_왼쪽_남은_양이_오른쪽이고_눈금으로_속도를_읽는다(tmp_path, used, on):
    # 주간 창 한가운데(5040분 남음 → 눈금 6번째 칸). 남은 90% 는 눈금이 ━ 위 = 리셋 전에 남는다, 남은 20% 는 ─ 위 = 빠르다.
    shots, _ = drive(tmp_path, [('claude:sample-a', row(used, 5040, 10, 150, 10)), ('claude:sample-b', row(5, 3000, 5, 100, 5))], ['q'])
    a = next(l for l in last_frame(shots[0]) if ') sample-a' in l)
    w = bar_of(a, 0)
    assert w.index('┃') == 5 and tick_neighbors(w) == {on}, (w, a)
    rem = 100 - used
    f = 0 if rem == 0 else max(1, round(rem / 10))
    plain = w.replace('┃', on)                                       # 눈금 밑 글자를 되돌리면
    assert plain == '─' * (10 - f) + '━' * f, (plain, a)               # 왼쪽 ─(쓴 양) + 오른쪽 ━(남은 양)
