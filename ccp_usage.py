#!/usr/bin/env python3
"""claude 계정의 한도를 `/usage` 로 읽어 ccp 공용 TSV 한 줄로 낸다. 결과는 캐시에 남겨 상태줄이 같이 쓴다.

왜 /usage 인가: Claude Code 가 상태줄에 넘겨주는 rate_limits 에는 세션(5시간)·주간(전 모델)만 있고
**모델 전용 주간 한도(예: Fable)** 가 없다. 그건 /usage 출력에만 나온다. /usage 는 사용량 API 조회라
모델을 부르지 않는다(모델 턴 0 · 비용 0 — README 참조). 다만 3초쯤 걸리므로 상태줄은 매번 부르지 않고
캐시를 읽고, 오래됐으면 백그라운드에서 한 번 갱신한다.

TSV 12칸 (ccp_render.py · ccp_codex.py 와 같다):
  0 주간%  1 주간리셋(분)  2 세션%(API가 세션 한도를 안 주면 빈칸 — 메모의 no_session 표식이 있으면 '5시간 한도 없음', 없으면 '모름')
  3 세션리셋(분)  4 모델명  5 모델%
  6 상태(ok/stale/nologin/fail)  7 주간리셋시각  8 세션리셋시각  9 주간창(분)  10 세션창(분)  11 메모

명령:
  ccp_usage.py menu [프로필디렉터리] [초]    계정이 일치하는 스냅숏 표시 + 필요시 백그라운드 갱신. [초]를 주면 묵은 값은
                                             그 자리에서 조회해 그만큼까지 기다린다(zsh 메뉴: CCP_MENU_WAIT, 기본 5)
  ccp_usage.py probe [프로필디렉터리]        직접 조회 → stdout 한 줄 + 캐시 갱신 (진단용)
  ccp_usage.py refresh [프로필디렉터리]      조회 → 캐시만 갱신, 출력 없음 (상태줄이 백그라운드로 부른다)
  ccp_usage.py cache-path [프로필디렉터리]   그 프로필의 캐시 파일 경로
프로필 디렉터리를 비우면 기본 프로필(~/.claude.json).
"""
import datetime
import json
import os
import re
import subprocess
import sys
import time
import math
import fcntl
import hashlib
import tempfile

FIELDS = 12
MONTHS = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}

# 메모의 기계용 접미사. 12칸 계약은 유지하고 절대 시각(연도 포함)을 보존한다.
# observed는 파일을 다시 저장해도 실제 조회 시각이 새것으로 둔갑하지 않게 한다.
META = "ccp:v1:"
# 메타 표식: API 가 이 계정에 세션(5시간) 한도 항목 자체를 주지 않는다 = '5시간 한도 없음'.
# 2026-11-27 실측: Max 계열 계정은 한창 쓰는 중에도 limits 목록에 kind=session 이 없다(weekly_all·weekly_scoped 만).
# Team 계정은 안 쓴 창도 session 항목을 준다(percent 0, resets_at null). 그래서 '세션 빈칸 = 리셋 뒤 안 쓴 창'이 아니다.
# 표식이 없는 빈칸(옛 형식, percent null 등)은 여전히 '모름'이다.
NO_SESSION = "no_session"
# 메타: 이 값을 조회한 계정의 짧은 식별값(account_id). 캐시 파일에만 붙는다.
ACCOUNT = "acct"


def note_parts(row):
    note, sep, raw = row[11].partition(META)
    try:
        meta = json.loads(raw) if sep else {}
        if not isinstance(meta, dict):
            meta = {}
    except (ValueError, TypeError):
        meta = {}
    return note.rstrip(" |"), meta


def set_metadata(row, meta):
    note, _ = note_parts(row)
    row[11] = (note + " | " if note else "") + META + json.dumps(meta, separators=(",", ":"), sort_keys=True)


def _number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError):
        return None


def snap_minute(ts):
    """리셋 시각을 가까운 분으로 맞춘다.

    API 의 resets_at 은 경계에서 1초 안팎으로 흔들린다(…:59:59.83 ↔ …:00:00.27, 2026-11-19 실측).
    분 아래를 버리면 08:00 리셋이 '07:59' 로 찍히고, 같은 계정이 조회할 때마다 11:59 ↔ 12:00 을 오간다.
    """
    ts = _number(ts)
    return None if ts is None else float(round(ts / 60) * 60)


def align_resets(row, source):
    """/usage 글이 분 아래를 잘라 낸 리셋 시각을, 같은 창을 가리키는 스냅숏(초 단위) 값으로 되돌린다.

    글은 11:59:59.8 을 '11:59am' 으로 적어 초를 잃는다. 같은 조회가 남긴 스냅숏의 시각이 1분 안에 있으면
    같은 창이므로 그쪽(가까운 분으로 맞춘 값)을 쓴다. 더 다르면 다른 창이니 글 쪽을 그대로 둔다.
    """
    row = list(row)
    _, meta = note_parts(row)
    resets = dict(meta.get("resets") or {})
    exact = note_parts(source)[1].get("resets") or {}
    changed = False
    for name in ("weekly", "session", "model"):
        mine, theirs = _number(resets.get(name)), _number(exact.get(name))
        if mine is not None and theirs is not None and mine != theirs and abs(theirs - mine) <= 60:
            resets[name] = theirs
            changed = True
    # /usage 글에는 세션 줄이 없다는 것만 보여 '한도 없음'과 '모름'을 못 가린다 — 같은 조회의 스냅숏이 가려 준다.
    verdict = note_parts(source)[1].get(NO_SESSION)
    if not row[2] and isinstance(verdict, bool) and meta.get(NO_SESSION) is not verdict:
        meta[NO_SESSION] = verdict
        changed = True
    if not changed:
        return row
    meta["resets"] = resets
    set_metadata(row, meta)
    return normalize(row)


def no_session(row):
    """API 가 세션 한도 항목을 주지 않는 계정으로 확정된 줄인지(세션 칸이 비어 있고 표식이 있다)."""
    return not row[2] and bool(note_parts(row)[1].get(NO_SESSION))


def roll_window(used, reset, window_min, now=None, periodic=True):
    """지난 창은 0% 추정으로 넘긴다. 서버를 다시 조회한 값은 아니다.

    periodic=False(세션 5시간 창): 다음 리셋 시각을 지어내지 않는다. 5시간 창은 주기적이지 않다 — 다음 창은
    다음 첫 사용 때 열리고, 그 전에는 API 도 resets_at 을 null 로 준다(2026-11-27 실측). +5시간씩 굴리면
    '4시간55분 뒤' 같은 가짜 리셋 시각이 뜬다. 주간·모델 한도는 고정 7일 주기라 굴려도 맞다.
    """
    now = time.time() if now is None else now
    reset = _number(reset)
    estimated = reset is not None and reset <= now
    if estimated:
        if periodic:
            period = window_min * 60
            reset += (math.floor((now - reset) / period) + 1) * period
        else:
            reset = None
        if used is not None and used != "":
            used = 0
    return used, reset, estimated


def normalize(row, age=0, now=None):
    """Claude TSV의 유일한 시간 보정 경로. 입력은 바꾸지 않으며 반복 적용해도 같다.

    옛 캐시는 저장 시각 + 남은 분으로 절대 리셋을 복원한다. 모델 시각이 없으면
    보정 전 주간 시각을 사용한다. 관측되지 않은 세션(null)은 계속 빈칸이다.
    """
    now = time.time() if now is None else now
    row = list(row)
    if row[6] not in ("ok", "stale"):
        return row
    note, meta = note_parts(row)
    observed = _number(meta.get("observed"))
    if observed is None:
        observed = now - age
    resets = dict(meta.get("resets") or {})
    for name, index in (("weekly", 1), ("session", 3)):
        if _number(resets.get(name)) is None:
            minutes = _number(row[index])
            resets[name] = now - age + minutes * 60 if minutes is not None else None
    if _number(resets.get("model")) is None:
        resets["model"] = resets.get("weekly")
    estimated = set(meta.get("estimated") or [])
    for name, pct, minutes, stamp, window in (("weekly", 0, 1, 7, 10080), ("session", 2, 3, 8, 300), ("model", 5, None, None, 10080)):
        used, reset, rolled = roll_window(row[pct], resets.get(name), window, now, periodic=name != "session")
        resets[name] = reset
        row[pct] = str(used)
        if rolled and row[pct]:
            estimated.add(name)
        if minutes is not None and reset is not None:
            row[minutes] = str(max(0, round((reset - now) / 60)))
            row[stamp] = datetime.datetime.fromtimestamp(reset).strftime("%m/%d %H:%M")
        elif name == "session":
            # 리셋 시각이 없는 세션 = 아직 안 열린 창. 지난 창의 남은 분·시각을 남기지 않는다.
            row[minutes] = row[stamp] = ""
    # 세션 값이 있으면 '한도 없음' 표식은 거짓이다 — 값이 이긴다.
    if row[2] != "":
        meta.pop(NO_SESSION, None)
    if now - observed > STALE_AFTER or estimated:
        row[6] = "stale"
        if "cache " not in note:
            note = (note + " · " if note else "") + "cache " + datetime.datetime.fromtimestamp(observed).strftime("%m/%d %H:%M")
    row[11] = note
    meta.update(observed=observed, resets=resets, estimated=sorted(estimated))
    set_metadata(row, meta)
    return row


def model_reset(row, now=None):
    now = time.time() if now is None else now
    _, meta = note_parts(row)
    reset = _number((meta.get("resets") or {}).get("model"))
    if reset is None:
        return (int(row[1]) if row[1].lstrip("-").isdigit() else None), row[7]
    return max(0, round((reset - now) / 60)), datetime.datetime.fromtimestamp(reset).strftime("%m/%d %H:%M")


AGE_NOTE_AFTER = 120   # 초. 메뉴는 이보다 묵은 값에 'N분 전 값'을 붙인다(낡은 값 표시는 30분부터라 그 사이가 비어 있었다)


def display_note(row, lang=None, show_age=False, now=None):
    """화면용 메모. show_age 는 메뉴 렌더러만 켠다 — fleet-report 의 note 는 전과 같다."""
    from ccp_i18n import t
    note, meta = note_parts(row)
    parts = []
    if meta.get("estimated"):
        parts.append(t("usage_estimated", lang))
    elif row[6] == "stale":
        parts.append(t("usage_stale", lang))
    elif show_age and row[6] == "ok":
        observed = _number(meta.get("observed"))
        age = None if observed is None else (time.time() if now is None else now) - observed
        if age is not None and age > AGE_NOTE_AFTER:
            parts.append(t("usage_age", lang, n=int(age // 60)))
    if note:
        parts.append(note)
    return " · ".join(parts)


def config_dir():
    return os.environ.get("CCP_CONFIG_DIR") or os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "ccp")


def profile_name(profile_dir):
    return os.path.basename(profile_dir.rstrip("/")) if profile_dir else "default"


def cache_path(profile_dir):
    return os.path.join(config_dir(), "cache", f"usage-{profile_name(profile_dir)}.tsv")


def probe_dir():
    """/usage 프로브를 돌릴 전용 빈 디렉터리.

    Claude Code 는 실행된 cwd 마다 ~/.claude/projects/<cwd슬러그>/ 에 세션 기록을 남긴다.
    프로브를 홈에서 돌리면 그 기록이 홈의 프로젝트 디렉터리에 쌓인다 — 계정 수 × 10분마다
    한 개씩이라 수백 개가 된다. /resume 은 그걸 entrypoint=sdk-cli 로 걸러 보여주지는 않지만,
    목록을 열 때마다 전부 읽어야 해서 느려지고 디스크만 먹는다. 그래서 전용 폴더에서 돌린다.
    """
    d = os.path.join(config_dir(), "probe")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        return os.path.expanduser("~")
    return d


def auth_file(profile_dir):
    # 기본 프로필의 설정은 ~/.claude.json(홈 바로 아래)이다. CLAUDE_CONFIG_DIR=~/.claude 로 부르면 못 찾는다.
    return os.path.join(profile_dir, ".claude.json") if profile_dir else os.path.expanduser("~/.claude.json")


def keychain_locked(deadline=None):
    """macOS 에서 로그인 키체인을 열 수 없는 맥락인지 — SSH 세션, 데스크톱 세션 밖에서 띄운 launchd 작업 등.

    거기서 claude 를 띄우면 키체인 대신 <프로필>/.credentials.json 에 토큰을 돌린다. 그러면 파일과 키체인의
    refresh 토큰이 어긋나고, 다음에 어느 한쪽이 갱신을 시도할 때 서버가 토큰 묶음을 통째로 무효화해
    멀쩡하던 로그인까지 끊긴다(실제로 12시간마다 SSH 로 도는 점검이 이 길을 밟았다). 그래서 잠긴 맥락에서는
    claude 를 띄우지 않는다. `security` 가 "User interaction is not allowed" 를 낼 때만 잠김으로 본다 —
    키체인 파일이 없거나 다른 오류면 평소처럼 진행한다. 알고 하는 거면 CCP_SKIP_KEYCHAIN_CHECK=1.
    """
    timeout = 5 if deadline is None else min(5, deadline - time.monotonic())
    if timeout <= 0:
        return True  # 검사 예산도 없으면 Claude를 띄우지 않는다.
    if sys.platform != "darwin" or os.environ.get("CCP_SKIP_KEYCHAIN_CHECK") == "1":
        return False
    kc = os.path.join(os.environ.get("HOME") or os.path.expanduser("~"), "Library/Keychains/login.keychain-db")
    if not os.path.exists(kc):
        return False
    try:
        r = subprocess.run(["security", "show-keychain-info", kc], capture_output=True, text=True, timeout=timeout)
    except Exception:
        return False
    return r.returncode != 0 and "interaction is not allowed" in ((r.stderr or "") + (r.stdout or "")).lower()


_ACCOUNT_MEMO = {}


def account_id(profile_dir):
    """이 프로필에 지금 로그인된 계정의 짧은 식별값(accountUuid 의 해시 앞 12자). 모르면 None.

    캐시 파일에는 원문 대신 이것만 남긴다. 같은 프로필에서 계정을 바꾸면 값이 달라져 이전 계정의 캐시를 가려낸다.
    상태줄이 렌더마다 부르므로 파일이 안 바뀌었으면 다시 읽지 않는다.
    """
    path = auth_file(profile_dir)
    try:
        st = os.stat(path)
        key = (path, st.st_mtime_ns, st.st_size)
        if key not in _ACCOUNT_MEMO:
            with open(path) as fh:
                uuid = (json.load(fh).get("oauthAccount") or {}).get("accountUuid")
            _ACCOUNT_MEMO.clear()
            _ACCOUNT_MEMO[key] = hashlib.sha256(str(uuid).encode()).hexdigest()[:12] if uuid else None
        return _ACCOUNT_MEMO[key]
    except (OSError, ValueError, AttributeError):
        return None


def logged_in(profile_dir):
    try:
        return bool((json.load(open(auth_file(profile_dir))).get("oauthAccount") or {}).get("emailAddress"))
    except Exception:
        return False


def _parse_reset(text, now):
    # print 모드 형식: 'resets Sep 8 at 1:19am (Asia/Seoul)'
    #   정각이면 분 생략('11pm'), 연도가 바뀌면 'Jan 2, 2027 at 1:19am' 처럼 연도가 붙는다.
    m = re.search(r"resets ([A-Z][a-z]{2}) (\d+)(?:, (\d{4}))? at (\d+)(?::(\d+))?(am|pm)", text)
    if not m:
        return None
    mo, d, yr = MONTHS.get(m.group(1), 0), int(m.group(2)), m.group(3)
    h, mi, ap = int(m.group(4)), int(m.group(5) or 0), m.group(6)
    if ap == "pm" and h != 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    try:
        dt = datetime.datetime(int(yr) if yr else now.year, mo, d, h, mi)
    except ValueError:
        return None
    # 연도 없는 7일/5시간 리셋은 현재와 가까운 연도로 본다(연말 양방향).
    if not yr and (now - dt).days > 180:
        dt = dt.replace(year=now.year + 1)
    elif not yr and (dt - now).days > 180:
        dt = dt.replace(year=now.year - 1)
    return dt


def parse(text, now=None):
    """/usage 출력 → TSV 한 줄. 순수 함수 — 테스트 대상."""
    now = now or datetime.datetime.now()

    def row(pat):
        m = re.search(pat + r"([^\n]*)", text)
        if not m:
            return None, None
        line = m.group(1)
        pc = re.search(r"(\d+)% used", line)
        return (int(pc.group(1)) if pc else None), _parse_reset(line, now)

    w, wdt = row(r"Current week \(all models\):")
    s, sdt = row(r"Current session:")
    mm = re.search(r"Current week \((?!all models)([^)]+)\):([^\n]*)", text)
    mn = mp = mdt = None
    if mm:
        mn = mm.group(1)
        pc = re.search(r"(\d+)% used", mm.group(2))
        mp = int(pc.group(1)) if pc else None
        mdt = _parse_reset(mm.group(2), now)

    # 분은 반올림 — 버림이면 '1:19am 리셋'이 22:37에 2시간41분으로 나와 1분 어긋나 보인다.
    def mins(dt):
        return "" if dt is None else str(max(int(round((dt - now).total_seconds() / 60)), 0))

    def stamp(dt):
        return "" if dt is None else dt.strftime("%m/%d %H:%M")

    def num(v):
        return "" if v is None else str(v)

    if w is None and s is None:
        return "\t".join([""] * 6 + ["fail"] + [""] * 5)
    # claude 는 7일/5시간 창 고정. 뒤 세 칸은 codex 와 형식을 맞추려고 붙인다.
    # 세션 줄이 없으면 빈칸으로 둔다 = '미보고'. 2026-11-07: 쓰고 있는 계정(imok)에도 API 가 세션 항목을 아예 안 줬는데
    # 그걸 0% 로 꾸미니 "새 창 · 5시간 전부 남음" 으로 떠서 틀렸다. 렌더러가 '세션 미보고' 로 적는다(조회 실패와 다른 글).
    result = [num(w), mins(wdt), num(s), mins(sdt), mn or "", num(mp), "ok", stamp(wdt), stamp(sdt), "10080", "300", ""]
    set_metadata(result, {"observed": now.timestamp(), "resets": {
        key: value.timestamp() if value else None
        for key, value in (("weekly", wdt), ("session", sdt), ("model", mdt or wdt))}})
    return "\t".join(normalize(result, now=now.timestamp()))


REFRESH_TIMEOUT = 90   # 초. 뒤 갱신은 사람이 기다리지 않는다 — 2026-11-09 wooui(부하 큰 Mac)에서 /usage 가 18~37초 걸려 20초 제한이면 매번 실패, 캐시가 하루 넘게 멈췄다
STALE_AFTER = 1800   # 초. 이 넘게 묵은 스냅숏만 '낡음' 표시 — 주간 한도는 느리게 움직이므로 5분은 너무 공격적이었다(전부 낡음으로 떠서 추천·그래프에서 빠짐)


def fetch(profile_dir, timeout=20):
    """claude -p /usage 를 돌려 원문을 돌려준다. 실패하면 ''."""
    env = dict(os.environ)
    for key in ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
                "ANTHROPIC_BASE_URL", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",
                "CLAUDE_CODE_USE_FOUNDRY", "CLAUDECODE"):
        env.pop(key, None)
    # 프로필 세션 안에서 부르면 CLAUDE_CONFIG_DIR 이 환경에 남아 자식이 물려받는다. 기본 프로필은 반드시 지운다.
    if profile_dir:
        env["CLAUDE_CONFIG_DIR"] = profile_dir
    else:
        env.pop("CLAUDE_CONFIG_DIR", None)
    # /usage 는 사용량 API 한 번이면 되는데, 그냥 부르면 MCP 서버·플러그인 동기화까지 전부 띄운다
    # (실측 4.6s, CPU 3.5s — 프로필 4개 병렬이면 CPU 18s). MCP 를 비우면 ~3s.
    # --bare 는 더 빠르지만 OAuth 를 안 읽어 구독 사용량이 안 나온다 — 쓰지 말 것.
    # CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC 도 쓰지 말 것(~1.5s 로 줄지만): 켜면 사용량 API 응답을 못 받고
    # 1시간 안에 남은 스냅숏(.claude.json 의 cachedUsageUtilization)이 있을 때만 한도 줄이 나온다 — 방금 쓴
    # 프로필에서만 되는 것처럼 보인다. 부모 환경에 켜져 있어도 지운다.
    env.pop("CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", None)
    try:
        # stdin 을 끊는다 — 안 끊으면 백그라운드 claude 가 터미널 입력을 먹는다.
        # cwd 는 전용 프로브 폴더 — 세션 기록이 작업 중인 프로젝트에도, 홈에도 섞이지 않게(probe_dir 참조).
        r = subprocess.run(["claude", "-p", "/usage", "--max-turns", "1",
                            "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
                            "--no-session-persistence", "--no-chrome",
                            "--setting-sources", "", "--settings", '{"disableAllHooks":true}'], stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=timeout, env=env, cwd=probe_dir())
        return r.stdout
    except Exception:
        return ""


def probe(profile_dir, tries=2, timeout=None):
    if not logged_in(profile_dir):
        return "\t".join([""] * 6 + ["nologin"] + [""] * 5)
    # 사용량 API 가 가끔 실패한다. 그때 claude 는 오류 없이 한도 줄(Current session/week)만 빼고 출력하므로
    # parse 가 fail 을 낸다. 대개 곧바로 다시 부르면 된다 — 한 번 더 시도한다.
    for _ in range(tries):
        line = parse(fetch(profile_dir) if timeout is None else fetch(profile_dir, timeout=timeout))
        # 조회는 .claude.json 의 스냅숏도 같이 새로 쓴다 — 글에는 없는 초 단위 리셋 시각이 거기 있다.
        cached, age = native_cache(profile_dir)
        if line.split("\t")[6] != "fail":
            if cached is not None:
                line = "\t".join(align_resets(line.split("\t"), cached))
            break
        # Recent CLI builds can refresh this file without printing /usage.
        if cached is not None and age <= STALE_AFTER:
            return "\t".join(cached)
    return line


def native_cache(profile_dir):
    """Account-bound Claude snapshot, not a live network validity check."""
    try:
        with open(auth_file(profile_dir)) as fh:
            data = json.load(fh)
        account = (data.get("oauthAccount") or {}).get("accountUuid")
        cache = data.get("cachedUsageUtilization") or {}
        if not account or cache.get("accountUuid") != account:
            return None, None
        age = time.time() - float(cache["fetchedAtMs"]) / 1000
        if not math.isfinite(age) or age < -60:
            return None, None
        age = max(0, age)
        usage = cache.get("utilization") or {}
        limits = usage.get("limits")
        # 목록 형식인데 session 항목이 아예 없다 = 이 계정에는 5시간 한도가 없다(옛 형식·percent null 은 '모름').
        lacks_session = isinstance(limits, list) and not any(
            isinstance(slot, dict) and slot.get("kind") == "session" for slot in limits)
        if not isinstance(limits, list):
            limits = [dict(kind=kind, percent=(usage.get(key) or {}).get("utilization"),
                           resets_at=(usage.get(key) or {}).get("resets_at"))
                      for key, kind in (("five_hour", "session"), ("seven_day", "weekly_all"))]
        row = [""] * FIELDS
        resets = {}
        row[6], row[9], row[10] = "ok", "10080", "300"
        for slot in limits:
            kind, pct = slot.get("kind"), slot.get("percent")
            # percent 가 null 이면 모르는 값이다 — 0 으로 꾸미지 않는다(빈칸 = 미보고). API 가 0 을 주면 그때만 0(새 창).
            if not isinstance(pct, (int, float)) or isinstance(pct, bool) or not math.isfinite(pct) or not 0 <= pct <= 100:
                continue
            if kind in ("session", "weekly_all"):
                base = 2 if kind == "session" else 0
                row[base] = str(int(round(pct)))
                reset = slot.get("resets_at")
                if reset:
                    dt = datetime.datetime.fromtimestamp(snap_minute(
                        datetime.datetime.fromisoformat(reset.replace("Z", "+00:00")).timestamp()))
                    row[base + 1] = str(max(0, round((dt.timestamp() - time.time()) / 60)))
                    row[8 if base == 2 else 7] = dt.strftime("%m/%d %H:%M")
                    resets["session" if base == 2 else "weekly"] = dt.timestamp()
            elif kind == "weekly_scoped":
                model = ((slot.get("scope") or {}).get("model") or {}).get("display_name")
                if model and (not row[5] or pct > int(row[5])):
                    row[4], row[5] = model.replace("\t", " ").replace("\n", " "), str(int(round(pct)))
                    reset = slot.get("resets_at")
                    resets["model"] = snap_minute(datetime.datetime.fromisoformat(reset.replace("Z", "+00:00")).timestamp()) if reset else None
        if not row[0] and not row[2]:
            return None, None
        if age > STALE_AFTER:
            row[6] = "stale"
            # 낡은 값일 때만 언제 것인지 적는다 — 신선하면 카드가 깨끗해야 한다(옛 /usage 파싱 때와 같은 모양).
            row[11] = "cache " + datetime.datetime.fromtimestamp(cache["fetchedAtMs"] / 1000).strftime("%m/%d %H:%M")
        meta = {"observed": cache["fetchedAtMs"] / 1000, "resets": resets}
        if isinstance(usage.get("limits"), list):
            # True = 항목 없음(한도 없음 확정), False = 항목은 있다(값을 모를 뿐 — 한도 없음이 아니라는 반대 증거)
            meta[NO_SESSION] = lacks_session
        set_metadata(row, meta)
        return normalize(row, age), age
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return None, None


MENU_MIN_AGE = 60    # 초. 메뉴는 이보다 묵은 값이면 지금 값을 청한다
REQUEST_TTL = 300    # 초. 이보다 오래된 요청 표식은 버린다 — 작업이 못 돌던 동안 남은 요청이 한참 뒤 실행을 바꾸지 않게


def request_path():
    return os.path.join(config_dir(), "cache", "refresh-request")


def request_refresh():
    """메뉴가 '지금 값이 필요하다' 고 남기는 표식.

    launchctl kickstart 는 인자를 못 넘긴다. 표식이 없으면 깨운 주기 작업이 '10분 안 된 값은 건너뜀' 기준으로
    돌아 아무것도 다시 조회하지 않는다 — 2026-11-19 실측: 메뉴를 열어도 7분 묵은 프로필 4개가 그대로였고,
    그래서 메뉴에는 최대 25분 전 값이 떠 있었다. 표식이 있으면 refresh_all 이 MENU_MIN_AGE 기준으로 돈다.
    """
    path = request_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".request-", dir=os.path.dirname(path))
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(str(time.time()))
        os.replace(tmp, path)
    except OSError:
        pass


def take_request():
    """요청 표식을 읽고 지운다. 유효한 요청이면 그 시각, 없거나 너무 오래됐으면 None."""
    path = request_path()
    try:
        with open(path, encoding="utf-8") as fh:
            asked = _number(fh.read())
        os.remove(path)
    except OSError:
        return None
    if asked is None or abs(time.time() - asked) > REQUEST_TTL:
        return None
    return asked


def _profile_request_path(profile_dir):
    return os.path.join(config_dir(), "cache", f"refresh-request-{profile_name(profile_dir)}")


def last_attempt(profile_dir):
    """이 프로필을 마지막으로 조회하려 한 시각(프로필 락 파일에 적힌 값). 없으면 0."""
    try:
        with open(cache_path(profile_dir) + ".lock") as fh:
            return _number(fh.read()) or 0
    except OSError:
        return 0


def request_profile_refresh(profile_dir, max_age):
    """상태줄이 남기는 표식: '이 프로필은 값이 max_age 초보다 묵었으면 다시 조회해 달라'.

    statusline.conf 의 model_quota_ttl 을 10분보다 줄여도 효과가 없었다 — 깨운 주기 작업이 '10분 안 된 값은
    건너뜀' 기준으로 돌기 때문(2026-11-27 실측). 메뉴 표식(refresh-request, 전 프로필·60초 기준)과 파일이 달라
    서로 덮어쓰지 않는다. 방금(60초 안) 시도한 프로필은 어차피 건너뛰므로 표식도 남기지 않는다 — 상태줄은
    자주 그려져서, 조회가 실패하는 동안 그릴 때마다 작업을 깨우지 않게. 남겼으면 True.
    """
    if time.time() - last_attempt(profile_dir) < 60:
        return False
    path = _profile_request_path(profile_dir)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".request-", dir=os.path.dirname(path))
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(f"{time.time()} {max(float(max_age), MENU_MIN_AGE)}")
        os.replace(tmp, path)
    except (OSError, ValueError, TypeError):
        return False
    return True


def take_profile_request(profile_dir):
    """프로필 표식을 읽고 지운다. 유효하면 (요청 시각, 기준 초), 아니면 None."""
    path = _profile_request_path(profile_dir)
    try:
        with open(path, encoding="utf-8") as fh:
            parts = fh.read().split()
        os.remove(path)
    except OSError:
        return None
    asked, max_age = (_number(parts[0]), _number(parts[1])) if len(parts) == 2 else (None, None)
    if asked is None or max_age is None or abs(time.time() - asked) > REQUEST_TTL:
        return None
    return asked, max(max_age, MENU_MIN_AGE)


def _requests_pending():
    if os.path.exists(request_path()):
        return True
    return any(os.path.exists(_profile_request_path(profile)) for profile in profile_dirs())


def start_refresh(profile_dir):
    # launchd가 소유한 작업은 hc 같은 짧은 부모의 자식 정리에 속하지 않는다.
    # -k는 쓰지 않는다: 이미 실행 중인 작업을 끊거나 중복 실행하지 않는다.
    agent = os.path.expanduser('~/Library/LaunchAgents/local.ccp.usage-refresh.plist')
    disabled = os.path.exists(os.path.join(config_dir(), 'usage-refresh.disabled'))
    if sys.platform == 'darwin' and os.path.exists(agent) and not disabled:
        try:
            result = subprocess.run(['launchctl', 'kickstart', f'gui/{os.getuid()}/local.ccp.usage-refresh'],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, timeout=1)
            if result.returncode == 0:
                return
        except (OSError, subprocess.TimeoutExpired):
            pass
    # 미설치/Linux 보조 경로. 관리 터미널의 자식 일괄 정리까지 피한다고 보장하지 않는다.
    try:
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "refresh", profile_dir],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


def best_cache(profile_dir, model_only=False):
    candidates = [(r, a) for r, a in (native_cache(profile_dir), read_cache(profile_dir))
                  if r is not None and r[6] in ('ok', 'stale') and (not model_only or (r[4] and r[5]))]
    return min(candidates, key=lambda item: item[1]) if candidates else (None, None)


def _menu_row(profile_dir):
    """메뉴에 그릴 줄: 계정이 일치하는 스냅숏과 ccp 캐시 파일 중 새것. (줄, 나이) 또는 (None, None)."""
    row, age = native_cache(profile_dir)
    # 백그라운드 갱신(refresh)이 써 둔 캐시 파일이 Claude 의 스냅숏보다 새로우면 그쪽을 쓴다 —
    # 갱신이 끝나도 스냅숏만 보면 영원히 낡은 값이 떠 있었다.
    cached, cage = read_cache(profile_dir)
    if cached is not None and cached[6] in ("ok", "stale") and (row is None or (age is not None and cage < age)):
        # /usage 글에는 세션 줄이 '0% 새 창' 일 때도 빠질 수 있어 글만으로는 '미보고' 와 구분이 안 된다 — 스냅숏에 세션 값이 있으면 그걸 가져온다
        if row is not None and not cached[2] and row[2]:
            cached = list(cached); cached[2], cached[3], cached[8] = row[2], row[3], row[8]
            _, meta = note_parts(cached)
            _, source = note_parts(row)
            meta['resets']['session'] = source['resets']['session']
            if 'session' in source.get('estimated', []):
                meta['estimated'] = sorted(set(meta.get('estimated', []) + ['session']))
            # 오래된 세션을 보충했다면 그 조회 시각도 숨기지 않는다.
            meta['observed'] = min(meta['observed'], source['observed'])
            set_metadata(cached, meta)
            cached = normalize(cached)
        elif row is not None and not cached[2]:
            # 캐시 파일(글 파싱)의 표식을 스냅숏의 판정에 맞춘다: 항목 없음(True)이면 더하고, 항목이 있으면(False —
            # percent 가 null 이어도) 지운다. 지우지 않으면 '모름'이 '5시간 한도 없음'으로 굳는다. 옛 형식 스냅숏은 판정이 없다.
            verdict = note_parts(row)[1].get(NO_SESSION)
            _, meta = note_parts(cached)
            if isinstance(verdict, bool) and bool(meta.get(NO_SESSION)) is not verdict:
                cached = list(cached)
                meta[NO_SESSION] = verdict
                set_metadata(cached, meta)
        row, age = cached, cage
    return row, age


def _menu_due(row, age):
    return row is None or age > MENU_MIN_AGE or row[6] == "stale"


def _lock_busy(profile_dir):
    """다른 프로세스가 지금 이 프로필을 조회 중인지(프로필 락을 쥐고 있는지)."""
    try:
        with open(cache_path(profile_dir) + ".lock", "a+") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            fcntl.flock(lock, fcntl.LOCK_UN)
    except OSError:
        pass
    return False


def wait_refresh(profile_dir, wait):
    """이 프로필을 지금 조회하고 최대 wait 초 기다린다. 끝났는지는 호출자가 캐시를 다시 읽어 판단한다.

    조회는 떼어 낸 자식(`refresh`)이 한다 — 상한을 넘겨도 죽이지 않는다. 죽이면 느린 Mac(/usage 18~37초)에서는
    메뉴를 열 때마다 5초를 버리고도 값이 영영 안 바뀐다(시도 시각만 남아 60초 재시도 간격에 걸린다). 자식은
    refresh 의 규칙(키체인 잠김·프로필 락·60초 간격)을 그대로 지키고, 늦게 끝나도 캐시를 써 다음 메뉴가 쓴다.
    다른 프로세스(주기 작업)가 이미 이 프로필을 조회 중이면 새로 띄우지 않고 그 조회가 끝나기를 기다린다.
    """
    end = time.monotonic() + wait
    try:
        os.makedirs(os.path.dirname(cache_path(profile_dir)), exist_ok=True)
        child = subprocess.Popen([sys.executable, os.path.abspath(__file__), "refresh", profile_dir],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return
    try:
        child.wait(timeout=max(0.0, end - time.monotonic()))
    except subprocess.TimeoutExpired:
        return
    while time.monotonic() < end and _lock_busy(profile_dir):
        time.sleep(0.1)


def menu(profile_dir, wait=0):
    """계정 고르기 화면용 한 줄.

    wait=0(기본 — fleet-pick·fleet-report 같은 라이브러리 호출): 저장된 값을 바로 돌려주고 갱신은 뒤에서만 건다.
    wait>0(zsh 메뉴): 값이 MENU_MIN_AGE 보다 묵었으면 그 자리에서 조회하고 최대 wait 초 기다린다. 2026-11-27 실측:
    기다리지 않으면 화면은 다시 그려지지 않아 열 때마다 10~25분 전 값을 보고, 그 사이 Fable 은 3분에 1%씩 움직였다.
    상한 안에 못 끝나면 저장된 값을 쓰고 뒤 갱신 요청은 전처럼 건다.
    """
    if not logged_in(profile_dir):
        return "\t".join([""] * 6 + ["nologin"] + [""] * 5)
    if keychain_locked():
        return "\t".join([""] * 6 + ["fail"] + [""] * 4 + ["keychain-locked"])
    row, age = _menu_row(profile_dir)
    if wait > 0 and _menu_due(row, age):
        wait_refresh(profile_dir, wait)
        row, age = _menu_row(profile_dir)
    if _menu_due(row, age):
        request_refresh()
        start_refresh(profile_dir)
    if row is not None:
        return "\t".join(row)
    return "\t".join([""] * 6 + ["fail"] + [""] * 4 + ["refreshing"])


def refresh(profile_dir, timeout=REFRESH_TIMEOUT, deadline=None, min_age=0):
    """One bounded refresh per profile; repeated menu opens do not pile up CLIs."""
    if (keychain_locked() if deadline is None else keychain_locked(deadline=deadline)):
        return
    path = cache_path(profile_dir) + ".lock"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        if min_age:
            cached, age = best_cache(profile_dir)
            if cached is not None and cached[6] == 'ok' and age < min_age:
                return
        lock.seek(0)
        try:
            last = float(lock.read())
        except ValueError:
            last = 0
        if time.time() - last < 60:
            return
        if deadline is not None:
            timeout = min(timeout, deadline - time.monotonic())
        if timeout <= 0:
            return
        lock.seek(0)
        lock.truncate()
        lock.write(str(time.time()))
        lock.flush()
        save(profile_dir, probe(profile_dir, tries=1, timeout=timeout))


def profile_dirs():
    """메뉴와 같이 기본 프로필 및 실제 프로필 디렉터리를 열거한다."""
    root = os.environ.get('CLAUDE_PROFILES') or os.path.expanduser('~/.claude-profiles')
    yield ''
    try:
        with os.scandir(root) as entries:
            dirs = sorted(e.path for e in entries if e.is_dir() and not e.name.startswith('.') and not e.name.endswith('.lock'))
    except OSError:
        dirs = []
    yield from dirs


def refresh_all(min_age=600, max_seconds=600):
    """15분 타이머용: 한 번에 하나씩, 최근 성공은 생략, 전체 작업은 최대 10분.

    전체 락과 기존 프로필 락을 함께 쓴다. 오래된 것부터 처리하므로 시간 상한에
    걸리더라도 뒤쪽 프로필이 매번 굶지 않는다. 실패는 기존 캐시를 보존한다.
    """
    deadline = time.monotonic() + max_seconds
    if os.path.exists(os.path.join(config_dir(), 'usage-refresh.disabled')) or keychain_locked(deadline=deadline):
        return
    path = os.path.join(config_dir(), 'cache', 'refresh-all.lock')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'a+') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        # 도는 동안 메뉴가 또 청할 수 있다(kickstart 는 실행 중인 작업에 아무 일도 하지 않는다) — 표식이 남아
        # 있으면 한 번 더 돈다. 요청 시각 뒤에 조회된 값은 건너뛰므로 겹친 요청은 조회를 늘리지 않는다.
        for _ in range(3):
            _refresh_pass(min_age, deadline, take_request())
            if time.monotonic() >= deadline or not _requests_pending():
                break


def _refresh_pass(min_age, deadline, asked=None):
    own = {}     # 상태줄이 프로필별로 남긴 요청: 그 프로필만 그 기준으로 본다(다른 프로필은 min_age 그대로)

    def limit(profile):
        # 메뉴 요청: 요청 시점에 MENU_MIN_AGE 보다 묵었던 값만 다시 조회한다.
        value = min_age
        if asked is not None:
            value = min(value, MENU_MIN_AGE + max(0, time.time() - asked))
        if own.get(profile):
            when, max_age = own[profile]
            value = min(value, max_age + max(0, time.time() - when))
        return value

    pending = []
    for profile in profile_dirs():
        if time.monotonic() >= deadline:
            return
        own[profile] = take_profile_request(profile)
        if not logged_in(profile):
            continue
        row, age = best_cache(profile)
        if row is not None and row[6] == 'ok' and age < limit(profile):
            continue
        # 실패한 선두 프로필 때문에 시간 상한 뒤의 프로필이 매번 굶지 않게
        # 마지막 시도 시각도 순서에 반영한다(신선함 판정에는 절대 쓰지 않음).
        try:
            with open(cache_path(profile) + '.lock') as attempt:
                last_attempt = _number(attempt.read()) or 0
        except OSError:
            last_attempt = 0
        observed = time.time() - age if age is not None else 0
        pending.append((max(observed, last_attempt), profile))
    for _, profile in sorted(pending):
        if time.monotonic() >= deadline:
            break
        refresh(profile, deadline=deadline, min_age=limit(profile))


def save(profile_dir, line):
    # 조회 실패(fail)는 캐시에 덮어쓰지 않는다 — 잠깐의 네트워크 문제로 상태줄의 값이 사라지면 안 된다.
    row = line.split("\t")
    if row[6] == "fail":
        return
    # 어느 계정의 값인지 남긴다(read_cache 가 지금 계정과 대조한다).
    acct = account_id(profile_dir)
    if acct and row[6] in ("ok", "stale") and len(row) >= FIELDS:
        _, meta = note_parts(row)
        meta[ACCOUNT] = acct
        set_metadata(row, meta)
        line = "\t".join(row)
    write_cache(profile_dir, line)


def write_cache(profile_dir, line):
    p = cache_path(profile_dir)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".usage-", dir=os.path.dirname(p))
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(line + "\n")
    os.replace(tmp, p)


def read_cache(profile_dir):
    """(12칸 리스트, 나이(초)) 또는 (None, None)."""
    p = cache_path(profile_dir)
    try:
        line = open(p, encoding="utf-8").read().strip("\n")
        age = max(0.0, __import__("time").time() - os.path.getmtime(p))
    except OSError:
        return None, None
    row = (line.split("\t") + [""] * FIELDS)[:FIELDS]
    # 캐시 파일은 프로필 이름으로만 찾는다 — 같은 프로필에서 계정을 바꾸면 이전 계정의 값이 남아 있다(2026-11-27 리뷰:
    # 상태줄이 지금 11% 를 이전 계정의 80% 로 덮었다). 조회한 계정이 지금 계정과 다르거나, 지금 계정은 아는데
    # 캐시에 식별값이 없으면(옛 캐시) 쓰지 않는다. 지금 계정을 알 수 없는 프로필은 식별값 없는 캐시만 쓴다.
    if row[6] in ("ok", "stale") and note_parts(row)[1].get(ACCOUNT) != account_id(profile_dir):
        return None, None
    row = normalize(row, age)
    _, meta = note_parts(row)
    observed = _number(meta.get('observed'))
    if observed is not None:
        age = max(0, time.time() - observed)
    return row, age


def ident(profile_dir):
    """같은 계정 판정용 짧은 해시 — 로그인 사용자(accountUuid)와 조직(organizationUuid)이 둘 다 같아야 같은 한도다.

    한 사람이 조직 여럿(개인·팀)에 로그인하면 accountUuid 는 같고 한도는 조직마다 따로라 둘 다 본다.
    원래 값은 내보내지 않는다(메뉴 tmp 에도 해시만). 근거가 하나라도 없으면 '' — 렌더러는 합치지 않는다.
    """
    try:
        o = json.load(open(auth_file(profile_dir))).get("oauthAccount") or {}
    except Exception:
        return ""
    a, org = o.get("accountUuid"), o.get("organizationUuid")
    if not (isinstance(a, str) and a and isinstance(org, str) and org):
        return ""
    return "claude:" + hashlib.sha256(f"{a}\n{org}".encode()).hexdigest()[:16]


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "probe"
    pdir = sys.argv[2] if len(sys.argv) > 2 else ""
    if cmd == "cache-path":
        print(cache_path(pdir))
    elif cmd == "refresh":
        refresh(pdir)
    elif cmd == "menu":
        # 셋째 인자 = 그 자리 조회를 기다릴 초(zsh 메뉴가 CCP_MENU_WAIT 를 넘긴다). 없거나 숫자가 아니면 기다리지 않는다.
        seconds = _number(sys.argv[3]) if len(sys.argv) > 3 else None
        print(menu(pdir, wait=max(0.0, min(seconds, 60.0)) if seconds is not None else 0))
    elif cmd == "ident":
        print(ident(pdir))
    elif cmd == "parse":                 # stdin 의 /usage 원문을 TSV 로 (디버깅용)
        print(parse(sys.stdin.read()))
    else:
        line = probe(pdir)
        save(pdir, line)
        print(line)
