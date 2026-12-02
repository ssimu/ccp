import base64
import hashlib
import json
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

_path = str(Path(__file__).resolve().parents[1] / "fleet" / "fleet-codex-check")
_loader = SourceFileLoader("fleet_codex_check", _path)
cc = module_from_spec(spec_from_loader("fleet_codex_check", _loader))
_loader.exec_module(cc)


def test_three_distinct_workspaces_are_quiet():
    rows = [{"profile": "default", "ws": "aaaa", "ok": True},
            {"profile": "bmc2", "ws": "bbbb", "ok": True},
            {"profile": "personal", "ws": "cccc", "ok": True}]
    assert cc.judge(rows) == []


def test_2026_11_13_default_duplicates_bmc2():
    rows = [{"profile": "default", "ws": "bbbb", "ok": True},
            {"profile": "bmc2", "ws": "bbbb", "ok": True},
            {"profile": "personal", "ws": "cccc", "ok": True}]
    w = cc.judge(rows)
    assert len(w) == 1 and "default·bmc2" in w[0] and "같은 워크스페이스" in w[0]


def test_revoked_token_is_flagged():
    w = cc.judge([{"profile": "default", "ws": "aaaa", "ok": False}])
    assert len(w) == 1 and "default" in w[0] and "로그인 확인 안 됨" in w[0]


def test_unknown_workspace_is_not_a_duplicate():
    assert cc.judge([{"profile": "a", "ws": None, "ok": True}, {"profile": "b", "ws": None, "ok": True}]) == []


def _jwt(claims):
    enc = lambda o: base64.urlsafe_b64encode(json.dumps(o).encode()).decode().rstrip("=")
    return enc({"alg": "none"}) + "." + enc(claims) + ".sig"


def test_workspace_hash_prefers_account_id_then_access_token(tmp_path):
    want = hashlib.sha256(b"acct-x").hexdigest()[:8]
    a = tmp_path / "a.json"
    a.write_text(json.dumps({"tokens": {"account_id": "acct-x", "access_token": _jwt({})}}))
    assert cc.workspace_hash(str(a)) == want
    b = tmp_path / "b.json"
    b.write_text(json.dumps({"tokens": {"access_token": _jwt({"https://api.openai.com/auth": {"chatgpt_account_id": "acct-x"}})}}))
    assert cc.workspace_hash(str(b)) == want
    c = tmp_path / "c.json"
    c.write_text("{}")
    assert cc.workspace_hash(str(c)) is None


def test_remote_command_uses_target_home_and_skips_macs_without_ccp():
    """2026-11-18 연구실: 관문(bmc)과 작업자(swh)의 사용자 이름이 달라 관문 절대 경로는 대상에 없다.
    ccp 가 없는 Mac(CLT 없는 노트북)에서는 python3 를 부르지 않는다 — 부르면 그 화면에 설치 창이 뜬다."""
    cmd = cc.remote_command()
    assert cmd[:2] == ["sh", "-c"]
    script = cmd[2]
    assert "$HOME/projects/ccp/fleet/fleet-codex-check" in script
    assert "/Users/" not in script
    assert script.index('[ -f "$f" ]') < script.index("python3")


def test_members_drops_skipped_machines():
    rows = [{"host": "a", "profiles": [], "warn": []}, {"host": "air", "skip": True}]
    assert cc.members(rows) == [{"host": "a", "profiles": [], "warn": []}]


def _run_remote_command(mod, tmp_path, script_name, dev_dir):
    """remote_command() 를 가짜 홈·가짜 xcode-select·가짜 python3 로 돌린다. (출력, python3 가 불렸는가)"""
    import os, subprocess
    home = tmp_path / "home"
    (home / "projects/ccp/fleet").mkdir(parents=True)
    (home / "projects/ccp/fleet" / script_name).write_text("")
    fake = tmp_path / "bin"
    fake.mkdir()
    marker = tmp_path / "python3-called"
    xs = fake / "xcode-select"
    xs.write_text(f"#!/bin/sh\necho {dev_dir}\n" if dev_dir else "#!/bin/sh\necho 'error: no developer directory' >&2\nexit 2\n")
    py = fake / "python3"
    py.write_text(f"#!/bin/sh\ntouch {marker}\necho '{{\"host\": \"x\"}}'\n")
    xs.chmod(0o755); py.chmod(0o755)
    p = subprocess.run(mod.remote_command(), capture_output=True, text=True, timeout=20,
                       env={"HOME": str(home), "PATH": f"{fake}:/bin:/usr/bin"})
    return p.stdout.strip(), marker.exists()


def test_mac_with_ccp_but_no_developer_tools_is_skipped_without_calling_python3(tmp_path):
    out, called = _run_remote_command(cc, tmp_path, "fleet-codex-check", None)
    assert out == '{"skip": true}' and not called


def test_default_ignored_when_chatgpt_app_owns_it():
    rows = [{"profile": "default", "ws": "aaaa", "ok": True}, {"profile": "bmc2", "ws": "aaaa", "ok": True}]
    assert cc.judge(rows, app_owns_default=True) == []
    assert cc.judge(rows) != []
