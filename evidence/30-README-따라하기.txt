# README만 보고 따라 하기 (새 복제본)

README의 "설치와 실행", "바로 해 보기"를 적힌 순서 그대로 했다. <복제본>은 커밋 259b24a를 새로 받은 폴더다.

[조건]
- 프로그램: macOS 기본 Python 3.9.6(/usr/bin/python3), 홈 폴더를 빈 폴더로 바꿔 실행
  (Claude Code를 써 본 적 없고 개인 공통 역할도 없는 사람의 상태)
- 받은 직후 <복제본>에는 data/ 와 example-project/.claude/settings.json 이 없다
- Claude Code(2.1.329)와 그것이 부르는 Hook은 평소 홈 폴더와 PATH의 python3(3.13.9)로 실행했다

[1] 실행
$ cd <복제본> && python3 app.py
→ http://127.0.0.1:8765 에서 화면이 열림. 왼쪽 아래 안내:
  "Claude Code 모델 목록 없음 — Claude Code를 한 번 실행하면 계정의 모델 목록을 가져옵니다."
  "Codex 기능 꺼짐 — Python 3.11 이상으로 실행하면 켜집니다."
  (README "필요한 것"에 적은 그대로)

[2] 폴더 → example-project 열기
→ 폴더 목록에 example-project가 이미 있음. "적용된 프로젝트 역할 2개", "Claude 기록 수집 꺼짐", "위임 기록 0건"
→ 열면 researcher(Haiku · 노력 낮음), reviewer(Sonnet)와 알림줄
  "적용하지 않은 변경이 있습니다 — 파일 1개가 바뀝니다."

[3] 변경 내용 확인 → 폴더에 적용
→ 변경 내용 확인 창: "Claude Code 위임 기록 수집 설정", <복제본>/example-project/.claude/settings.json
  @@ -0,0 +1,15 @@  PostToolUse, matcher "Agent|Task",
  command: python3 "<복제본>/hook.py" || true
  (Hook 명령의 경로가 받은 위치로 계산됨)
→ 폴더에 적용을 누른 뒤 알림줄: "폴더의 파일과 같습니다"
→ 브라우저 콘솔 오류 없음

[4] 그 폴더에서 Claude Code를 새로 시작해 요청
$ cd <복제본>/example-project
$ claude -p "researcher 역할에게 calc.py 구조를 조사시켜 줘" --allowedTools "Read,Grep,Glob,Agent,Task" --output-format json
→ is_error: false, 비용 $0.22
→ <복제본>/data/delegations.jsonl 에 1줄 생김
  (README는 대화형 claude 로 안내한다. 여기서는 같은 요청 문장을 한 번 실행하는 -p 로 했다.)

[5] 위임 기록 → 새로 고침
→ 1건: researcher · Claude Code · claude-haiku-5-5 · 노력 낮음 · example-project
  ① 요청: 부모가 역할에 넘긴 요청 원문
  ② 수행한 작업 (4건): Glob, Grep, Read, Grep
  ③ 결과: 역할이 돌려준 보고
→ 세션 원문과 대조: "요청 일치 · 역할 일치 · 결과 일치"

[6] 수집 Hook을 Python 3.9로 실행
[4]에서는 Hook이 Python 3.13으로 돌았으므로, [4]의 기록에서 Hook 입력을 되살려 3.9로 따로 돌렸다.
$ ORCH_DATA=<임시 폴더> /usr/bin/python3 hook.py < <되살린 입력>
→ exit 0. 저장된 기록이 [4]의 기록과 time 을 뺀 모든 항목에서 같음
$ echo '<SubagentStart 입력>' | ORCH_DATA=<임시 폴더> /usr/bin/python3 hook.py codex
→ exit 0, 출력 {}

[확인하지 못한 것]
- 대화형 claude 화면에서 같은 요청을 직접 치는 것 (-p 로 대신함)
- Claude Code가 Python 3.9만 있는 기기에서 Hook을 부르는 실제 실행 ([6]은 입력을 되살려 넣은 것)
- 실행.command 더블클릭 (파일에 실행 권한 100755 이 있는 것만 확인)
