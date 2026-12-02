#!/usr/bin/env python3
"""정보 묶음 — 주 1회 (2026-12-02 사용자: "알람이 중요한 경고 위주로 나오면 좋겠다").

순위·노출·소재·레이더처럼 바로 할 일이 없는 정보성 예약 작업은 Telegram 으로 보내지 않고(--deliver local),
그 주에 나온 것 중 작업마다 가장 최근 것 하나만 이 묶음 한 통으로 보낸다. 실패한 실행이 있으면 횟수를 붙인다.
stdout = 보낼 것(없으면 빈 출력 → cron 침묵).
"""
import datetime as dt, os, re, sys
from pathlib import Path

OUT = Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes")) / "cron" / "output"
DAYS = 7
MAX_LINES = 8
JOBS = [  # (id, 짧은 이름) — 여기 있는 작업은 deliver=local 이어야 한다
    ("95c664428e66", "PicDock Play 순위"),
    ("df07981193d2", "Brave(=Claude) 노출"),
    ("5ec1e9031462", "PicDock AI 추천 노출(월간)"),
    ("6c702c62cf2c", "음식 급등"),
    ("e89270997908", "음식 쇼츠 주간 소재"),
    ("efd3bc2bf173", "KDP 경쟁작 리뷰(Notion)"),
    ("3b727c180917", "기술 레이더(Notion)"),
]


def body(text):
    if "\n## Response" in text:
        return text.split("\n## Response", 1)[1].strip()
    if "\n### Current output" in text:
        return text.split("\n### Current output", 1)[1].strip().strip("`").strip()
    parts = text.split("\n---\n", 1)
    return parts[1].strip() if len(parts) == 2 else ""


def main():
    since = dt.datetime.now() - dt.timedelta(days=DAYS)
    out = []
    for jid, name in JOBS:
        d = OUT / jid
        files = sorted(f for f in d.glob("*.md") if dt.datetime.fromtimestamp(f.stat().st_mtime) >= since) if d.exists() else []
        fails = sum(1 for f in files if re.search(r"\*\*Status:\*\*\s*(error|failed)", f.read_text(errors="ignore")))
        latest = ""
        for f in reversed(files):
            t = f.read_text(errors="ignore")
            if "silent (empty output)" in t:
                continue
            latest = body(t)
            if latest:
                break
        if not latest and not fails:
            continue
        lines = [l for l in latest.splitlines() if l.strip()]
        sec = [f"■ {name}" + (f" — 실패 {fails}회" if fails else "")]
        sec += lines[:MAX_LINES] + (["  …"] if len(lines) > MAX_LINES else [])
        out.append("\n".join(sec))
    if out:
        print("🗞 이번 주 정보 묶음 (작업마다 최근 것 하나)\n\n" + "\n\n".join(out))


if __name__ == "__main__":
    sys.exit(main())
