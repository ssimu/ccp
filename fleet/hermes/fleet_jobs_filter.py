#!/usr/bin/env python3
"""작업 완료 알림 거르기 (2026-12-02 사용자: "메시지가 너무 많다").

지휘소 마스터가 맡긴 작업은 마스터가 fleet_wait/result 로 받아 대화에서 보고한다 — Telegram 에 또 보낼 필요가 없다.
Telegram(Hermes)에서 맡긴 작업(fleet.sh dispatch 가 id 를 TG_JOBS 에 적어 둔다)만 '완료'를 보낸다.
완료·중지가 아닌 끝(오류·사람 필요·대화상자·질문·터미널 없음)은 누가 맡겼든 보낸다.
stdin = fleet-jobs unreported 출력. stdout = 보낼 것(없으면 빈 출력 → cron 침묵).
"""
import os, re, sys
from pathlib import Path

TG_JOBS = Path(os.environ.get("TG_JOBS", Path.home() / ".hermes/state/tg_jobs.txt"))
QUIET = ("· 완료", "· 중지함")


def main():
    text = sys.stdin.read()
    if not text.strip():
        return
    mine = set(TG_JOBS.read_text().split()) if TG_JOBS.exists() else set()
    head, _, rest = text.partition("\n")
    blocks = [b for b in re.split(r"\n\n(?=\[j\d{6}-\d{6}\])", rest) if b.strip()]
    keep = []
    for b in blocks:
        first = b.splitlines()[0]
        m = re.match(r"\[(j\d{6}-\d{6})\]", first)
        quiet = m and m.group(1) not in mine and any(q in first for q in QUIET)
        if not quiet:
            keep.append(b)
    if keep:
        head = "함대 — 결정 필요" if any("결정 필요" in b.splitlines()[0] for b in keep) else "함대 작업 완료"
        print(head + "\n" + "\n\n".join(keep))


if __name__ == "__main__":
    main()
