#!/usr/bin/env bash
# 알림 관문 입구: 감시 스크립트를 돌려 '현재 문제 전부'를 받은함(alert_inbox.py)에 넣는다. Telegram 으로는 아무것도 내보내지 않는다.
# 쓰는 법(hermes cron --no-agent 는 인자를 못 주므로 출처마다 얇은 래퍼를 둔다): alert_run.sh <출처> <명령…>
src=$1; shift
PY=$HOME/.hermes/hermes-agent/venv/bin/python
out=$("$@" 2>/dev/null); rc=$?
[ $rc -ne 0 ] && out="$out"$'\n'"⚠️ $src 감시 스크립트가 실패함(exit $rc)"
printf '%s\n' "$out" | "$PY" "$HOME/.hermes/scripts/alert_inbox.py" ingest "$src"
