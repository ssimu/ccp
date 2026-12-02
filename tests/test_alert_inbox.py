import datetime as dt
import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("alert_inbox", Path(__file__).parents[1] / "fleet/hermes/alert_inbox.py")
ai = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ai)

T0 = dt.datetime(2026, 11, 29, 9, 0, tzinfo=ai.KST)
FLEET = "🔔 ccp 함대 경보 (2026-11-29T06:00+09:00)\n• Codex bmc2: 주간 0% 남음 (리셋 11/29 06:16)\n• mbp2/ra00203: oauth_unavailable\n"


def at(m):
    return T0 + dt.timedelta(minutes=m)


def fresh():
    return {"items": {}}


def test_ingest_splits_and_is_silent_until_grace():
    st = fresh()
    ai.ingest(st, "fleet", FLEET, T0)
    assert len(st["items"]) == 2
    assert all(i["status"] == "new" for i in st["items"].values())
    assert ai.notify(st, at(30)) == ""


def test_same_problem_new_timestamp_is_same_item():
    st = fresh()
    ai.ingest(st, "fleet", FLEET, T0)
    ai.ingest(st, "fleet", FLEET.replace("06:16", "07:16").replace("06:00", "12:00"), at(360))
    assert len(st["items"]) == 2


def test_master_silence_escalates_once():
    st = fresh()
    ai.ingest(st, "fleet", FLEET, T0)
    msg = ai.notify(st, at(91))
    assert msg.count("⏳") == 2
    assert ai.notify(st, at(200)) == ""


def test_human_told_once_then_daily_then_resolved_announced():
    st = fresh()
    ai.ingest(st, "fleet", FLEET, T0)
    iid = next(i for i, it in st["items"].items() if "ra00203" in it["text"])
    st["items"][iid].update(status="human", note="Works PIN 필요")
    assert "Works PIN" in ai.notify(st, at(10))
    assert "🙋" not in ai.notify(st, at(60))
    assert "🙋" not in ai.notify(st, at(23 * 60))          # 다음 날 09시 전에는 다시 안 보낸다
    assert "아직 남음" in ai.notify(st, at(24 * 60 + 5))     # 다음 날 09:05 묶어서 한 번
    assert "🙋" not in ai.notify(st, at(24 * 60 + 15))
    ai.ingest(st, "fleet", "🔔 ccp 함대 경보 (x)\n• Codex bmc2: 주간 0% 남음 (리셋 11/29 06:16)\n", at(25 * 60))
    assert "🟢" in ai.notify(st, at(25 * 60 + 1))


def test_master_fixed_silently_closes():
    st = fresh()
    ai.ingest(st, "fleet", FLEET, T0)
    for it in st["items"].values():
        it["status"] = "fixed"
    ai.ingest(st, "fleet", "", at(60))
    assert all(it["status"] == "closed" for it in st["items"].values())
    assert ai.notify(st, at(61)) == ""


def test_fix_that_keeps_returning_goes_to_human():
    st = fresh()
    ai.ingest(st, "kdp", "🏢 KDP 출판사 비서실\n🔴 삽화부 — error: exit 1 (마지막 11-29T04:17)", T0)
    (iid, it), = st["items"].items()
    it["status"] = "fixed"
    ai.ingest(st, "kdp", "🔴 삽화부 — error: exit 1 (마지막 11-29T15:17)", at(60))
    assert it["status"] == "new"
    it["status"] = "fixed"
    ai.ingest(st, "kdp", "🔴 삽화부 — error: exit 1 (마지막 11-30T04:17)", at(120))
    assert it["status"] == "human"


def test_unreachable_line_not_dropped_as_header():
    assert ai.split_items("🏢 KDP 비서실: 올드맥 접속 실패 — timeout") != []
    assert ai.split_items("🏢 KDP 출판사 비서실\n🟢 발행부 정상") == []


def test_ack_is_quiet_until_deadline_then_back_to_master():
    st = fresh()
    ai.ingest(st, "fleet", FLEET, T0)
    for it in st["items"].values():
        it.update(status="acked", ack_until=ai.iso(at(120)))
    ai.ingest(st, "fleet", FLEET, at(60))
    assert ai.notify(st, at(200)) == ""
    ai.ingest(st, "fleet", FLEET, at(130))
    assert all(it["status"] == "new" for it in st["items"].values())


def test_same_cause_is_told_once_and_resolved_once():
    st = fresh()
    kdp = "🏢 KDP 출판사 비서실\n🔴 발행부 — 재로그인 필요\n🔴 삽화부 — error: exit 3\n"
    ai.ingest(st, "kdp", kdp, T0)
    a, b = sorted(st["items"], key=lambda i: st["items"][i]["text"])
    st["items"][a].update(status="human", note="KDP 로그인")
    assert "🙋" in ai.notify(st, at(5))
    st["items"][b].update(status="human", note="같은 일", group=a,
                          told_at=st["items"][a]["told_at"], told_kind="human")
    assert ai.notify(st, at(10)) == ""
    msg = ai.notify(st, at(24 * 60 + 5))
    assert msg.count("🙋") == 1
    ai.ingest(st, "kdp", "🏢 KDP 출판사 비서실\n🔴 삽화부 — error: exit 3\n", at(25 * 60))
    assert "🟢" not in ai.notify(st, at(25 * 60 + 1))        # 묶음에 하나 남음
    ai.ingest(st, "kdp", "", at(26 * 60))
    assert ai.notify(st, at(26 * 60 + 1)).count("🟢") == 1
