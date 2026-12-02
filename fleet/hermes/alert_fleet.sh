#!/usr/bin/env bash
exec bash "$HOME/.hermes/scripts/alert_run.sh" fleet "$HOME/.hermes/hermes-agent/venv/bin/python" "$HOME/.hermes/scripts/fleet_alert.py"
