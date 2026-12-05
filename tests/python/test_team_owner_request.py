"""A team step of a job the owner asked for counts as the owner's request for owner-only tools (javis_improve).

    python tests/run.py team_owner_request -v

`TeamRunner._owner_request` traces the step's job through stored rows only, never model text:
- `msg:<session>:<id>` and `chat:<session>:<id>` must point at a message the owner wrote in THIS team's session;
- `leader:<turn>#opN` must name a leader turn that answered an owner message (team_replies.turn_id);
- proposals, Auto, mandates, another team's session, an agent's message or a missing row give 0.
The runner puts the id in the request; the host copies it into the turn as `owner_request` (la_chu stays False), and
`self_upgrade.owner_turn` accepts a team turn only when it is set. No model, no network.
"""
from _paths import ROOT, SERVER  # noqa: E402,F401
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace

os.environ["JAVIS_STATE_DIR"] = tempfile.mkdtemp(prefix="javis-team-owner-req-")
D = Path(tempfile.mkdtemp(prefix="javis-team-owner-req-w-"))

import self_upgrade as SU  # noqa: E402
import team_runner as TR  # noqa: E402
import team_store  # noqa: E402
import turn_context  # noqa: E402

fails = []


def check(name, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  {str(extra)[:500]}" if extra and not cond else ""))
    if not cond:
        fails.append(name)


MSGS = {("s1", 10): {"id": 10, "author_kind": "owner"},
        ("s1", 11): {"id": 11, "author_kind": "agent", "author_ref": "a1"},
        ("s1", 12): {"id": 12, "author_kind": "system"},
        ("s2", 20): {"id": 20, "author_kind": "owner"}}


class Sessions:
    def team_message(self, sid, mid):
        return MSGS.get((sid, int(mid)))


teams = team_store.TeamStore(D / "team.sqlite3")
for mid, key, turn in ((10, "lead", "tu_owner"), (11, "lead", "tu_agent")):
    teams.queue_replies("t1", mid, [key])
    att = teams.claim_reply("t1", mid, key)
    check(f"ghi lượt trả lời {turn}", teams.settle_reply("t1", mid, key, "done", attempt=att, turn_id=turn))
check("reply_by_turn tìm theo turn_id", (teams.reply_by_turn("t1", "tu_owner") or {}).get("message_id") == 10)
check("reply_by_turn: lượt lạ, nhóm khác, rỗng thì None", teams.reply_by_turn("t1", "tu_x") is None
      and teams.reply_by_turn("t2", "tu_owner") is None and teams.reply_by_turn("t1", "") is None)

runner = SimpleNamespace(teams=teams, sessions=Sessions())
team = {"team_id": "t1", "session_id": "s1"}


def req(src, team_id="t1"):
    return TR.TeamRunner._owner_request(runner, team, {"id": "k1", "team_id": team_id, "source_ref": src})


check("chủ giao trong nhóm (msg:)", req("msg:s1:10") == 10)
check("thành viên mở việc khi trả lời chủ (chat:)", req("chat:s1:10") == 10)
check("trưởng nhóm mở việc trong lượt trả lời chủ (leader:)", req("leader:tu_owner#op0") == 10)
check("trưởng nhóm mở việc khi trả lời tin của trợ lý: không", req("leader:tu_agent#op1") == 0)
check("lượt trưởng nhóm không trả lời tin nào: không", req("leader:tu_none#op0") == 0)
check("tin của trợ lý hay hệ thống: không", req("msg:s1:11") == 0 and req("chat:s1:12") == 0)
check("tin của chủ ở phiên nhóm khác: không", req("msg:s2:20") == 0)
check("đề xuất, Auto, mandate, rỗng: không", all(req(s) == 0 for s in (
    "proposal:s1:10", "pulse:lead:x", "mandate:t1:x", "", "msg:s1:abc", "msg:s1")))
check("việc của nhóm khác: không", req("msg:s1:10", team_id="t2") == 0)
check("không có việc: không", TR.TeamRunner._owner_request(runner, team, None) == 0)

# step_live: the host's answer, right before each write, to "may this step still act" (TeamRunner._still_valid).
TASKS = {"k1": {"id": "k1", "status": "team_running", "team_rev": 1}}
MEMBERS = {("t1", "a1")}
live = SimpleNamespace(teams=SimpleNamespace(is_active_member=lambda t, a: (t, a) in MEMBERS, get=lambda t: {}),
                       tasks=SimpleNamespace(get_task=lambda i: TASKS.get(i)))
live._still_valid = lambda *a: TR.TeamRunner._still_valid(live, *a)


def step_live(*a):
    return TR.TeamRunner.step_live(live, *a)


check("step_live: việc đang chạy đúng phiên bản", step_live("t1", "a1", "k1", 1, "member") == "done")
check("step_live: thành viên đã rời", step_live("t1", "a9", "k1", 1, "member") == "member_left")
TASKS["k1"]["team_rev"] = 2
check("step_live: việc đã giao lại (phiên bản tăng)", step_live("t1", "a1", "k1", 1, "member") == "old_revision")
TASKS["k1"].update(team_rev=1, status="cancelled")
check("step_live: việc đã huỷ", step_live("t1", "a1", "k1", 1, "member") == "late_cancelled")
check("step_live: việc không còn", step_live("t1", "a1", "k0", 1, "member") == "late_cancelled")
TASKS["k1"]["status"] = "team_running"

SU.wire(team_check=step_live)
turn = dict(turn_context.make("team", chat_id="t1"), owner_request=req("leader:tu_owner#op0"), team_agent="a1",
            execution={"team_id": "t1", "task_id": "k1", "job_revision": 1, "role": "member"})
check("lượt nhóm có owner_request, việc còn chạy: owner_turn nhận", SU.owner_turn(turn) and turn["la_chu"] is False)
TASKS["k1"]["status"] = "cancelled"
check("lượt nhóm có owner_request nhưng việc vừa bị huỷ: owner_turn từ chối", not SU.owner_turn(turn))
TASKS["k1"]["status"] = "team_running"
check("lượt nhóm không có: owner_turn từ chối", not SU.owner_turn(turn_context.make("team", chat_id="t1")))

src = (ROOT / "server" / "team_runner.py").read_text(encoding="utf-8")
check("chỉ bước có công cụ mới mang owner_request",
      '"owner_request": self._owner_request(team, task) if tool_turn else 0' in src)
main_src = (ROOT / "server" / "main.py").read_text(encoding="utf-8")
check("host chép owner_request vào lượt nhóm, không kế thừa",
      'ambient["owner_request"] = max(0, int(req.get("owner_request") or 0)) if ambient.get("kenh") == "team" else 0'
      in main_src)

if fails:
    print(f"\n{len(fails)} FAIL")
    raise SystemExit(1)
print("\nTẤT CẢ OK")
