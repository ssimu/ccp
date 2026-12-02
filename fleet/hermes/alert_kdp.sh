#!/usr/bin/env bash
# --dry-run: 자체 억제 없이 지금 문제 전부를 낸다(억제는 받은함이 한다)
exec bash "$HOME/.hermes/scripts/alert_run.sh" kdp "$HOME/.hermes/hermes-agent/venv/bin/python" "$HOME/.hermes/scripts/kdp_company_watch.py" --dry-run
