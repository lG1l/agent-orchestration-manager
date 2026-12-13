# AGENTS.md

이 Repo의 운영 지침은 `CLAUDE.md` 한 곳에 있다. Codex로 이 Repo에서 일할 때도 먼저 `CLAUDE.md`를 읽고 그대로 따른다.
개발은 Claude Code로 했다. 이 파일은 Codex 사용자가 같은 규칙으로 일할 수 있게 둔 안내다.

Claude Code에서는 Hook이 자동으로 해 주는 일을 Codex에서는 직접 한다.
- `.py` 파일을 고친 뒤: `python3 -m unittest discover -s tests`
- 커밋하기 전: `python3 .claude/hooks/check_public.py --changes`
- push하기 전: `python3 .claude/hooks/check_public.py --all`, 그리고 사람에게 확인받는다.
- 동작 확인 절차: `.claude/skills/verify/SKILL.md`

하지 않는 것:
- `~/.codex/`, `~/.claude/agents/`를 직접 고치지 않는다. 비밀값 파일을 읽지 않는다.
- 패키지를 추가하지 않는다. 요청받지 않은 기능을 넣지 않는다.
