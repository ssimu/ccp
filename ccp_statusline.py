#!/usr/bin/env python3
"""Claude Code 상태줄 — 현재 계정과 남은 한도를 항상 보인다. 무엇을 어떻게 보일지는 statusline.conf 로 정한다.

  team:me@example.com │ Fable 5.1 │ 주 █░░┃░░ 21%  5h █░░░┃░ 16%  Fable ███┃░░ 47% │ ~/proj │ ctx 22% │ git main [*2]

입력: Claude Code 가 stdin 으로 주는 JSON. 한도는 rate_limits(five_hour / seven_day, 첫 응답 뒤부터)에서 읽으므로
      /usage 를 따로 부르지 않는다 — 렌더마다 비용이 없다. 계정 이메일은 rate_limits 에 없어 프로필의 .claude.json 에서 읽는다.
설정: $CCP_CONFIG_DIR/statusline.conf (없으면 기본값). 항목 설명은 statusline.example.conf.
      $CCP_CONFIG_DIR/statusline.sh 가 있으면 이 파일 대신 그것을 실행한다 — 완전히 다른 상태줄을 쓰고 싶은 사람용.
문구: ccp_i18n.py (CCP_LANG).
"""
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
CFG_DIR = os.environ.get("CCP_CONFIG_DIR") or os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "ccp")

# ── 설정 ────────────────────────────────────────────────────────────────────
DEFAULTS = {
    "segments":   "account model quota dir ctx git",
    "format":     "",                 # 비어 있지 않으면 segments/separator 대신 이 틀을 쓴다
    "separator":  " │ ",
    "account":    "{profile}:{email}",
    "quota":      "weekly session model",   # model = Fable 같은 모델 전용 주간 한도 (ccp 캐시에서)
    "quota_separator": "  ",          # 한도 조각들 사이. 조각 구분자(│)보다 가볍게 붙여 폭을 줄인다
    "labels":     "short",            # short(주 · 5h) | full(주간 · 세션)
    "model_quota_ttl": "10",          # 캐시가 이보다 오래(분)됐으면 백그라운드로 다시 조회
    "model_quota_bg":  "yes",         # no 면 캐시만 읽고 조회는 ccp 메뉴에 맡긴다
    "percent":    "used",             # used | left
    "bar":        "6",                # 막대 칸 수. 0 = 막대 없음
    "bar_chars":  "█░",
    "bar_tick":   "yes",              # 막대 안에 지금 위치(┃). 오른쪽 끝에 붙을수록 리셋 임박 — ccp 메뉴와 같다
    "show_reset": "no",               # ↻ 리셋까지 남은 시간. 상태줄엔 마우스 오버가 없어 켜거나 끄거나 둘 중 하나
    "thresholds": "70 90",            # 노랑 / 빨강 (사용률 기준)
    "color":      "yes",
    "dir":        "short",            # short(~/…) | name(마지막 폴더만) | full
    "ctx":        "ctx {pct}%",
    "git":        "git {branch}{changes}",
    "lang":       "",                 # 비우면 CCP_LANG / 로케일
}


def load_conf(path):
    conf = dict(DEFAULTS)
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                m = re.match(r"([A-Za-z_]+)\s*=\s*(.*)$", line)
                if not m:
                    continue
                k, v = m.group(1).lower(), m.group(2).strip()
                # 따옴표로 감싼 값은 닫는 따옴표까지, 아니면 # 앞까지. 그 뒤는 주석으로 버린다.
                if v[:1] in ("\"", "'"):
                    q = v[0]; end = v.find(q, 1)
                    v = v[1:end] if end > 0 else v[1:]
                else:
                    v = v.split("#", 1)[0].rstrip()
                if k in conf:
                    conf[k] = v
    except OSError:
        pass
    return conf


def yes(v):
    return str(v).strip().lower() in ("1", "yes", "y", "true", "on")


CONF = load_conf(os.path.join(CFG_DIR, "statusline.conf"))
if CONF["lang"]:
    os.environ["CCP_LANG"] = CONF["lang"]
elif not os.environ.get("CCP_LANG"):
    # Claude Code 를 ccp.zsh 를 거치지 않은 셸(IDE 등)에서 띄우면 CCP_LANG 이 없다. config.zsh 에 적힌 값을 읽는다.
    try:
        m = re.search(r"^\s*(?:export\s+)?CCP_LANG=[\"']?(\w+)", open(os.path.join(CFG_DIR, "config.zsh"), encoding="utf-8").read(), re.M)
        if m: os.environ["CCP_LANG"] = m.group(1)
    except OSError:
        pass

try:
    from ccp_i18n import t, left as i18n_left
except Exception:   # 사전을 못 찾아도 상태줄은 죽지 않아야 한다
    _F = {"default": "default", "nologin": "not logged in", "weekly": "weekly", "session": "session", "sl_no_limits": "quota not yet reported",
          "sess_guess_short": "reset · est."}
    def t(k, lang=None, **kw): return _F.get(k, k)
    def i18n_left(m, lang=None):
        if m is None: return ""
        if m <= 0: return "soon"
        d, h, mm = m // 1440, (m % 1440) // 60, m % 60
        return f"{d}d{h}h" if d else f"{h}h{mm}m" if h else f"{mm}m"

COLOR = yes(CONF["color"])
try:
    TH_Y, TH_R = [int(x) for x in CONF["thresholds"].split()[:2]]
except Exception:
    TH_Y, TH_R = 70, 90
try:
    BARW = max(0, int(CONF["bar"]))
except Exception:
    BARW = 5
FULL, EMPTY = (CONF["bar_chars"] + "█░")[0], (CONF["bar_chars"] + "█░")[1]
TICK, TICKC = "┃", "1;36"            # ccp 메뉴와 같은 눈금·색
DIM = "2"


def C(s, code):
    return f"\033[{code}m{s}\033[0m" if (COLOR and code) else s


def col(used):
    if used is None: return DIM
    return "1;31" if used >= 100 else "31" if used >= TH_R else "33" if used >= TH_Y else "32"


def bar(used, frac=None):
    """frac = 창의 경과 비율(0=방금 시작, 1=리셋 직전). 그 자리에 ┃ 를 겹쳐 '지금'을 표시한다.
    막대가 ┃ 에 못 미치면 페이스보다 덜 쓴 것(여유), 넘으면 페이스보다 많이 쓴 것 — ccp 메뉴와 같은 읽는 법."""
    if BARW <= 0: return ""
    if used is None: return C("·" * BARW, DIM) + " "
    f = max(0, min(BARW, int(round(used / 100 * BARW))))
    if used > 0 and f == 0: f = 1
    cells = [(FULL, col(used))] * f + [(EMPTY, DIM)] * (BARW - f)
    if frac is not None and yes(CONF["bar_tick"]):
        cells[min(BARW - 1, int(max(0.0, min(1.0, frac)) * BARW))] = (TICK, TICKC)
    out = ""; run = ""; rc = None
    for ch, c in cells + [(None, None)]:
        if c != rc and run: out += C(run, rc); run = ""
        if ch is None: break
        run += ch; rc = c
    return out + " "


def elapsed(remaining_min, window_min):
    if remaining_min is None: return None
    return 1.0 - max(0.0, min(1.0, remaining_min / window_min))


# ── 입력 ────────────────────────────────────────────────────────────────────
try:
    d = json.load(sys.stdin)
except Exception:
    d = {}

# ── 조각 ────────────────────────────────────────────────────────────────────
def seg_account():
    cfg = os.environ.get("CLAUDE_CONFIG_DIR")
    if cfg:
        acct_file = os.path.join(cfg, ".claude.json"); profile = os.path.basename(cfg.rstrip("/"))
    else:
        acct_file = os.path.expanduser("~/.claude.json"); profile = t("default")
    email = ""
    try:
        email = (json.load(open(acct_file)).get("oauthAccount") or {}).get("emailAddress") or ""
    except Exception:
        pass
    if not email:
        return f"{profile}:" + C(t("nologin"), "33")
    return CONF["account"].format(profile=profile, email=email, user=email.split("@")[0], domain=email.split("@")[-1])


def quota_one(label, w, window_min):
    if not w or w.get("used_percentage") is None:
        return None
    from ccp_usage import roll_window
    used, r, estimated = roll_window(int(round(w["used_percentage"])), w.get("resets_at"), window_min)
    shown = 100 - used if CONF["percent"].lower() == "left" else used
    remaining = max(0, int(round((r - time.time()) / 60))) if r else None
    s = f"{label} " + bar(used, elapsed(remaining, window_min)) + C(f"{shown}%", col(used))
    if remaining is not None and yes(CONF["show_reset"]):
        s += C(" ↻" + i18n_left(remaining), DIM)
    if estimated:
        s += C(" · " + t("usage_estimated"), DIM)
        s = C(re.sub(r"\033\[[0-9;]*m", "", s), DIM)
    return s


def _label(full_key, short_key):
    return t(short_key) if CONF["labels"].lower() == "short" else t(full_key)


def seg_weekly():
    return quota_one(_label("weekly", "weekly_short"), (d.get("rate_limits") or {}).get("seven_day"), 7 * 1440)


def seg_session():
    limits = d.get("rate_limits") or {}
    label = _label("session", "session_short")
    s = quota_one(label, limits.get("five_hour"), 300)
    if s is None and (limits.get("seven_day") or {}).get("used_percentage") is not None:
        # 주간은 왔는데 5시간 항목만 없다(미보고) — 대개 리셋 뒤 아직 안 쓴 창이다. 0% 를 **추정**으로만 보인다:
        # 조각 전체를 흐리게 하고 표식을 붙인다. API 가 0 을 준 경우(위 quota_one)와는 이것으로 구분된다.
        shown = 100 if CONF["percent"].lower() == "left" else 0
        s = C(re.sub(r"\033\[[0-9;]*m", "", f"{label} " + bar(0) + f"{shown}% · " + t("sess_guess_short")), DIM)
    return s


def _profile_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or ""


def _refresh_in_background():
    """메뉴와 같은 launchd 경로와 프로필 락을 쓴다."""
    import ccp_usage
    ccp_usage.start_refresh(_profile_dir())


def seg_model_quota():
    """Fable 같은 모델 전용 주간 한도. Claude Code 의 rate_limits 에는 없어 ccp 의 /usage 캐시에서 읽는다."""
    try:
        import ccp_usage
    except Exception:
        return None
    try:
        ttl = float(CONF["model_quota_ttl"]) * 60
    except Exception:
        ttl = 600
    row, age = ccp_usage.best_cache(_profile_dir(), model_only=True)
    refresh_due = row is None or age > ttl or row[6] == "stale"
    stale = row is None or age > ttl or row[6] == "stale"
    if refresh_due and yes(CONF["model_quota_bg"]) and not os.environ.get("CCP_STATUSLINE_TEST_NO_BG"):
        _refresh_in_background()
    if row is None or row[6] not in ("ok", "stale") or not row[4] or not row[5].strip().lstrip("-").isdigit():
        return None
    used = int(row[5])
    shown = 100 - used if CONF["percent"].lower() == "left" else used
    estimated = 'model' in ccp_usage.note_parts(row)[1].get('estimated', [])
    remaining = ccp_usage.model_reset(row)[0] if not stale or estimated else None
    s = f"{row[4]} " + bar(used, elapsed(remaining, 7 * 1440)) + C(f"{shown}%", col(used))
    if remaining is not None and yes(CONF["show_reset"]):
        s += C(" ↻" + i18n_left(remaining), DIM)
    if estimated:
        s += C(" · " + t("usage_estimated"), DIM)
    if stale:
        observed = time.time() - age
        s += C(" cache " + time.strftime("%m/%d %H:%M", time.localtime(observed)), DIM)
        if not estimated:
            s += C("~", DIM)
    if stale:
        # 기존 막대 색을 제거한 뒤 조각 전체를 흐리게 한다.
        s = C(re.sub(r"\033\[[0-9;]*m", "", s), DIM)
    return s


def seg_quota():
    parts = []
    for w in CONF["quota"].split():
        f = {"weekly": seg_weekly, "session": seg_session, "model": seg_model_quota}.get(w)
        s = f() if f else None
        if s: parts.append(s)
    return CONF["quota_separator"].join(parts) if parts else C(t("sl_no_limits"), DIM)


def seg_model():
    return (d.get("model") or {}).get("display_name") or None


def _cwd():
    return (d.get("workspace") or {}).get("current_dir") or d.get("cwd") or ""


def seg_dir():
    cwd = _cwd()
    if not cwd: return None
    mode = CONF["dir"].lower()
    if mode == "name": return os.path.basename(cwd.rstrip("/")) or cwd
    if mode == "full": return cwd
    home = os.path.expanduser("~")
    return "~" + cwd[len(home):] if cwd.startswith(home) else cwd


def seg_ctx():
    used = (d.get("context_window") or {}).get("used_percentage")
    if used is None: return None
    pct = int(round(used))
    return CONF["ctx"].format(pct=C(f"{pct}", col(used)))


def seg_git():
    cwd = _cwd()
    if not cwd: return None
    try:
        env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
        br = subprocess.run(["git", "-C", cwd, "branch", "--show-current"], capture_output=True, text=True, timeout=1, env=env)
        if br.returncode != 0: return None
        branch = br.stdout.strip() or "detached"
        st = subprocess.run(["git", "-C", cwd, "status", "--porcelain"], capture_output=True, text=True, timeout=2, env=env).stdout.splitlines()
        mod = sum(1 for l in st if l.startswith(" M")); add = sum(1 for l in st if l.startswith("A")); unt = sum(1 for l in st if l.startswith("??"))
        ind = (f"*{mod}" if mod else "") + (f"+{add}" if add else "") + (f"?{unt}" if unt else "")
        return CONF["git"].format(branch=branch, changes=f" [{ind}]" if ind else "")
    except Exception:
        return None


SEGS = {"account": seg_account, "quota": seg_quota, "weekly": seg_weekly, "session": seg_session, "model_quota": seg_model_quota,
        "model": seg_model, "dir": seg_dir, "ctx": seg_ctx, "git": seg_git}


def render():
    if CONF["format"]:
        vals = {k: (f() or "") for k, f in SEGS.items()}
        try:
            return CONF["format"].format(**vals)
        except (KeyError, IndexError, ValueError):
            return "statusline.conf: format 오류 / bad format — " + CONF["format"]
    out = []
    for name in CONF["segments"].split():
        f = SEGS.get(name)
        s = f() if f else None
        if s: out.append(s)
    return CONF["separator"].join(out)


if __name__ == "__main__":
    sys.stdout.write(render())
