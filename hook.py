#!/usr/bin/env python3
"""Claude Code PostToolUse hook: 서브에이전트 위임 한 건을 data/delegations.jsonl에 기록한다."""
import glob
import json
import os
import sys
import time

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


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
            d = json.load(open(m))
        except Exception:
            continue
        if d.get("toolUseId") == p.get("tool_use_id"):
            meta = d
            child_id = child_id or os.path.basename(m)[len("agent-"):-len(".meta.json")]

    model, effort, actions, seen = meta.get("model"), None, [], set()
    child_path = os.path.join(sub_dir, f"agent-{child_id}.jsonl") if child_id and sub_dir else ""
    if os.path.exists(child_path):
        for line in open(child_path):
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

    rec = {
        "id": p.get("tool_use_id"),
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
    }
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, "delegations.jsonl"), "a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # hook 실패가 Claude Code 작업을 막지 않게 한다
        print(f"orchestration hook error: {e}", file=sys.stderr)
