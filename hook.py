#!/usr/bin/env python3
"""위임 기록 수집 Hook: 서브에이전트 위임 한 건을 data/delegations.jsonl에 기록한다.
Claude Code는 PostToolUse(인자 없음), Codex는 SubagentStart(인자 codex)에서 부른다."""
import glob
import json
import os
import sys
import time

DATA = os.environ.get("ORCH_DATA") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def save(rec):
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, "delegations.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def codex_project(cwd):
    """Hook 설정 파일(.codex/hooks.json)이 있는 가장 가까운 상위 폴더가 설정을 적용한 폴더다."""
    d = cwd
    while d and d != os.path.dirname(d):
        if os.path.exists(os.path.join(d, ".codex", "hooks.json")):
            return d
        d = os.path.dirname(d)
    return cwd


def codex():
    """Codex가 자식 세션을 시작할 때 알려 주는 역할·부모 세션·자식 ID·자식 원문 경로를 적는다.
    요청 원문은 Codex가 암호화해 넘기지 않는다. 수행과 결과는 자식이 끝난 뒤 프로그램이 자식 원문에서 읽는다."""
    p = json.load(sys.stdin)
    if p.get("hook_event_name") != "SubagentStart":
        return
    save({
        "id": p.get("agent_id"),
        "product": "codex",
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "project": codex_project(p.get("cwd") or ""),
        "session_id": p.get("session_id"),
        "role": p.get("agent_type"),
        "request": None,
        "child_id": p.get("agent_id"),
        "child_transcript": p.get("transcript_path"),
        "model": p.get("model"),
    })


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text")
    if isinstance(content, dict):
        return text_of(content.get("content", ""))
    return ""


def main():
    p = json.load(sys.stdin)
    if p.get("tool_name") not in ("Agent", "Task"):
        return
    tool_input = p.get("tool_input") or {}
    resp = p.get("tool_response")
    transcript = p.get("transcript_path", "")
    sub_dir = os.path.join(transcript[:-len(".jsonl")], "subagents") if transcript.endswith(".jsonl") else ""

    child_id = resp.get("agentId") if isinstance(resp, dict) else None
    meta = {}
    for m in glob.glob(os.path.join(sub_dir, "*.meta.json")) if sub_dir else []:
        try:
            d = json.load(open(m, encoding="utf-8"))
        except Exception:
            continue
        if d.get("toolUseId") == p.get("tool_use_id"):
            meta = d
            child_id = child_id or os.path.basename(m)[len("agent-"):-len(".meta.json")]

    model, effort, actions, seen = meta.get("model"), None, [], set()
    child_path = os.path.join(sub_dir, f"agent-{child_id}.jsonl") if child_id and sub_dir else ""
    if os.path.exists(child_path):
        for line in open(child_path, encoding="utf-8"):
            try:
                entry = json.loads(line)
            except Exception:
                continue
            msg = entry.get("message") or {}
            if msg.get("role") != "assistant":
                continue
            model = model or msg.get("model")
            effort = effort or entry.get("effort")
            for c in msg.get("content") or []:
                if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("id") not in seen:
                    seen.add(c.get("id"))  # 자식 원문에는 같은 호출이 두 번 적히기도 한다
                    i = c.get("input") or {}
                    arg = i.get("file_path") or i.get("command") or i.get("pattern") or ""
                    actions.append(f"{c.get('name')} {arg}".strip())

    save({
        "id": p.get("tool_use_id"),
        "product": "claude",
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "project": os.environ.get("CLAUDE_PROJECT_DIR") or p.get("cwd"),
        "session_id": p.get("session_id"),
        "transcript_path": transcript,
        "role": tool_input.get("subagent_type"),
        "request": tool_input.get("prompt"),
        "child_id": child_id,
        "child_transcript": child_path if os.path.exists(child_path) else None,
        "model": model,  # 없으면 GUI에서 "확인 불가"로 표시
        "effort": effort,  # 자식이 실제로 실행된 추론 단계
        "actions": actions,
        "result": text_of(resp),
    })


if __name__ == "__main__":
    is_codex = sys.argv[1:] == ["codex"]
    try:
        codex() if is_codex else main()
    except Exception as e:  # hook 실패가 에이전트의 작업을 막지 않게 한다
        print(f"orchestration hook error: {e}", file=sys.stderr)
    if is_codex:
        print("{}")  # Codex는 Hook의 표준 출력을 JSON으로 읽는다
