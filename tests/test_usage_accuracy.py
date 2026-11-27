"""2026-11-27 '사용량 표시가 실제와 어긋난다' 보고의 회귀 테스트 — 합성 계정·가짜 HOME·가짜 CLI 만 쓴다.

D  API 가 세션(5시간) 한도 항목을 주지 않는 계정은 '5시간 한도 없음'(추정 0% 가 아니다)
E  끝난 세션 창은 +5시간으로 굴리지 않고 '새 창'(0%·리셋 시각 없음)
B  메뉴는 묵은 값을 그 자리에서 조회해 기다렸다 그리고, 2분 넘게 묵은 값에는 'N분 전 값'
C  상태줄은 stdin 값과 ccp 캐시를 합치고, model_quota_ttl 이 실제로 듣는다
"""
import datetime
import inspect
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
sys.path.insert(0, str(ROOT / 'tests'))
import ccp_i18n
import ccp_usage as u
from test_session_guess import render, render_tty, line, plain, dw, WIDTHS

FAR = '2099-01-01T00:00:00Z'
NONE = {'ko': '없음', 'en': 'no', 'ja': 'なし', 'zh': '无'}     # 어느 길이의 '한도 없음' 문구에도 들어 있는 글


def iso(ts):
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).isoformat()


def snapshot(limits=None, age=0, legacy=None):
    usage = {'limits': limits} if legacy is None else legacy
    return {'oauthAccount': {'emailAddress': 'test@example.com', 'accountUuid': 'synthetic'},
            'cachedUsageUtilization': {'accountUuid': 'synthetic', 'fetchedAtMs': (time.time() - age) * 1000, 'utilization': usage}}


WEEKLY = {'kind': 'weekly_all', 'percent': 31, 'resets_at': FAR}
SCOPED = {'kind': 'weekly_scoped', 'percent': 46, 'resets_at': FAR, 'scope': {'model': {'display_name': 'Fable'}}}


def meta_row(w=40, s=None, sess_reset=None, age=0, no_session=False, model=None, weekly_reset=None):
    """메타가 붙은 합성 줄(정규화 끝). age = 몇 초 전에 조회한 값인지."""
    now = time.time()
    r = [str(w), '', '' if s is None else str(s), '', model[0] if model else '', str(model[1]) if model else '',
         'ok', '', '', '10080', '300', '']
    meta = {'observed': now - age, 'resets': {'weekly': weekly_reset or now + 3 * 86400, 'session': sess_reset,
                                              'model': weekly_reset or now + 3 * 86400}}
    if no_session:
        meta[u.NO_SESSION] = True
    u.set_metadata(r, meta)
    return u.normalize(r)


@pytest.fixture
def home(monkeypatch, tmp_path):
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('CCP_CONFIG_DIR', str(tmp_path / 'cfg'))
    monkeypatch.setenv('CLAUDE_PROFILES', str(tmp_path / 'profiles'))
    monkeypatch.delenv('CLAUDE_CONFIG_DIR', raising=False)
    monkeypatch.setenv('CCP_SKIP_KEYCHAIN_CHECK', '1')
    monkeypatch.setattr(u, 'keychain_locked', lambda **kw: False)
    for p in [tmp_path, tmp_path / 'profiles' / 'alpha', tmp_path / 'profiles' / 'beta']:
        p.mkdir(parents=True, exist_ok=True)
        (p / '.claude.json').write_text(json.dumps({'oauthAccount': {'emailAddress': 'test@example.com'}}))
    b = tmp_path / 'bin'; b.mkdir()
    fake_cli(tmp_path)
    monkeypatch.setenv('PATH', str(b) + os.pathsep + os.environ['PATH'])
    return tmp_path


def fake_cli(home, sleep=0):
    fake = home / 'bin' / 'claude'
    fake.write_text('#!/bin/sh\nprintf "%s\\n" "${CLAUDE_CONFIG_DIR:-default}" >> "$HOME/calls"\n'
                    + (f'sleep {sleep}\n' if sleep else '')
                    + 'printf "Current week (all models): 19%% used\\n"\n')
    fake.chmod(0o755)


def calls(home):
    try:
        return (home / 'calls').read_text().splitlines()
    except OSError:
        return []


# ── D. 세션 한도 항목이 없는 계정 ─────────────────────────────────────────────
def test_스냅숏_목록에_session_이_없으면_한도_없음_표식(tmp_path):
    (tmp_path / '.claude.json').write_text(json.dumps(snapshot([WEEKLY, SCOPED])))
    row, _ = u.native_cache(str(tmp_path))
    assert row[2] == '' and u.no_session(row) and row[6] == 'ok'
    assert u.normalize(row) == row                                   # 멱등 — 표식이 사라지지 않는다


def test_session_항목이_있거나_옛_형식이면_표식_없음(tmp_path):
    for limits in ([WEEKLY, {'kind': 'session', 'percent': None, 'resets_at': None}],       # 항목은 있는데 값을 모름
                   [WEEKLY, {'kind': 'session', 'percent': 0, 'resets_at': None}]):          # Team: 안 쓴 창도 항목을 준다
        (tmp_path / '.claude.json').write_text(json.dumps(snapshot(limits)))
        assert not u.no_session(u.native_cache(str(tmp_path))[0])
    (tmp_path / '.claude.json').write_text(json.dumps(snapshot(legacy={'seven_day': {'utilization': 31, 'resets_at': FAR}})))
    row, _ = u.native_cache(str(tmp_path))
    assert row[0] == '31' and row[2] == '' and not u.no_session(row)   # 옛 형식의 빈칸은 진짜 모름


def test_값이_있는_세션에는_표식이_남지_않는다():
    r = meta_row(s=12, sess_reset=time.time() + 3600, no_session=True)
    assert r[2] == '12' and not u.no_session(r) and u.NO_SESSION not in u.note_parts(r)[1]


def test_usage_글_파싱_줄은_같은_조회의_스냅숏으로_표식을_보충하고_캐시_파일에_남는다(home, monkeypatch):
    (home / '.claude.json').write_text(json.dumps(snapshot([WEEKLY, SCOPED])))
    monkeypatch.setattr(u, 'fetch', lambda *a, **k: 'Current week (all models): 31% used\nCurrent week (Fable): 46% used\n')
    assert not u.no_session(u.parse(u.fetch('')).split('\t'))          # 글만으로는 모른다
    line_ = u.probe('', tries=1)
    assert u.no_session(line_.split('\t'))
    u.save('', line_)
    row, _ = u.read_cache('')
    assert u.no_session(row) and row[5] == '46'
    # 스냅숏에 session 항목이 있으면 보충하지 않는다
    (home / '.claude.json').write_text(json.dumps(snapshot([WEEKLY, {'kind': 'session', 'percent': None, 'resets_at': None}])))
    assert not u.no_session(u.probe('', tries=1).split('\t'))


def test_menu_병합_경로도_표식을_전한다(home, monkeypatch):
    monkeypatch.setattr(u, 'start_refresh', lambda d: None)
    (home / '.claude.json').write_text(json.dumps(snapshot([WEEKLY], age=200)))
    old = ['19', '', '', '', '', '', 'ok', '', '', '10080', '300', '']       # 표식을 모르던 때 쓴 캐시 파일(더 새것)
    u.set_metadata(old, {'observed': time.time() - 10, 'resets': {'weekly': time.time() + 86400}})
    u.save('', '\t'.join(old))
    row = u.menu('').split('\t')
    assert row[0] == '19' and u.no_session(row)


def test_menu_병합은_반대_증거로_표식을_지운다(home, monkeypatch, tmp_path):
    # 리뷰 2026-11-27: 병합이 표식을 더하기만 했다. 스냅숏에 session 항목이 있으면(percent 가 null 이어도) 그 계정에는
    # 5시간 한도가 있다 — 더 새 캐시 줄의 '한도 없음' 표식을 지워 모름('리셋됨·추정')으로 돌린다.
    monkeypatch.setattr(u, 'start_refresh', lambda d: None)
    (home / '.claude.json').write_text(json.dumps(snapshot([WEEKLY, {'kind': 'session', 'percent': None, 'resets_at': None}], age=200)))
    u.save('', '\t'.join(meta_row(19, no_session=True, age=10)))
    assert u.no_session(u.read_cache('')[0])                             # 캐시 파일 자체에는 표식이 있다
    row = u.menu('').split('\t')
    assert row[0] == '19' and row[2] == '' and not u.no_session(row)
    out, _ = render(tmp_path, [('claude:alpha', row)])
    assert '리셋됨 · 추정' in out and '한도 없음' not in out
    # 옛 형식 스냅숏은 판정이 없다 — 표식을 건드리지 않는다
    (home / '.claude.json').write_text(json.dumps(snapshot(legacy={'seven_day': {'utilization': 31, 'resets_at': FAR}}, age=200)))
    assert u.no_session(u.menu('').split('\t'))
    # 스냅숏이 세션 값을 주면 값이 이긴다
    (home / '.claude.json').write_text(json.dumps(snapshot([WEEKLY, {'kind': 'session', 'percent': 7, 'resets_at': FAR}], age=200)))
    row = u.menu('').split('\t')
    assert row[2] == '7' and not u.no_session(row)


def test_같은_조회의_스냅숏에_session_항목이_있으면_글_파싱_줄에_표식이_없다(home, monkeypatch):
    (home / '.claude.json').write_text(json.dumps(snapshot([WEEKLY, {'kind': 'session', 'percent': None, 'resets_at': None}])))
    monkeypatch.setattr(u, 'fetch', lambda *a, **k: 'Current week (all models): 31% used\n')
    row = u.probe('', tries=1).split('\t')
    assert not u.no_session(row) and u.note_parts(row)[1].get(u.NO_SESSION) is False


# ── 캐시 파일은 조회한 계정의 것일 때만 쓴다 ─────────────────────────────────
def login(path, uuid):
    (path / '.claude.json').write_text(json.dumps({'oauthAccount': {'emailAddress': 'test@example.com', 'accountUuid': uuid}}))


def test_캐시_파일에는_계정_원문_대신_짧은_해시가_남는다(home):
    login(home, 'synthetic-account-uuid-1')
    u.save('', '\t'.join(meta_row(80)))
    text = Path(u.cache_path('')).read_text()
    assert 'synthetic-account-uuid-1' not in text and 'test@example.com' not in text
    acct = u.note_parts(text.strip('\n').split('\t'))[1][u.ACCOUNT]
    assert acct == u.account_id('') and len(acct) == 12
    assert u.read_cache('')[0][0] == '80'


def test_계정을_바꾸면_이전_계정의_캐시_파일을_쓰지_않는다(home, monkeypatch):
    monkeypatch.setattr(u, 'start_refresh', lambda d: None)
    login(home, 'synthetic-account-uuid-1')
    u.save('', '\t'.join(meta_row(80, model=('Fable', 90))))
    assert u.best_cache('', model_only=True)[0][5] == '90'
    login(home, 'synthetic-account-uuid-2')                              # 같은 프로필에서 다른 계정으로 로그인
    assert u.read_cache('') == (None, None)
    assert u.best_cache('') == (None, None) and u.best_cache('', model_only=True) == (None, None)
    assert u.menu('').split('\t')[11] == 'refreshing'                    # 이전 계정 값을 그리지 않는다
    u.refresh_all(min_age=600)                                           # 주기 작업도 '신선한 값'으로 치지 않고 다시 조회한다
    assert calls(home)[0] == 'default' and u.read_cache('')[0][0] == '19'


def test_식별값_없는_옛_캐시는_계정을_아는_프로필에서_쓰지_않는다(home):
    login(home, 'synthetic-account-uuid-1')
    u.write_cache('', '\t'.join(meta_row(80)))                           # 식별값을 남기기 전 형식
    assert u.read_cache('') == (None, None)
    (home / '.claude.json').write_text(json.dumps({'oauthAccount': {'emailAddress': 'test@example.com'}}))
    assert u.read_cache('')[0][0] == '80'                                # 지금 계정을 알 수 없으면 대조할 것이 없다(옛 동작)
    u.write_cache('', '\t'.join(['', '', '', '', '', '', 'nologin', '', '', '', '', '']))
    login(home, 'synthetic-account-uuid-1')
    assert u.read_cache('')[0][6] == 'nologin'                           # 수치 없는 줄은 대조 대상이 아니다


@pytest.mark.parametrize('view', ['graph', 'table'])
def test_메뉴는_한도_없음을_숫자_대신_줄표로_그린다(tmp_path, view):
    out, _ = render(tmp_path, [('claude:alpha', meta_row(40, no_session=True))], view)
    l = line(out, 'alpha')
    assert '5시간 한도 없음' in l and ' 60%' in l and '100%' not in l
    assert re.search(r'-\s+5시간 한도 없음', l)                          # 숫자 자리에 '-'
    assert '추정' not in out and '미보고' not in out and '새 창' not in out


def test_표식_없는_빈칸은_추정_표시_그대로(tmp_path):
    out, _ = render(tmp_path, [('claude:alpha', meta_row(40))])
    assert '리셋됨 · 추정' in line(out, 'alpha') and '한도 없음' not in out


def test_한도_없음_칸은_흐리게(tmp_path):
    lines = render_tty_raw(tmp_path, [('claude:alpha', meta_row(40, no_session=True))], 'graph', 'ko', 200)
    l = [x for x in lines if '5시간 한도 없음' in x][0]
    assert re.search(r'\033\[2m\s+-\033\[0m\033\[2m 5시간 한도 없음', l)


def render_tty_raw(tmp_path, accounts, view, lang, cols):
    """render_tty 와 같되 색 이스케이프를 남긴다."""
    import test_session_guess as g
    keep = g.plain
    g.plain = lambda s: s
    try:
        return g.render_tty(tmp_path, accounts, view, lang, cols)
    finally:
        g.plain = keep


def test_한도_없음_문구는_점점_짧아진다():
    for lang in ccp_i18n.LANGS:
        full, short, tiny = (ccp_i18n.t(k, lang) for k in ('sess_none_full', 'sess_none_short', 'sess_none_tiny'))
        assert all(NONE[lang] in c for c in (full, short, tiny))
        assert dw(tiny) <= dw(short) <= dw(full)


@pytest.mark.parametrize('lang', ccp_i18n.LANGS)
@pytest.mark.parametrize('view', ['table', 'graph'])
def test_좁은_화면에서도_한도_없음_글이_잘리지_않는다(tmp_path, view, lang):
    for cols in WIDTHS:
        lines = render_tty(tmp_path, [('claude:alpha', meta_row(40, no_session=True))], view, lang, cols)
        where = f'{lang} {view} {cols}열'
        sess = [l for l in lines if re.search(r' 60% .* - ', l)]         # 주간 남음 60% 와 세션 '-' 가 같이 있는 계정 줄
        assert len(sess) == 1 and NONE[lang] in sess[0].split(' - ', 1)[1].split('·')[0], where + ': ' + repr(sess)
        assert dw(sess[0]) <= cols - 1, where


def test_한도_없음은_추천_판단을_바꾸지_않는다(tmp_path):
    def rows(flag):
        return [('claude:alpha', meta_row(60, no_session=flag)),
                ('claude:beta', meta_row(30, s=95, sess_reset=time.time() + 6000)),
                ('claude:gamma', meta_row(30, no_session=flag))]
    assert render(tmp_path, rows(True))[1] == render(tmp_path, rows(False))[1] == '2\t0\n0\t0\n1\t0\nrec\t2\n'
    assert meta_row(60, no_session=True)[6] == 'ok'


# ── E. 끝난 세션 창 ──────────────────────────────────────────────────────────
def test_끝난_세션_창은_새_창으로_넘기고_다음_리셋을_지어내지_않는다():
    now = time.time()
    r = ['50', '', '81', '', 'Fable', '70', 'ok', '', '', '10080', '300', '']
    u.set_metadata(r, {'observed': now - 400, 'resets': {'weekly': now - 60, 'session': now - 300, 'model': now + 3600}})
    n = u.normalize(r, now=now)
    assert (n[2], n[3], n[8]) == ('0', '', '')                         # 세션: 0%, 남은 분·시각 없음
    assert (n[0], n[1]) == ('0', '10079')                              # 주간: 7일 주기로 굴린다
    meta = u.note_parts(n)[1]
    assert meta['resets']['session'] is None and meta['estimated'] == ['session', 'weekly']
    assert '추정' in u.display_note(n, lang='ko')
    assert u.normalize(n, now=now) == n and u.normalize(n, now=now + 6 * 3600)[2:4] == ['0', '']   # 멱등, 시간이 더 지나도 같다
    assert u.roll_window(81, now - 300, 300, now, periodic=False) == (0, None, True)
    assert u.roll_window(81, now + 300, 300, now, periodic=False) == (81, now + 300, False)


@pytest.mark.parametrize('view', ['graph', 'table'])
def test_끝난_세션_창은_메뉴에_새_창과_추정_표시로(tmp_path, view):
    out, _ = render(tmp_path, [('claude:alpha', meta_row(40, s=81, sess_reset=time.time() - 300, age=400))], view)
    l = [x for x in out.splitlines() if 'alpha' in x and '새 창' in x][0]
    assert '100%' in l and '리셋 지남 · 추정' in out
    assert ' 뒤' not in l.split('새 창')[1].split('리셋 지남')[0] and '~' not in l      # '4시간55분 뒤' 같은 가짜 리셋이 없다


# ── B. 메뉴 신선도 ───────────────────────────────────────────────────────────
def test_menu_기본은_기다리지_않는다(home, monkeypatch):
    assert inspect.signature(u.menu).parameters['wait'].default == 0     # fleet-pick·fleet-report 는 인자 없이 부른다
    (home / '.claude.json').write_text(json.dumps(snapshot([WEEKLY], age=300)))
    asked = []
    monkeypatch.setattr(u, 'start_refresh', lambda d: asked.append(d))
    monkeypatch.setattr(u.subprocess, 'Popen', lambda *a, **k: pytest.fail('기다리지 않는 메뉴는 조회를 띄우지 않는다'))
    assert u.menu('').split('\t')[0] == '31'
    assert asked == [''] and os.path.exists(u.request_path()) and calls(home) == []


def test_menu_wait_는_묵은_값을_그_자리에서_조회해_돌려준다(home, monkeypatch):
    (home / '.claude.json').write_text(json.dumps(snapshot([WEEKLY], age=300)))
    monkeypatch.setattr(u, 'start_refresh', lambda d: pytest.fail('지금 값을 받았으면 뒤 갱신을 청하지 않는다'))
    row = u.menu('', wait=20).split('\t')
    assert row[0] == '19' and calls(home) == ['default']
    assert not os.path.exists(u.request_path())
    assert u.menu('', wait=20).split('\t')[0] == '19' and calls(home) == ['default']    # 60초 안 된 값은 다시 조회하지 않는다


def test_menu_wait_신선한_값은_조회하지_않는다(home, monkeypatch):
    (home / '.claude.json').write_text(json.dumps(snapshot([WEEKLY], age=30)))
    monkeypatch.setattr(u.subprocess, 'Popen', lambda *a, **k: pytest.fail('60초 안 된 값은 조회하지 않는다'))
    assert u.menu('', wait=20).split('\t')[0] == '31'


def test_menu_wait_상한을_넘기면_캐시_값을_쓰고_뒤_갱신을_청한다(home, monkeypatch):
    fake_cli(home, sleep=2)
    (home / '.claude.json').write_text(json.dumps(snapshot([WEEKLY], age=300)))
    asked = []
    monkeypatch.setattr(u, 'start_refresh', lambda d: asked.append(d))
    began = time.monotonic()
    row = u.menu('', wait=0.3).split('\t')
    assert row[0] == '31' and time.monotonic() - began < 1.8
    assert asked == [''] and os.path.exists(u.request_path())
    # 조회는 죽지 않고 마저 끝나 캐시에 남는다 — 느린 Mac 에서 매번 버려지지 않게
    for _ in range(100):
        cached, _age = u.read_cache('')
        if cached is not None:
            break
        time.sleep(0.1)
    assert cached is not None and cached[0] == '19'


def test_menu_wait_60초_재시도_간격과_프로필_락을_지킨다(home, monkeypatch):
    (home / '.claude.json').write_text(json.dumps(snapshot([WEEKLY], age=300)))
    monkeypatch.setattr(u, 'start_refresh', lambda d: None)
    lock = Path(u.cache_path('') + '.lock'); lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(str(time.time()))                                  # 방금 시도함
    assert u.menu('', wait=20).split('\t')[0] == '31' and calls(home) == []
    lock.write_text('0')
    import fcntl
    with lock.open('a+') as held:                                      # 주기 작업이 지금 이 프로필을 조회 중
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        began = time.monotonic()
        assert u.menu('', wait=0.5).split('\t')[0] == '31' and calls(home) == []
        assert 0.4 < time.monotonic() - began < 3                      # 새로 띄우지 않고 그 조회가 끝나기를 상한까지 기다린다


def test_menu_wait_키체인이_잠겼으면_조회하지_않는다(home, monkeypatch):
    monkeypatch.setattr(u, 'keychain_locked', lambda **kw: True)
    monkeypatch.setattr(u.subprocess, 'Popen', lambda *a, **k: pytest.fail('잠긴 키체인 아래에서는 claude 를 띄우지 않는다'))
    assert u.menu('', wait=20).split('\t')[11] == 'keychain-locked'


def test_명령줄_menu_는_셋째_인자만큼_기다린다(home):
    (home / '.claude.json').write_text(json.dumps(snapshot([WEEKLY], age=300)))
    env = dict(os.environ)
    out = subprocess.run([sys.executable, str(ROOT / 'ccp_usage.py'), 'menu', '', '0'], env=env, text=True, capture_output=True).stdout
    assert out.split('\t')[0] == '31'
    out = subprocess.run([sys.executable, str(ROOT / 'ccp_usage.py'), 'menu', ''], env=env, text=True, capture_output=True).stdout
    assert out.split('\t')[0] == '31'                                  # 인자가 없으면 전처럼 기다리지 않는다
    time.sleep(0.5)                                                    # (뒤 갱신 보조 경로가 띄운 조회가 있으면 끝나게 둔다)
    Path(u.cache_path('') + '.lock').write_text('0'); Path(u.cache_path('')).unlink(missing_ok=True)
    out = subprocess.run([sys.executable, str(ROOT / 'ccp_usage.py'), 'menu', '', '20'], env=env, text=True, capture_output=True).stdout
    assert out.split('\t')[0] == '19'


@pytest.mark.parametrize('lang,text', [('ko', '5분 전 값'), ('en', '5 min ago'), ('ja', '5分前の値'), ('zh', '5分钟前的值')])
@pytest.mark.parametrize('view', ['graph', 'table'])
def test_2분_넘게_묵은_값에는_몇_분_전_값인지_붙는다(tmp_path, lang, text, view):
    out, _ = render(tmp_path, [('claude:alpha', meta_row(40, s=10, sess_reset=time.time() + 6000, age=5 * 60 + 5))], view, lang)
    assert text in line(out, 'alpha')


def test_나이_표시는_신선한_값과_낡은_값_추정에는_붙지_않는다(tmp_path):
    fresh = meta_row(40, s=10, sess_reset=time.time() + 6000, age=100)
    assert '전 값' not in render(tmp_path, [('claude:alpha', fresh)])[0]
    stale = meta_row(40, s=10, sess_reset=time.time() + 6000, age=u.STALE_AFTER + 60)
    out = render(tmp_path, [('claude:alpha', stale)])[0]
    assert '낡은 값' in out and '전 값' not in out
    est = meta_row(40, s=10, sess_reset=time.time() - 60, age=300)
    out = render(tmp_path, [('claude:alpha', est)])[0]
    assert '추정' in out and '전 값' not in out
    old = meta_row(40, s=10, sess_reset=time.time() + 6000, age=300)
    assert '전 값' not in u.display_note(old, lang='ko')               # fleet-report 의 note 는 전과 같다
    assert u.display_note(old, lang='ko', show_age=True) == '5분 전 값'


# ── C. 상태줄 ────────────────────────────────────────────────────────────────
NOW = time.time()


def statusline(tmp_path, limits, cache=None, conf='', lang='ko', bg=False):
    (tmp_path / 'statusline.conf').write_text(('' if bg else 'model_quota_bg = no\n') + 'bar = 0\nsegments = quota\n' + conf)
    if cache is not None:
        (tmp_path / 'cache').mkdir(exist_ok=True)
        (tmp_path / 'cache' / 'usage-default.tsv').write_text('\t'.join(cache) + '\n')
    env = dict(os.environ, CCP_CONFIG_DIR=str(tmp_path), CCP_LANG=lang, HOME=str(tmp_path))
    env.pop('CLAUDE_CONFIG_DIR', None); env.pop('CCP_STATUSLINE_TEST_NO_BG', None)
    payload = json.dumps({"rate_limits": limits} if limits is not None else {})
    return subprocess.run([sys.executable, str(ROOT / 'ccp_statusline.py')], input=payload, env=env,
                          text=True, capture_output=True, check=True).stdout


def week(used, reset):
    return {"used_percentage": used, "resets_at": reset}


def test_상태줄_five_hour_키가_없으면_5h_없음(tmp_path):
    out = statusline(tmp_path, {"seven_day": week(38, NOW + 2 * 86400)})
    seg = out.split('  ')[-1]
    assert plain(out) == '주 38%  5h 없음' and seg == '\033[2m5h 없음\033[0m'
    assert plain(statusline(tmp_path, {"seven_day": week(38, NOW + 86400)}, conf='labels = full\n')).endswith('세션 없음')
    for lang, text in (('en', '5h none'), ('ja', '5h なし'), ('zh', '5h 无')):
        assert plain(statusline(tmp_path, {"seven_day": week(38, NOW + 86400)}, lang=lang)).endswith(text)
    assert '추정' not in out and '0%' not in plain(out)


def test_상태줄_캐시가_한도_없음을_확정하면_빈_five_hour_도_없음(tmp_path):
    cache = meta_row(38, no_session=True, weekly_reset=NOW + 2 * 86400)
    out = plain(statusline(tmp_path, {"seven_day": week(38, NOW + 2 * 86400), "five_hour": {}}, cache))
    assert out == '주 38%  5h 없음'
    assert plain(statusline(tmp_path, None, cache)) == '주 38%  5h 없음'      # 첫 응답 전에도 캐시 값으로 그린다


def test_상태줄_끝난_세션_창은_가짜_리셋_없이_0퍼센트_추정(tmp_path):
    limits = {"seven_day": week(38, NOW + 86400), "five_hour": week(70, NOW - 120)}
    out = plain(statusline(tmp_path, limits, conf='show_reset = yes\nbar = 6\n'))
    assert out.endswith('5h ░░░░░░ 0% · 리셋 지남 · 추정') and out.count('↻') == 1 and '┃' not in out.split('5h')[1]


@pytest.mark.parametrize('live,cached,shown', [
    ((11, 0), (12, 20), 12),            # 같은 창(리셋 시각 20초 차이): 큰 쪽 — 쉬던 세션의 stdin 이 뒤처진다
    ((14, 0), (12, -30), 14),           # 같은 창: stdin 이 더 크면 stdin
    ((80, 0), (3, 7 * 86400), 3),       # 캐시의 리셋이 더 뒤: 창이 넘어갔다
    ((5, 7 * 86400), (90, 0), 5),       # stdin 의 리셋이 더 뒤: stdin
])
def test_상태줄_주간은_stdin_과_캐시를_합친다(tmp_path, live, cached, shown):
    base = NOW + 2 * 86400
    cache = meta_row(cached[0], weekly_reset=base + cached[1], age=30)
    out = plain(statusline(tmp_path, {"seven_day": week(live[0], base + live[1]), "five_hour": week(1, NOW + 3600)}, cache))
    assert out.startswith(f'주 {shown}%')


def test_상태줄은_이전_계정의_캐시를_지금_값과_합치지_않는다(tmp_path):
    # 리뷰 2026-11-27 재현: 같은 프로필에서 계정을 바꾸자 이전 계정 캐시(80%)가 지금 값(11%)을 덮었다.
    base = NOW + 2 * 86400
    limits = {"seven_day": week(11, base), "five_hour": week(1, NOW + 3600)}
    cfg = tmp_path / 'cfg'; cfg.mkdir()
    login(tmp_path, 'synthetic-account-uuid-1')
    env = dict(os.environ, HOME=str(tmp_path), CCP_CONFIG_DIR=str(cfg)); env.pop('CLAUDE_CONFIG_DIR', None)
    stamp = ("import sys, ccp_usage as u; u.save('', sys.stdin.read())")
    row = meta_row(80, s=70, sess_reset=NOW + 3600, weekly_reset=base, model=('Fable', 90), age=30)
    subprocess.run([sys.executable, '-c', stamp], input='\t'.join(row), env=env, text=True, check=True, cwd=str(ROOT))
    (cfg / 'statusline.conf').write_text('model_quota_bg = no\nbar = 0\nsegments = quota\n')

    def draw():
        return plain(subprocess.run([sys.executable, str(ROOT / 'ccp_statusline.py')], input=json.dumps({"rate_limits": limits}),
                                    env=dict(env, CCP_LANG='ko'), text=True, capture_output=True, check=True).stdout)

    assert draw() == '주 80%  5h 70%  Fable 90%'                         # 같은 계정: 합친다
    login(tmp_path, 'synthetic-account-uuid-2')
    assert draw() == '주 11%  5h 1%'                                     # 다른 계정: stdin 그대로, 이전 계정의 Fable 도 없음


def test_상태줄_낡거나_추정인_캐시보다_stdin_이_우선(tmp_path):
    base = NOW + 2 * 86400
    limits = {"seven_day": week(11, base), "five_hour": week(1, NOW + 3600)}
    stale = meta_row(50, weekly_reset=base, age=u.STALE_AFTER + 60)
    assert plain(statusline(tmp_path, limits, stale)).startswith('주 11%')
    est = meta_row(50, s=9, sess_reset=NOW - 60, weekly_reset=base, age=300)        # 세션이 리셋을 지나 줄 전체가 추정
    assert plain(statusline(tmp_path, limits, est)).startswith('주 11%')


def test_상태줄_5h_도_합친다(tmp_path):
    base = NOW + 2 * 86400
    sess = NOW + 3 * 3600
    cache = meta_row(12, s=40, sess_reset=sess + 10, weekly_reset=base, age=30)
    out = plain(statusline(tmp_path, {"seven_day": week(12, base), "five_hour": week(33, sess)}, cache))
    assert out == '주 12%  5h 40%'                                       # 같은 창: 큰 쪽
    out = plain(statusline(tmp_path, {"seven_day": week(12, base), "five_hour": week(95, NOW - 600)}, cache))
    assert out == '주 12%  5h 40%'                                       # stdin 의 창은 끝났고 캐시가 지금 창을 안다
    fresh = meta_row(12, s=0, weekly_reset=base, age=30)                 # 캐시: 안 열린 창(0%, 리셋 없음)
    out = plain(statusline(tmp_path, {"seven_day": week(12, base), "five_hour": week(33, sess)}, fresh))
    assert out == '주 12%  5h 33%'                                       # 리셋 시각이 있는 쪽이 지금 창이다


def test_상태줄은_ttl_보다_묵은_캐시에_프로필_갱신_요청을_남긴다(tmp_path):
    limits = {"seven_day": week(12, NOW + 86400)}

    def asked(name, age, conf='', bg=True):
        # 단계마다 새 설정 폴더 — 앞 단계가 띄운 뒤 갱신(가짜 HOME 이라 미로그인으로 끝난다)의 60초 보호에 걸리지 않게
        cfg = tmp_path / name; cfg.mkdir()
        statusline(cfg, limits, meta_row(12, model=('Fable', 46), age=age), conf=conf, bg=bg)
        request = cfg / 'cache' / 'refresh-request-default'
        return request.read_text().split() if request.exists() else None

    assert asked('fresh', 200) is None                                   # 기본 ttl 5분: 200초 묵은 값은 그대로
    when, max_age = asked('short', 200, 'model_quota_ttl = 2\n')
    assert abs(float(when) - time.time()) < 30 and float(max_age) == 120
    assert float(asked('default', 400)[1]) == 300                        # 기본 5분
    assert asked('off', 400, bg=False) is None                           # model_quota_bg = no


def _later(monkeypatch, seconds):
    real = time.time
    monkeypatch.setattr(u.time, 'time', lambda: real() + seconds)


def test_프로필_요청은_그_프로필만_그_기준으로_조회한다(home, monkeypatch):
    alpha = str(home / 'profiles/alpha')
    u.refresh_all(min_age=600)
    assert len(calls(home)) == 3
    _later(monkeypatch, 200)
    assert u.request_profile_refresh(alpha, 120)
    u.refresh_all(min_age=600)
    assert calls(home)[3:] == [alpha]                                    # 다른 프로필은 10분 기준 그대로
    assert not os.path.exists(u._profile_request_path(alpha))
    u.refresh_all(min_age=600)
    assert len(calls(home)) == 4


def test_프로필_요청은_기준보다_새_값은_건너뛴다(home, monkeypatch):
    alpha = str(home / 'profiles/alpha')
    u.refresh_all(min_age=600)
    _later(monkeypatch, 200)
    assert u.request_profile_refresh(alpha, 300)                         # 200초 묵은 값, 기준 300초
    u.refresh_all(min_age=600)
    assert len(calls(home)) == 3


def test_프로필_요청과_메뉴_요청은_서로_덮어쓰지_않는다(home, monkeypatch):
    alpha = str(home / 'profiles/alpha')
    u.refresh_all(min_age=600)
    _later(monkeypatch, 90)
    u.request_refresh()                                                  # 메뉴: 60초 넘게 묵은 값을 전부
    _later(monkeypatch, 110)
    assert u.request_profile_refresh(alpha, 120)
    assert os.path.exists(u.request_path()) and os.path.exists(u._profile_request_path(alpha))
    assert u.request_path() != u._profile_request_path(alpha)
    u.refresh_all(min_age=600)
    assert len(calls(home)) == 6                                         # 메뉴 요청이 전 프로필을 다시 조회했다


def test_프로필_요청은_60초_보호와_유효_기간을_지킨다(home, monkeypatch):
    alpha = str(home / 'profiles/alpha')
    u.refresh_all(min_age=600)
    assert not u.request_profile_refresh(alpha, 1)                       # 방금 조회한 프로필: 표식도 남기지 않는다
    _later(monkeypatch, 90)
    assert u.request_profile_refresh(alpha, 1)
    assert u.take_profile_request(alpha)[1] == u.MENU_MIN_AGE            # 기준은 60초 아래로 내려가지 않는다
    assert u.request_profile_refresh(alpha, 120)
    _later(monkeypatch, 90 + u.REQUEST_TTL + 60)
    u.refresh_all(min_age=600)                                           # 한참 묵은 요청은 버린다
    assert len(calls(home)) == 3 and not os.path.exists(u._profile_request_path(alpha))
