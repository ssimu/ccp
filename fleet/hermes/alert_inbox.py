#!/usr/bin/env python3
"""알림 관문 — 문제 알림을 사람보다 마스터에게 먼저 보낸다 (2026-11-29).

왜: 함대 경보·KDP 비서실·연결 점검이 같은 문제를 하루 몇 번씩 Telegram 으로 다시 보냈고,
받은 사람 말고는 아무도 해결하지 않았다. 사용자 지시: "너(마스터)가 해결하고 안 되는 것만 나에게 알려 줘."

흐름
  감시 스크립트 출력 ──ingest──▶ 받은함(상태 파일) ──pending──▶ 마스터(지휘소 Mac, 10분 훑기)
                                     │                         ├─ resolve: 고쳤다(조용히 닫음, 다음 감시에서 사라지면 끝)
                                     │                         └─ human:   사람만 할 수 있다(할 일 한 줄)
                                     └──notify(10분 cron)──▶ Telegram: 사람 할 일 · 마스터 무응답 · 사람에게 알린 것의 해결

명령
  ingest <출처>              stdin = 감시 스크립트의 '현재 문제 전부' 출력. 아무것도 출력하지 않는다.
  pending [--json]           마스터가 아직 손대지 않은 항목(new) + 다시 나타난 항목
  list [--json]              전부
  resolve <id> <한 일>        마스터가 고쳤다. 감시가 다음에도 같은 문제를 내면 다시 new(시도 횟수 +1)
  human <id> <사람 할 일> [--same <id2>]
                             사람만 할 수 있다 → 다음 notify 에서 Telegram 으로 한 번, 풀릴 때까지 아침에 묶어서 하루 한 번.
                             --same: id2 와 원인이 같은 일(문구만 다른 경보) — 따로 알리지 않고 묶는다
  ack <id> <메모> [--hours N] 알고 있다(처리 중이거나 할 일 없음). N시간(기본 24) 조용히 두고, 그때도 있으면 다시 new
  notify                     cron(--no-agent) 용. 보낼 것만 출력, 없으면 침묵
규칙
  - 마스터가 MASTER_GRACE 분 안에 손대지 않으면(마스터 세션이 죽었거나 바쁨) 원문 그대로 사람에게 넘긴다.
  - 마스터가 고쳤다고 한 문제가 MAX_TRIES 번 다시 나타나면 자동으로 사람에게 넘긴다.
  - 사람에게 알린 문제가 사라지면 '해결됨' 한 줄을 보낸다. 사람이 몰랐던 문제는 조용히 닫는다.
  - 같은 원인(--same)으로 묶인 항목은 한 줄로만 알리고, 묶음 전체가 풀렸을 때 '해결됨'을 한 번 보낸다.
  - 남은 사람 할 일 재알림은 REMIND_HOUR 시 이후 첫 notify 에서 한꺼번에(항목마다 제각각 보내지 않는다, 2026-12-02 "아직도 너무 많다").
"""
import hashlib, json, os, re, sys, datetime as dt
from pathlib import Path

HOME = Path(os.environ.get("HERMES_HOME", Path.home() / ".hermes"))
STATE = Path(os.environ.get("ALERT_INBOX", HOME / "state" / "alert_inbox.json"))
KST = dt.timezone(dt.timedelta(hours=9))
MASTER_GRACE = 90      # 분
REMIND_HOUR = 9       # 사람 할 일 재알림: 하루 한 번, 이 시각 이후 묶어서
MAX_TRIES = 2
KEEP_RESOLVED_H = 72

ITEM = re.compile(r"^\s*(?:[•\-*]|🔴|🙋|⚠️|⚠|⛔|❌)\s*")
HEADER = re.compile(r"^\s*(?:🔔 ccp 함대 경보|🏢 KDP 출판사 비서실)\s*(?:\([^)]*\))?\s*$")   # 머리줄만. '🏢 …접속 실패' 같은 문제 줄은 남긴다
OK_LINE = re.compile(r"^\s*🟢")


def now():
    return dt.datetime.now(KST)


def iso(t):
    return t.isoformat(timespec="seconds")


def parse(s):
    try:
        return dt.datetime.fromisoformat(s)
    except Exception:
        return None


def mins_since(s, t):
    p = parse(s) if s else None
    return None if p is None else (t - p).total_seconds() / 60


def key_of(line):
    """같은 문제를 묶는 열쇠: 괄호 속 시각·경과 시간·숫자를 지운다."""
    k = ITEM.sub("", line).strip()
    k = re.sub(r"\((?:마지막|리셋)[^)]*\)", "", k)
    k = re.sub(r"\d+", "#", k)
    return re.sub(r"\s+", " ", k).strip()


def split_items(text):
    lines = [l.rstrip() for l in text.splitlines() if l.strip()]
    lines = [l for l in lines if not HEADER.match(l) and not OK_LINE.match(l)]
    if not lines:
        return []
    marked = [l for l in lines if ITEM.match(l)]
    if marked:
        return [ITEM.sub("", l).strip() for l in marked]
    return ["\n".join(lines)]


def load():
    if STATE.exists():
        return json.loads(STATE.read_text())
    return {"items": {}}


def save(st):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1))
    tmp.replace(STATE)


def ingest(st, source, text, t):
    items = st["items"]
    seen = set()
    for line in split_items(text):
        iid = hashlib.sha1(f"{source}|{key_of(line)}".encode()).hexdigest()[:8]
        seen.add(iid)
        it = items.get(iid)
        if it is None or it["status"] == "closed":
            items[iid] = {"source": source, "text": line, "status": "new", "first_seen": iso(t),
                          "last_seen": iso(t), "tries": 0, "note": "", "told_at": None, "told_kind": None}
            continue
        it["text"], it["last_seen"] = line, iso(t)
        if it["status"] == "acked" and (mins_since(it.get("ack_until"), t) or -1) >= 0:
            it["status"], it["since"] = "new", iso(t)   # 메모한 기한이 지났는데 그대로 — 마스터가 다시 본다
        if it["status"] == "fixed":       # 마스터가 고쳤다는데 그대로 — 다시 마스터에게, 넘치면 사람에게
            it["tries"] += 1
            if it["tries"] >= MAX_TRIES:
                it["status"] = "human"
                it["note"] = (it["note"] + " — 마스터가 %d번 고쳤지만 다시 생김" % it["tries"]).strip(" —")
            else:
                it["status"] = "new"
                it["since"] = iso(t)
    for iid, it in items.items():
        if it["source"] == source and iid not in seen and it["status"] != "closed":
            it["status"], it["closed_at"] = "closed", iso(t)
            it["announce_close"] = bool(it.get("told_at"))


def group_of(iid, it):
    return it.get("group") or iid


def notify(st, t):
    out = []
    items = st["items"]
    open_groups = {group_of(i, it) for i, it in items.items() if it["status"] != "closed"}
    remind = t.hour >= REMIND_HOUR
    told_groups = set()
    for iid, it in sorted(items.items(), key=lambda kv: kv[1]["first_seen"]):
        s = it["status"]
        g = group_of(iid, it)
        if s == "human":
            last = parse(it["told_at"]) if it.get("told_kind") == "human" and it.get("told_at") else None
            due = last is None or (remind and last.astimezone(KST).date() < t.date())
            if g in told_groups:
                due = False
            if due:
                again = "" if last is None else " (아직 남음)"
                rep = items[g] if items.get(g, {}).get("status") == "human" else it   # 묶음은 뿌리 항목으로 말한다
                out.append(f"🙋 [{g}]{again} {rep['text']}\n   → 할 일: {rep['note'] or '(마스터가 적지 않음)'}")
            if due or g in told_groups:
                for j, o in items.items():        # 같은 묶음은 함께 알린 것으로 친다
                    if group_of(j, o) == g and o["status"] == "human":
                        o["told_at"], o["told_kind"] = iso(t), "human"
                told_groups.add(g)
        elif s == "new":
            m = mins_since(it.get("since") or it["first_seen"], t)
            if m is not None and m >= MASTER_GRACE and it.get("told_kind") != "nomaster":
                out.append(f"⏳ [{iid}] 마스터가 {int(m)}분째 손대지 않음 — {it['text']}")
                it["told_at"], it["told_kind"] = iso(t), "nomaster"
        elif s == "closed" and it.get("announce_close"):
            if g not in open_groups:          # 묶음에 아직 남은 항목이 있으면 '해결됨'은 미룬다
                out.append(f"🟢 [{g}] 해결됨 — {it['text']}")
                for j, o in items.items():
                    if group_of(j, o) == g:
                        o["announce_close"] = False
    # 오래된 닫힌 항목 치우기
    for iid in [i for i, it in st["items"].items()
                if it["status"] == "closed" and (mins_since(it.get("closed_at"), t) or 0) > KEEP_RESOLVED_H * 60]:
        del st["items"][iid]
    if out:
        return "📮 함대 알림 (마스터가 못 끝낸 것만)\n" + "\n".join(out)
    return ""


def show(items, as_json):
    if as_json:
        print(json.dumps(items, ensure_ascii=False, indent=1))
        return
    for iid, it in items.items():
        extra = f" · 시도 {it['tries']}" if it.get("tries") else ""
        note = f" · {it['note']}" if it.get("note") else ""
        print(f"[{iid}] {it['status']:<6} {it['source']:<6} {it['first_seen'][5:16]}{extra} — {it['text']}{note}")


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    cmd, args = argv[0], argv[1:]
    t = now()
    st = load()
    as_json = "--json" in args
    args = [a for a in args if a != "--json"]
    if cmd == "ingest":
        ingest(st, args[0], sys.stdin.read(), t)
        save(st)
    elif cmd == "pending":
        show({i: it for i, it in st["items"].items() if it["status"] == "new"}, as_json)
    elif cmd == "list":
        show(st["items"], as_json)
    elif cmd in ("resolve", "human", "ack"):
        hours, same = 24, None
        if "--hours" in args:
            k = args.index("--hours"); hours = float(args[k + 1]); del args[k:k + 2]
        if "--same" in args:
            k = args.index("--same"); same = args[k + 1]; del args[k:k + 2]
            if same not in st["items"]:
                print(f"없는 항목: {same}", file=sys.stderr)
                return 1
        iid, note = args[0], " ".join(args[1:]).strip()
        it = st["items"].get(iid)
        if not it:
            print(f"없는 항목: {iid}", file=sys.stderr)
            return 1
        if not note:
            print("한 줄 설명이 필요하다", file=sys.stderr)
            return 1
        it["note"] = note
        it["status"] = {"resolve": "fixed", "human": "human", "ack": "acked"}[cmd]
        if cmd == "ack":
            it["ack_until"] = iso(t + dt.timedelta(hours=hours))
        if cmd == "human":
            it["told_at"] = None if it.get("told_kind") != "human" else it["told_at"]
            if same:
                root = st["items"][same]
                it["group"] = group_of(same, root)
                if root.get("told_kind") == "human":     # 이미 알린 일 — 새로 보내지 않는다
                    it["told_at"], it["told_kind"] = root["told_at"], "human"
        save(st)
        print(f"[{iid}] → {it['status']}")
    elif cmd == "notify":
        msg = notify(st, t)
        save(st)
        if msg:
            print(msg)
    else:
        print(f"모르는 명령: {cmd}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
