"""비교 평가용 폴더를 만든다. 이미 쓰던 설정(역할 둘, 권한, 다른 Hook)이 들어 있다.
사용: mkfixture.py <만들 폴더> <스냅샷 폴더>   (스냅샷 폴더/t0 에 처음 상태를 남긴다)"""
import os, sys, json, shutil
d = sys.argv[1]
os.makedirs(os.path.join(d, ".claude", "agents"))
w = lambda p, t: open(os.path.join(d, p), "w", encoding="utf-8").write(t)
w("calc.py", "def average(nums):\n    return sum(nums) / len(nums)\n")
w(".claude/agents/researcher.md", "---\nname: researcher\ndescription: 자료를 찾는다.\ntools: Read, Grep, Glob\nmodel: sonnet\n---\n\n필요한 파일을 찾아 요약한다.\n")
w(".claude/agents/docs-writer.md", "---\nname: docs-writer\ndescription: 문서 초안을 쓴다. 문서 작업에만 맡긴다.\ncolor: green\n---\n\n# 규칙\n\n- 코드는 고치지 않는다.\n")
w(".claude/settings.json", json.dumps({"permissions": {"deny": ["Read(./.env)"]},
  "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo check"}]}]}}, indent=2, ensure_ascii=False) + "\n")
shutil.copytree(os.path.join(d, ".claude"), os.path.join(sys.argv[2], "t0", ".claude"))
