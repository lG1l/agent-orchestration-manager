"""자동 회귀 검사. 실행: python3 -m unittest discover -s tests -v

임시 폴더만 쓰고 실제 ~/.claude, ~/.codex, data/ 는 건드리지 않는다.
Claude Code와 Codex가 설치되어 있지 않아도 돈다. 위임 기록은 실제 세션이 아니라 같은 모양으로 지어낸 입력으로 검사한다.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.realpath(tempfile.mkdtemp(prefix="orch-test-"))
os.environ.update(ORCH_DATA=os.path.join(ROOT, "data"), ORCH_USER_AGENTS=os.path.join(ROOT, "user-claude"),
                  ORCH_CODEX_AGENTS=os.path.join(ROOT, "user-codex"))
os.environ.pop("CLAUDE_PROJECT_DIR", None)  # Claude Code 세션 안에서 돌려도 hook.py가 시험용 폴더를 기록하게
sys.path.insert(0, HERE)
import app  # noqa: E402  환경 변수를 정한 뒤에 불러와야 임시 폴더를 쓴다

CATALOG = {"synced": True, "all_efforts": ["low", "medium", "high"], "aliases": [],
           "models": [{"id": "model-a", "efforts": ["low", "medium"]}]}
needs_toml = unittest.skipUnless(app.tomllib, "Codex 역할 파일(TOML)은 Python 3.11 이상에서만 다룬다")

RESEARCHER = """---
name: researcher
description: 코드를 읽고 조사한다
tools: Read, Grep
model: haiku
color: blue
---

읽기만 한다.
"""
EXPLORER = """# 손으로 단 주석
name = "explorer"
description = "구조를 요약한다"
nickname_candidates = ["Scout"]
developer_instructions = \"\"\"
읽기만 한다.
\"\"\"

[mcp_servers.docs]
command = "docs-server"
"""


def tearDownModule():
    shutil.rmtree(ROOT, ignore_errors=True)


class Case(unittest.TestCase):
    def setUp(self):
        for d in ("data", "user-claude", "user-codex"):
            shutil.rmtree(os.path.join(ROOT, d), ignore_errors=True)
            os.makedirs(os.path.join(ROOT, d))
        self.project = tempfile.mkdtemp(prefix="proj-", dir=ROOT)
        self.catalog = app.product_models
        app.product_models = lambda product: CATALOG  # 이 기기에 설치된 제품의 모델 목록에 기대지 않는다
        self.addCleanup(setattr, app, "product_models", self.catalog)

    def path(self, *parts):
        return os.path.join(self.project, *parts)

    def put(self, text, *parts):
        app.write_text(self.path(*parts), text)
        return self.path(*parts)

    def role(self, name):
        return next(r for r in app.folder_roles(self.project) if r["name"] == name)

    def apply(self, roles):
        changes, problems = app.plan(self.project, roles)
        self.assertFalse([p for p in problems if p["level"] == "error"], problems)
        return app.apply_changes(self.project, changes)

    def new_role(self, product, name, **fields):
        spec = app.PRODUCTS[product]
        return {"product": product, "name": name, "path": self.path(spec["dir"], name + spec["ext"]),
                "model": "", "effort": "", "description": "설명", "body": "지침", **fields}


class ClaudeRoles(Case):
    def test_edit_keeps_unknown_fields_and_second_apply_changes_nothing(self):
        path = self.put(RESEARCHER, ".claude", "agents", "researcher.md")
        r = self.role("researcher")
        self.assertEqual((r["source"], r["model"], r["body"]), ("프로젝트", "haiku", "읽기만 한다."))
        r.update(model="sonnet", body="읽기만 한다.\n다섯 줄로 보고한다.")
        self.apply([r])
        text = app.read_text(path)
        self.assertIn("tools: Read, Grep", text)
        self.assertIn("color: blue", text)
        self.assertIn("model: sonnet", text)
        self.assertTrue(text.endswith("다섯 줄로 보고한다.\n"))
        changes, _ = app.plan(self.project, app.folder_roles(self.project))
        self.assertEqual([c for c in changes if c[1] != c[2]], [])  # 두 번째 적용은 아무것도 바꾸지 않는다

    def test_value_written_over_several_lines_is_read_and_replaced_whole(self):
        path = self.put("---\nname: researcher\ndescription: >\n  코드를 읽고\n  조사한다.\ntools: Read\n---\n\n읽기만 한다.\n",
                        ".claude", "agents", "researcher.md")
        r = self.role("researcher")
        self.assertEqual(r["description"], "코드를 읽고 조사한다.")
        self.apply([dict(r, model="haiku")])  # 다른 항목만 고치면 여러 줄 값은 원문 그대로
        self.assertIn("description: >\n  코드를 읽고\n  조사한다.\ntools: Read\nmodel: haiku\n---", app.read_text(path))
        self.apply([dict(self.role("researcher"), description="새 설명")])  # 고치면 이어진 줄까지 한 줄로 바뀐다
        self.assertIn("name: researcher\ndescription: 새 설명\ntools: Read\nmodel: haiku\n---", app.read_text(path))

    def test_file_without_a_header_gets_its_name_and_crlf_stays_crlf(self):
        path = self.path(".claude", "agents", "plain.md")
        os.makedirs(os.path.dirname(path))
        with open(path, "wb") as f:
            f.write("첫 줄.\r\n둘째 줄.\r\n".encode())
        self.apply([dict(self.role("plain"), description="설명")])
        with open(path, "rb") as f:
            self.assertEqual(f.read().decode(), "---\r\nname: plain\r\ndescription: 설명\r\n---\r\n\r\n첫 줄.\r\n둘째 줄.\r\n")

    def test_personal_role_is_listed_with_its_source(self):
        app.write_text(os.path.join(app.USER_AGENTS, "planner.md"), "---\nname: planner\ndescription: 계획\n---\n\n계획한다.\n")
        self.put(RESEARCHER, ".claude", "agents", "researcher.md")
        self.assertEqual({r["name"]: r["source"] for r in app.folder_roles(self.project)},
                         {"researcher": "프로젝트", "planner": "개인 공통"})

    def test_project_instruction_files_are_shown_as_they_are(self):
        self.assertEqual(app.project_docs(self.project), [])
        path = self.put("# 지침\n한국어로 답한다.\n", "AGENTS.md")
        self.assertEqual(app.project_docs(self.project), [{"path": path, "text": "# 지침\n한국어로 답한다.\n"}])

    def test_file_outside_role_folders_is_never_written(self):
        outside = self.put("그대로", "notes.md")
        changes, _ = app.plan(self.project, [{"product": "claude", "name": "notes", "path": outside, "description": "x", "body": "y"}])
        self.assertNotIn(outside, [c[0] for c in changes])


class Hooks(Case):
    def test_existing_settings_survive_and_hook_is_added_once(self):
        settings = self.put(json.dumps({"permissions": {"allow": ["Read"]}, "hooks": {
            "PostToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo mine"}]}]}}), ".claude", "settings.json")
        self.apply([self.new_role("claude", "writer")])
        self.apply(app.folder_roles(self.project))
        cfg = json.loads(app.read_text(settings))
        self.assertEqual(cfg["permissions"], {"allow": ["Read"]})
        post = cfg["hooks"]["PostToolUse"]
        self.assertEqual(post[0]["hooks"][0]["command"], "echo mine")
        self.assertEqual([e["hooks"][0]["command"] for e in post[1:]], [app.HOOK_CMD])
        self.assertTrue(app.hook_installed(self.project, "claude"))

    def test_settings_file_keeps_its_own_indent_width(self):
        path = self.put(json.dumps({"permissions": {"deny": ["Read(./.env)"]}}, indent=4), ".claude", "settings.json")
        self.apply([])
        self.assertTrue(app.read_text(path).startswith('{\n    "permissions": {\n        "deny": ['))
        self.assertTrue(app.hook_installed(self.project, "claude"))

    def test_hook_left_by_a_moved_program_folder_is_replaced_in_place(self):
        stale = 'python3 "/somewhere/else/hook.py" || true'
        settings = self.put(json.dumps({"hooks": {"PostToolUse": [
            {"matcher": "Agent|Task", "hooks": [{"type": "command", "command": stale}]}]}}), ".claude", "settings.json")
        self.assertFalse(app.hook_installed(self.project, "claude"))
        self.apply([self.new_role("claude", "writer")])
        post = json.loads(app.read_text(settings))["hooks"]["PostToolUse"]
        self.assertEqual([e["hooks"][0]["command"] for e in post], [app.HOOK_CMD])

    def test_broken_settings_file_blocks_apply(self):
        self.put("{ not json", ".claude", "settings.json")
        _, problems = app.plan(self.project, [self.new_role("claude", "writer")])
        self.assertTrue(any(p["level"] == "error" for p in problems))

    @needs_toml
    def test_each_product_gets_its_own_hook_file(self):
        self.apply([self.new_role("codex", "explorer")])
        self.assertFalse(os.path.exists(self.path(".claude", "settings.json")))  # Codex 역할만 있는 폴더
        start = json.loads(app.read_text(self.path(".codex", "hooks.json")))["hooks"]["SubagentStart"]
        self.assertEqual(start, [{"hooks": [{"type": "command", "command": app.CODEX_HOOK_CMD}]}])
        self.apply(app.folder_roles(self.project) + [self.new_role("claude", "writer")])
        self.assertTrue(app.hook_installed(self.project, "claude") and app.hook_installed(self.project, "codex"))


@needs_toml
class CodexRoles(Case):
    def test_edit_keeps_comments_unknown_keys_and_tables(self):
        path = self.put(EXPLORER, ".codex", "agents", "explorer.toml")
        r = self.role("explorer")
        self.assertEqual((r["product"], r["description"], r["body"]), ("codex", "구조를 요약한다", "읽기만 한다."))
        r.update(model="model-a", effort="low", body='읽기만 한다.\n"따옴표"와 \\역슬래시\\도 둔다.')
        self.apply([r])
        text = app.read_text(path)
        self.assertTrue(text.startswith("# 손으로 단 주석\n"))
        self.assertLess(text.index('model = "model-a"'), text.index("[mcp_servers.docs]"))  # 새 키가 표 안으로 들어가지 않는다
        d = app.tomllib.loads(text)
        self.assertEqual((d["nickname_candidates"], d["mcp_servers"]), (["Scout"], {"docs": {"command": "docs-server"}}))
        self.assertEqual((d["model"], d["model_reasoning_effort"]), ("model-a", "low"))
        self.assertEqual(self.role("explorer")["body"], '읽기만 한다.\n"따옴표"와 \\역슬래시\\도 둔다.')
        changes, _ = app.plan(self.project, app.folder_roles(self.project))
        self.assertEqual([c for c in changes if c[1] != c[2]], [])

    def test_personal_codex_role_is_read_only(self):
        personal = os.path.join(app.CODEX_AGENTS, "helper.toml")
        app.write_text(personal, 'name = "helper"\ndescription = "돕는다"\ndeveloper_instructions = "짧게 답한다."\n')
        r = self.role("helper")
        self.assertEqual(r["source"], "개인 공통")
        r["description"] = "화면에서 고침"
        changes, _ = app.plan(self.project, [r])
        self.assertNotIn(personal, [c[0] for c in changes])

    def test_broken_toml_is_shown_but_not_touched(self):
        path = self.put('name = "broken\n', ".codex", "agents", "broken.toml")
        r = self.role("broken")
        self.assertTrue(r["error"])
        changes, problems = app.plan(self.project, [r])
        self.assertNotIn(path, [c[0] for c in changes])
        self.assertTrue(any("문법 오류" in p["message"] for p in problems))


class Validation(Case):
    def messages(self, roles, level):
        return [p["message"] for p in app.plan(self.project, roles)[1] if p["level"] == level]

    def test_new_role_needs_a_description_and_a_valid_name(self):
        self.assertTrue(any("설명이 비어" in m for m in self.messages([self.new_role("claude", "writer", description="")], "error")))
        self.assertTrue(any("역할 이름" in m for m in self.messages([self.new_role("claude", "Bad Name")], "error")))

    def test_same_name_twice_in_one_folder_is_reported(self):
        self.put(RESEARCHER, ".claude", "agents", "researcher.md")
        self.put(RESEARCHER, ".claude", "agents", "copy.md")
        self.assertEqual(len([m for m in self.messages(app.folder_roles(self.project), "warn") if "같은 이름" in m]), 2)

    def test_name_shared_with_a_personal_role_and_unknown_model_are_warnings(self):
        app.write_text(os.path.join(app.USER_AGENTS, "researcher.md"), RESEARCHER)
        self.put(RESEARCHER, ".claude", "agents", "researcher.md")
        warns = self.messages(app.folder_roles(self.project), "warn")
        self.assertTrue(any("개인 공통 역할과 이름이 같습니다" in m for m in warns))
        self.assertTrue(any("모델 'haiku'" in m for m in warns))  # 검사용 모델 목록에는 model-a만 있다

    def test_effort_the_model_does_not_support_is_a_warning(self):
        warns = self.messages([self.new_role("claude", "writer", model="model-a", effort="high")], "warn")
        self.assertTrue(any("추론 단계 'high'" in m for m in warns))


class ConflictAndRestore(Case):
    def test_file_changed_outside_after_reading_blocks_the_apply(self):
        path = self.put(RESEARCHER, ".claude", "agents", "researcher.md")
        roles = app.folder_roles(self.project)
        base = {r["path"]: r["hash"] for r in roles}
        roles[0]["description"] = "화면에서 고침"
        app.write_text(path, RESEARCHER + "밖에서 덧붙인 줄.\n")
        changes, _ = app.plan(self.project, roles)
        self.assertEqual(app.conflicts_of(changes, base), [path])

    def test_restore_reverts_only_files_still_as_the_program_wrote_them(self):
        kept = self.put(RESEARCHER, ".claude", "agents", "researcher.md")
        self.apply(app.folder_roles(self.project))  # 첫 적용: Hook만 들어간다
        r = self.role("researcher")
        r["description"] = "고친 설명"
        new = self.new_role("claude", "writer")
        self.apply([r, new])
        app.write_text(kept, app.read_text(kept) + "밖에서 덧붙인 줄.\n")
        view = app.history_view(self.project)
        self.assertEqual([bool(h.get("restorable")) for h in view], [True, False])  # 역할 파일이 든 가장 최근 적용만
        self.assertEqual(view[0]["skipped"], [kept])
        out = app.restore(self.project, view[0]["id"])
        self.assertEqual((out["written"], out["skipped"]), ([new["path"]], [kept]))
        self.assertFalse(os.path.exists(new["path"]))
        self.assertIn("밖에서 덧붙인 줄.", app.read_text(kept))  # 밖에서 고친 파일은 덮어쓰지 않는다
        self.assertTrue(app.hook_installed(self.project, "claude"))  # 기록 수집 설정은 되돌리지 않는다
        self.assertIn("error", app.restore(self.project, view[0]["id"]))  # 같은 적용을 두 번 되돌릴 수 없다
        self.assertFalse(any(h.get("restorable") for h in app.history_view(self.project)))  # 그 앞의 적용으로 더 거슬러 가지 않는다

    def test_applies_at_the_same_instant_get_different_ids(self):
        self.addCleanup(setattr, app.time, "time", app.time.time)
        app.time.time = lambda: 1800000000.0
        self.put(RESEARCHER, ".claude", "agents", "researcher.md")
        self.apply(app.folder_roles(self.project))
        self.apply([self.new_role("claude", "writer")])
        ids = [h["id"] for h in app.load_history()]
        self.assertEqual(len(set(ids)), 2, ids)

    def test_failure_in_the_middle_rolls_back_what_was_written(self):
        first = self.put(RESEARCHER, ".claude", "agents", "researcher.md")
        blocked = self.path(".claude", "agents", "blocked.md")
        os.makedirs(blocked)  # 같은 이름의 폴더가 있어 파일을 쓸 수 없다
        out = app.apply_changes(self.project, [(first, RESEARCHER, "바뀐 내용\n"), (blocked, "", "새 파일\n")])
        self.assertEqual((out["written"], out["rolled_back"]), ([], [first]))
        self.assertEqual(app.read_text(first), RESEARCHER)
        self.assertEqual(app.load_history(), [])

    def test_file_that_failed_while_being_written_is_put_back_too(self):
        path = self.put(RESEARCHER, ".claude", "agents", "researcher.md")
        out = app.apply_changes(self.project, [(path, RESEARCHER, "깨진 글자 \udcff\n")])  # 쓰는 도중에 인코딩 오류
        self.assertEqual((out["written"], "error" in out), ([], True))
        self.assertEqual(app.read_text(path), RESEARCHER)


class Delegations(Case):
    """Hook에 실제 제품이 넘기는 것과 같은 모양의 입력을 넣어 기록·조회·원문 대조를 검사한다."""

    def hook(self, payload, *args):
        out = subprocess.run([sys.executable, os.path.join(HERE, "hook.py"), *args], input=json.dumps(payload),
                             capture_output=True, text=True, env=dict(os.environ))
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout

    def lines(self, name, rows):
        path = os.path.join(ROOT, "data", name)
        app.write_text(path, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        return path

    def test_claude_delegation_is_recorded_and_matches_the_transcript(self):
        transcript = self.lines("parent.jsonl", [
            {"message": {"role": "assistant", "content": [{"type": "tool_use", "id": "toolu_1", "name": "Agent",
                                                         "input": {"subagent_type": "researcher", "prompt": "구조를 조사해 줘"}}]}},
            {"message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1",
                                                    "content": [{"type": "text", "text": "함수가 하나 있습니다."}]}]}}])
        self.lines("parent/subagents/agent-abc.jsonl", [{"effort": "low", "message": {"role": "assistant", "model": "model-a", "content": [
            {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "calc.py"}}]}}])
        app.write_text(os.path.join(ROOT, "data", "parent", "subagents", "agent-abc.meta.json"), json.dumps({"toolUseId": "toolu_1"}))
        self.assertEqual(self.hook({"tool_name": "Agent", "tool_use_id": "toolu_1", "session_id": "s1", "transcript_path": transcript,
                                    "cwd": self.project, "tool_input": {"subagent_type": "researcher", "prompt": "구조를 조사해 줘"},
                                    "tool_response": {"agentId": "abc", "content": [{"type": "text", "text": "함수가 하나 있습니다."}]}}), "")
        self.hook({"tool_name": "Bash", "tool_use_id": "toolu_2"})  # 위임이 아닌 도구는 적지 않는다
        (rec,) = app.load_delegations(self.project)
        self.assertEqual((rec["product"], rec["role"], rec["child_id"], rec["model"], rec["effort"], rec["actions"], rec["result"]),
                         ("claude", "researcher", "abc", "model-a", "low", ["Read calc.py"], "함수가 하나 있습니다."))
        self.assertEqual(app.raw_compare(rec)["match"], {"request": True, "role": True, "result": True})

    def test_codex_delegation_reads_only_the_childs_own_part_of_the_rollout(self):
        rows = [("session_meta", {"parent_thread_id": "p1", "agent_role": "explorer", "subagent_history_start_ordinal": 3}),
                ("turn_context", {"model": "parent-model", "effort": "high"}),  # 여기부터 두 줄은 부모에게서 복사된 구간
                ("response_item", {"type": "function_call", "name": "spawn_agent", "arguments": "{}"}),
                ("turn_context", {"model": "model-a", "effort": "low"}),
                ("response_item", {"type": "custom_tool_call", "name": "exec", "input": 'await shell({cmd: "cat calc.py"})'}),
                ("event_msg", {"type": "task_complete", "last_agent_message": "함수가 하나 있습니다."})]
        rollout = self.lines("child.jsonl", [{"ordinal": i, "type": t, "payload": p} for i, (t, p) in enumerate(rows)])
        os.makedirs(self.path(".codex"))
        app.write_text(self.path(".codex", "hooks.json"), "{}")
        os.makedirs(self.path("src"))
        payload = {"hook_event_name": "SubagentStart", "session_id": "p1", "agent_id": "c1", "agent_type": "explorer",
                   "transcript_path": rollout, "cwd": self.path("src"), "model": "model-a"}
        self.assertEqual(self.hook(payload, "codex").strip(), "{}")  # Codex는 Hook의 출력을 JSON으로 읽는다
        self.assertEqual(self.hook({"hook_event_name": "PostToolUse"}, "codex").strip(), "{}")
        (rec,) = app.load_delegations(self.project)  # 하위 폴더에서 불러도 설정을 적용한 폴더의 기록이 된다
        self.assertEqual((rec["product"], rec["request"], rec["applied_role"], rec["effort"], rec["actions"], rec["result"], rec["state"]),
                         ("codex", None, "explorer", "low", ["exec cat calc.py"], "함수가 하나 있습니다.", "완료"))
        self.assertEqual(app.raw_compare(rec)["match"], {"request": None, "role": True, "parent": True, "result": True})
        os.remove(rollout)  # 끝난 세션은 원문이 지워져도 읽어 둔 내용이 남는다
        self.assertEqual(app.load_delegations(self.project)[0]["result"], "함수가 하나 있습니다.")

    def test_hook_never_fails_the_agent_on_bad_input(self):
        out = subprocess.run([sys.executable, os.path.join(HERE, "hook.py")], input="not json", capture_output=True, text=True, env=dict(os.environ))
        self.assertEqual(out.returncode, 0)


class Http(Case):
    def setUp(self):
        super().setUp()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        self.port, self.old_port = self.server.server_address[1], app.PORT
        app.PORT = self.port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(setattr, app, "PORT", self.old_port)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, path, body=None, origin=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=None if body is None else json.dumps(body).encode(),
                                     headers={"Origin": origin or f"http://127.0.0.1:{self.port}"})
        with urllib.request.urlopen(req) as res:
            return json.loads(res.read())

    def test_requests_from_other_sites_are_refused(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/state", origin="http://evil.example")
        self.assertEqual(e.exception.code, 403)

    def test_folder_holding_the_personal_role_folder_cannot_be_registered(self):
        spec = app.PRODUCTS["codex"]
        self.addCleanup(spec.update, user_dir=spec["user_dir"])
        spec["user_dir"] = self.path(".codex", "agents")  # 이 폴더가 홈 폴더인 경우
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/folders", {"path": self.project})
        self.assertEqual(e.exception.code, 400)
        self.assertNotIn(self.project, app.load_library()["folders"])

    def test_request_missing_a_field_gets_an_error_answer(self):
        with self.assertRaises(urllib.error.HTTPError) as e:
            self.call("/api/apply", {"project": self.project, "roles": []})  # base 없이는 외부 수정을 가려낼 수 없다
        self.assertEqual(e.exception.code, 400)
        self.assertFalse(os.path.exists(self.path(".claude", "settings.json")))

    def test_set_versions_pile_up_and_record_their_products(self):
        roles = [{"product": "claude", "name": "a"}, {"product": "codex", "name": "b"}]
        self.assertEqual(self.call("/api/sets", {"name": "팀", "roles": roles})["version"], 1)
        self.assertEqual(self.call("/api/sets", {"name": "팀", "roles": roles[:1]})["version"], 2)
        versions = self.call("/api/state")["sets"]["팀"]
        self.assertEqual([(v["version"], v["products"]) for v in versions], [(1, ["claude", "codex"]), (2, ["claude"])])

    def test_apply_with_a_stale_base_writes_nothing(self):
        path = self.put(RESEARCHER, ".claude", "agents", "researcher.md")
        state = self.call("/api/roles?project=" + urllib.request.quote(self.project))
        state["roles"][0]["description"] = "화면에서 고침"
        app.write_text(path, RESEARCHER + "밖에서 덧붙인 줄.\n")
        body = {"project": self.project, "roles": state["roles"], "base": state["base"]}
        self.assertEqual(self.call("/api/preview", body)["conflicts"], [path])
        out = self.call("/api/apply", body)
        self.assertEqual((out["written"], out["conflicts"]), ([], [path]))
        self.assertFalse(os.path.exists(self.path(".claude", "settings.json")))
        fresh = self.call("/api/roles?project=" + urllib.request.quote(self.project))  # 다시 읽으면 적용된다
        fresh["roles"][0]["description"] = "화면에서 고침"
        out = self.call("/api/apply", {"project": self.project, "roles": fresh["roles"], "base": fresh["base"]})
        self.assertEqual(len(out["written"]), 2)
        after = self.call("/api/roles?project=" + urllib.request.quote(self.project))
        self.assertEqual((after["hook"]["claude"], after["roles"][0]["external"], len(after["history"])), (True, False, 1))


if __name__ == "__main__":
    unittest.main()
