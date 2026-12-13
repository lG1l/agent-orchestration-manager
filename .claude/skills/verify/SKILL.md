---
name: verify
description: 이 Repo의 변경이 실제로 동작하는지 확인하고 증빙을 남기는 절차. app.py·hook.py·index.html을 고친 뒤, 커밋하기 전, README나 보고서에 "확인했다"고 적기 전에 쓴다.
---

# 동작 확인 절차

실제 데이터(`data/`)와 개인 폴더(`~/.claude`, `~/.codex`)를 건드리지 않고 확인한다. 임시 폴더 하나를 정해 `$T`로 쓴다.

## 1. 자동 검사
```bash
python3 -m unittest discover -s tests
```
`tomllib`이 없는 Python(3.10 이하)이 있으면 그걸로도 한 번 돌린다. Codex 역할 파일 검사 4개가 건너뛰어지고 나머지는 통과해야 한다.

## 2. 시험용 서버 띄우기
```bash
ORCH_PORT=8799 ORCH_NO_BROWSER=1 ORCH_DATA="$T/data" ORCH_USER_AGENTS="$PWD/fixtures/user-agents" ORCH_CODEX_AGENTS="$T/codex-agents" python3 app.py
```
백그라운드로 띄운다. 기본 포트 8765는 사용자가 쓰고 있을 수 있으니 쓰지 않는다.

## 3. API로 확인
모든 요청에 `Origin: http://127.0.0.1:8799` 를 붙인다. 없거나 다르면 403이 정상이다.
- `GET /api/state` — 두 제품의 `available`, 모델 목록.
- `POST /api/folders` `{path}` → `GET /api/roles?project=` — 역할의 출처·경로·`hash`, `base`.
- `POST /api/preview` → `POST /api/apply` → 같은 내용으로 한 번 더 apply. 두 번째는 `written`이 비어야 한다.
- 폴더의 파일을 밖에서 고친 뒤 옛 `base`로 apply — `conflicts`에 그 파일이 나오고 아무것도 쓰이지 않아야 한다.
- `POST /api/restore` — 밖에서 고친 파일은 `skipped`로 남아야 한다.

## 4. 화면으로 확인
브라우저에서 `http://127.0.0.1:8799/` 의 `#roles`, `#sets`, `#folders`, `#records`, `#guide` 를 연다.
- `index.html`을 고친 뒤에는 반드시 새로 고친다. 주소의 `#` 뒤만 바꾸면 옛 코드가 그대로 돈다.
- 함수를 직접 부르지 말고 버튼을 실제로 누른다.
- 콘솔 오류가 없는지 본다.

## 5. 실제 제품으로 확인 (필요할 때만)
- Claude Code: `cd <폴더> && claude -p "<역할 이름>에게 … 맡겨 줘" --allowedTools "Read,Grep,Glob,Agent,Task" --output-format json` 뒤에 위임 기록 화면에서 "세션 원문과 대조".
- Codex: 실행에 비용이 든다. 사용자에게 먼저 묻고, 승인받은 횟수만 돌린다. `codex exec -m <모델> "<요청>" < /dev/null`.
  폴더 신뢰와 Hook 허용은 사용자가 Codex 안에서 직접 한다. 대신 해 주는 옵션이나 설정 파일 수정은 쓰지 않는다.

## 6. 끝내기
```bash
curl -s -X POST -H "Origin: http://127.0.0.1:8799" -d '{}' http://127.0.0.1:8799/api/quit
```
내가 띄운 서버만 끈다.

## 7. 증빙
- `evidence/NN-이름.txt` 에 실행한 명령과 출력을 그대로 남긴다. 홈 폴더 경로는 `~` 로 바꾼다.
- 화면 캡처는 경로에 사용자명이나 개인 식별어가 없는 복제본에서 찍는다.
- 확인하지 못한 것은 통과라고 쓰지 않고 "확인하지 못한 것"으로 적는다.
- 마지막에 `python3 .claude/hooks/check_public.py --changes` 를 돌린다.
