#!/usr/bin/env python3
"""Claude Code PostToolUse Hook: 에이전트가 이 Repo의 파이썬 파일을 고치면 자동 검사를 돌린다.
실패하면 종료 코드 2와 함께 결과를 돌려줘서, 에이전트가 다음 작업으로 넘어가기 전에 고치게 한다."""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    path = (json.load(sys.stdin).get("tool_input") or {}).get("file_path") or ""
except ValueError:
    path = ""
if not path.endswith(".py") or not os.path.realpath(path).startswith(os.path.realpath(ROOT) + os.sep):
    sys.exit(0)
out = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=ROOT, capture_output=True, text=True)
if out.returncode:
    sys.stderr.write("자동 검사가 실패했습니다. 고친 뒤에 다음 작업으로 넘어가세요.\n" + out.stderr[-3000:])
    sys.exit(2)
