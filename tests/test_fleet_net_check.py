from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

_path = str(Path(__file__).resolve().parents[1] / "fleet" / "fleet-net-check")
_loader = SourceFileLoader("fleet_net_check", _path)
nc = module_from_spec(spec_from_loader("fleet_net_check", _loader))
_loader.exec_module(nc)


def test_healthy_mac_is_quiet():
    assert nc.judge("26.3", 10.0, 40, True) == []


def test_macmini_on_2026_11_11_flags_all_three():
    w = nc.judge("26.3", 55.3, 35493, False)
    assert len(w) == 3
    assert any("나가는 연결" in x for x in w)
    assert any("TIME_WAIT 35493" in x for x in w)
    assert any("재부팅 필요" in x and "결함 구간" in x for x in w)


def test_warns_a_week_before_the_bug():
    w = nc.judge("26.3", 43.0, 100, True)
    assert len(w) == 1 and "결함까지 6.7일" in w[0]


def test_old_macos_long_uptime_not_flagged():
    # wooui 15.7 은 164일째에도 멀쩡했다 — 결함은 26 이상에서만
    assert nc.judge("15.7", 164.0, 29, True) == []


def test_unknown_values_do_not_crash():
    assert nc.judge("", None, None, True) == []


def test_login_window_after_reboot_is_flagged():
    # 2026-11-11 macmini: 재부팅 뒤 /dev/console 이 root — 데스크톱 로그인 전
    w = nc.judge("26.3", 0.0, 0, True, "root")
    assert len(w) == 1 and "데스크톱 로그인 안 됨" in w[0]


def test_logged_in_user_is_quiet():
    assert nc.judge("26.3", 0.0, 0, True, "swh") == []


def test_remote_command_resolves_path_on_the_target_and_skips_non_members():
    # 사용자 이름이 다른 Mac 에서도 돌도록 경로는 대상의 $HOME 으로, ccp 가 없는 Mac(python3 도 없을 수 있다)은 python3 를 부르지 않고 건너뛴다.
    cmd = nc.remote_command()
    assert cmd[:2] == ["sh", "-c"]
    assert '"$HOME/projects/ccp/fleet/fleet-net-check"' in cmd[2]
    assert cmd[2].index("[ -f") < cmd[2].index("python3")
    assert "/Users/" not in cmd[2]


def test_skipped_rows_are_dropped():
    rows = [{"host": "a", "warn": []}, {"host": "air", "skip": True}]
    assert [r["host"] for r in nc.members(rows)] == ["a"]


def test_outbound_ok_when_first_target_is_blocked_by_the_network():
    # 병원망처럼 1.1.1.1 이 막힌 곳: 다음 대상이 붙으면 나가는 연결은 되는 것이다.
    tried = []

    def connect(addr, timeout):
        tried.append(addr)
        if addr[0] == "1.1.1.1":
            raise OSError("timed out")

    assert nc.outbound(connect) is True
    assert len(tried) == 2


def test_outbound_fails_only_when_every_target_fails():
    def connect(addr, timeout):
        raise OSError("Can't assign requested address")

    assert nc.outbound(connect) is False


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
    """2026-11-18 연구실: ccp 만 복사돼 있고 CLT 가 없는 노트북에서 python3 를 불러 설치 창이 떴다.
    /usr/bin/python3 은 CLT 가 없어도 '실행 가능'으로 보이는 껍데기라, xcode-select 가 가리키는 실물을 본다."""
    out, called = _run_remote_command(nc, tmp_path, "fleet-net-check", None)
    assert out == '{"skip": true}' and not called


def test_mac_with_developer_tools_runs_the_check(tmp_path):
    dev = tmp_path / "dev"
    (dev / "usr/bin").mkdir(parents=True)
    real = dev / "usr/bin/python3"
    real.write_text("#!/bin/sh\n"); real.chmod(0o755)
    out, called = _run_remote_command(nc, tmp_path, "fleet-net-check", dev)
    assert called and out == '{"host": "x"}'
