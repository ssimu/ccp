#!/usr/bin/env bash
# 10분마다: 사람 할 일·마스터 무응답·사람에게 알린 것의 해결만 출력한다(없으면 침묵)
exec "$HOME/.hermes/hermes-agent/venv/bin/python" "$HOME/.hermes/scripts/alert_inbox.py" notify
