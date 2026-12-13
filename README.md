# 코딩 에이전트 오케스트레이션 설정 관리자

Claude Code와 Codex의 서브에이전트(역할) 설정을 GUI에서 만들고, 고른 폴더에 적용하고, 실제로 어떤 역할이 무슨 일을 맡았는지 기록해 보여 주는 로컬 도구입니다.

![폴더 화면](evidence/screen-folder.jpg)

## 왜 만들었나 (Why)

- 역할을 쓰려면 폴더마다 `.claude/agents/*.md`, `.codex/agents/*.toml` 파일을 손으로 만들고 고쳐야 합니다. 제품마다 파일 형식과 위치가 다릅니다.
- 같은 역할 묶음을 여러 폴더에서 쓰려면 파일을 복사해 다녀야 하고, 어느 폴더에 무엇이 들어가 있는지 한눈에 보이지 않습니다.
- 설정 파일을 잘못 고치면 기존 설정이 지워질 수 있고, 무엇이 바뀌는지 미리 보거나 되돌릴 방법이 없습니다.
- 역할이 실제로 불렸는지, 어떤 모델로 무엇을 했는지는 제품이 남긴 세션 원문을 뒤져야 알 수 있습니다.

## 무엇을 하나 (What)

| 화면 | 하는 일 |
|---|---|
| 역할 설정 | 제품(Claude Code · Codex)을 고르고 역할의 이름, 모델, 노력, 역할 설명, 지침을 만들고 고칩니다. 프로그램에 저장되며, 적용하기 전에는 어떤 폴더의 파일도 바꾸지 않습니다. |
| 구성 세트 | 저장한 역할 여러 개를 한 팀으로 묶어 이름을 붙여 저장합니다. 같은 이름으로 다시 저장하면 v1, v2처럼 버전이 쌓이고, 복제하거나 폴더로 불러올 수 있습니다. |
| 폴더 | 등록한 폴더에 지금 들어 있는 역할을 디스크에서 읽어 보여 줍니다(이 프로그램으로 만들지 않은 역할 포함). 프로젝트·개인 공통 출처, 이름 중복, 외부 수정, 실행 미확인 상태를 표시하고, 고친 내용을 검증한 뒤 바뀔 줄(diff)을 미리 보고 적용합니다. 가장 최근 적용은 되돌릴 수 있습니다. |
| 위임 기록 | 제품이 역할에 일을 맡길 때마다 맡은 역할, 실행 모델과 노력, 수행한 작업, 결과를 한 건으로 남깁니다. 폴더·세션별로 보고, 제품의 세션 원문과 대조할 수 있습니다. |
| 사용 가이드 | 화면 안에서 사용 순서, 제품별 사용법, 용어, 문제 해결을 안내합니다. |

이 도구는 두 제품의 **설정을 관리**할 뿐입니다. Claude Code가 Codex를 부르게 하는 식의 실행 오케스트레이션이나 자동 모델 선택은 하지 않습니다.

| 역할 설정 | 구성 세트 |
|---|---|
| ![역할 설정](evidence/screen-roles.jpg) | ![구성 세트](evidence/screen-sets.jpg) |

| 변경 내용 확인 | 적용 이력과 되돌리기 |
|---|---|
| ![변경 내용 확인](evidence/screen-diff.jpg) | ![적용 이력](evidence/screen-history.jpg) |

![위임 기록](evidence/screen-records.jpg)

## 어떻게 동작하나 (How)

```
브라우저 (index.html)
   │  HTTP, 127.0.0.1 에서만 받음
   ▼
app.py ── data/library.json        저장한 역할, 등록한 폴더
       ── data/sets.json           구성 세트와 버전
       ── data/history.json        적용 이력 (되돌리기의 근거)
       ── <폴더>/.claude/ · .codex/   적용 대상. 화면을 열 때마다 디스크에서 다시 읽음

Claude Code 세션 ── 역할에 위임 ── PostToolUse Hook ──┐
                                                    ├─ hook.py ── data/delegations.jsonl
Codex 세션 ─────── 역할에 위임 ── SubagentStart Hook ─┘
```

- 서버와 화면은 `app.py`와 `index.html` 두 파일입니다. Python 표준 라이브러리만 쓰고 설치할 패키지가 없습니다.
- 적용할 때는 프로그램이 관리하는 항목만 고치고 파일의 나머지(다른 머리말 항목, 주석, 다른 Hook)는 원문 그대로 둡니다. 같은 내용을 다시 적용하면 아무 파일도 쓰지 않습니다.
- 화면을 연 뒤 다른 프로그램이 파일을 고쳤으면 적용을 막고 알립니다(외부 수정 충돌).
- Hook 명령에는 이 프로그램이 놓인 폴더의 위치가 들어갑니다. 위치는 실행할 때 `app.py`가 자기 위치에서 계산하므로 어디에 받아도 동작합니다. 프로그램 폴더를 옮겼다면 각 폴더에서 한 번 다시 적용하면 새 위치로 바뀝니다.
- `data/`와 예제 폴더의 Hook 설정 파일은 기기마다 경로가 달라 Git에 올리지 않습니다. 처음 실행할 때 새로 만들어집니다.

## 필요한 것

| 항목 | 내용 |
|---|---|
| 운영체제 | macOS에서 확인했습니다. Linux는 자동 검사 대상에만 넣었고 화면까지 실행해 보지는 않았습니다. Windows는 지원하지 않습니다(Hook 명령이 셸 문법입니다). |
| Python | 3.9 이상. 추가로 설치할 패키지는 없습니다. **Codex 역할을 다루려면 3.11 이상**이 필요합니다(`tomllib` 사용). 3.9~3.10에서는 Codex 기능만 꺼지고 나머지는 동작합니다. |
| Claude Code | 역할을 실제로 부르고 위임 기록을 남기려면 필요합니다. 없어도 프로그램은 실행되고 역할 편집·적용까지 됩니다. 로그인한 적이 없으면 모델 목록에 최신 계열 이름(opus, sonnet 등)만 나옵니다. |
| Codex | 선택 사항입니다. `codex` 명령이 있으면 모델 목록을 읽어 오고, 없으면 모델 이름을 직접 적습니다. |

## 설치와 실행

```bash
git clone <이 Repo의 주소>
cd <받은 폴더>
python3 app.py
```

브라우저에 `http://127.0.0.1:8765`가 열립니다. macOS에서는 `실행.command`를 더블클릭해도 됩니다.
끌 때는 화면 왼쪽 아래의 **프로그램 종료**를 누르거나 터미널에서 `Ctrl+C`를 누릅니다.

| 환경 변수 | 뜻 | 기본값 |
|---|---|---|
| `ORCH_PORT` | 서버 포트 | `8765` |
| `ORCH_NO_BROWSER` | 값이 있으면 브라우저를 자동으로 열지 않음 | 없음 |
| `ORCH_DATA` | 프로그램 데이터를 둘 폴더 | `<프로그램 폴더>/data` |
| `ORCH_USER_AGENTS` | Claude Code 개인 공통 역할 폴더 | `~/.claude/agents` |
| `ORCH_CODEX_AGENTS` | Codex 개인 공통 역할 폴더 | `$CODEX_HOME/agents`, 없으면 `~/.codex/agents` |

## 바로 해 보기 (예제 폴더)

`example-project/`에는 `calc.py`와 역할 두 개(researcher, reviewer)가 들어 있고, 처음 실행하면 폴더 목록에 등록되어 있습니다.

1. 왼쪽 메뉴에서 **폴더**를 누르고 `example-project`를 엽니다. 역할 두 개와 노란 알림줄 "적용하지 않은 변경이 있습니다"가 보입니다. 아직 이 폴더에 위임 기록 수집 설정이 없기 때문입니다.
2. **변경 내용 확인**을 눌러 `.claude/settings.json`에 Hook 한 항목이 추가되는 것을 본 뒤 **폴더에 적용**을 누릅니다. **적용해야 위임 기록이 쌓입니다.**
3. 터미널을 새로 열어 그 폴더에서 Claude Code를 **새로 시작**합니다. 역할과 Hook은 세션을 시작할 때만 읽힙니다.

   ```bash
   cd example-project
   claude
   ```

   ```
   > researcher 역할에게 calc.py 구조를 조사시켜 줘
   ```

4. 프로그램의 **위임 기록**에서 **새로 고침**을 누르면 방금 맡긴 일이 한 건으로 보입니다. **세션 원문과 대조**를 누르면 기록이 제품의 세션 원문과 같은지 확인합니다.

## 내 폴더에 쓰는 순서

1. **역할 설정**에서 **+ 역할 추가**로 역할을 만듭니다. 역할 설명은 제품이 "언제 이 역할에 맡길지" 판단하는 기준이므로 구체적으로 적습니다.
2. 여러 역할을 함께 쓰려면 **구성 세트**에서 묶어 저장합니다.
3. **폴더**에 Claude Code나 Codex를 실행할 폴더의 경로를 추가하고 엽니다. 그 폴더에 이미 있던 역할 파일도 함께 보입니다.
4. **저장한 역할·세트 가져오기**로 역할을 넣고, **변경 내용 확인**에서 바뀔 파일을 본 뒤 **폴더에 적용**을 누릅니다.
5. 그 폴더에서 제품 세션을 새로 시작해 평소처럼 요청합니다. 확실하게 쓰려면 `reviewer 역할로 calc.py를 검토해 줘`처럼 역할 이름을 넣습니다.
6. **위임 기록**에서 어떤 역할이 무엇을 했는지 확인합니다. 잘못 적용했다면 폴더 화면의 **적용 이력**에서 가장 최근 적용을 되돌립니다.

### Codex에서 쓸 때 추가로 할 일

이 프로그램은 사용자의 Codex 설정(`~/.codex/`)을 고치지 않습니다. 아래 두 가지는 Codex 안에서 직접 해야 합니다.

1. **폴더 신뢰** — 적용한 폴더에서 Codex를 열고 폴더를 신뢰하겠다고 답합니다. 신뢰하지 않은 폴더의 역할 파일은 무시됩니다.
2. **Hook 허용** — Codex에서 `/hooks`를 열어 이 프로그램이 넣은 Hook을 검토하고 허용합니다. 허용해야 위임 기록이 남습니다.

Codex 위임 기록에는 역할에 넘긴 요청 원문이 없습니다. Codex가 요청을 암호화해 저장하기 때문입니다. 역할, 모델, 수행한 작업, 결과는 남습니다.

## 적용할 때 바뀌는 파일

| 파일 | 바뀌는 내용 |
|---|---|
| `<폴더>/.claude/agents/<역할>.md` | 역할 파일 생성·수정·삭제. 기존 파일은 모델, 노력, 역할 설명, 지침만 바꾸고 나머지 머리말(`tools` 등)은 그대로 둡니다. |
| `<폴더>/.claude/settings.json` | 위임 기록용 PostToolUse Hook 한 항목을 추가합니다. 다른 설정과 Hook은 유지하고, 이미 있으면 다시 넣지 않습니다. |
| `<폴더>/.codex/agents/<역할>.toml` | 역할 파일 생성·수정·삭제. `description`, `model`, `model_reasoning_effort`, `developer_instructions`만 바꾸고 다른 키, 표, 주석은 그대로 둡니다. |
| `<폴더>/.codex/hooks.json` | 그 폴더에 Codex 역할이 있을 때만 위임 기록용 SubagentStart Hook 한 항목을 추가합니다. |
| `~/.claude/agents/<역할>.md` | Claude Code 개인 공통 역할을 화면에서 고친 경우에만 바뀝니다. 모든 폴더에 반영되므로 화면에서 따로 안내합니다. |

`~/.codex/agents`의 개인 공통 역할은 보여 주기만 하고 고치지 않습니다.

## Agent / Harness 설정

이 Repo는 Claude Code로 개발했고, 아래 설정을 실제로 쓰면서 작업했습니다. Codex로 이어서 작업할 사람을 위해 같은 규칙을 `AGENTS.md`에 연결해 두었습니다.

| 파일 | 종류 | 내용 |
|---|---|---|
| [`CLAUDE.md`](CLAUDE.md) | 운영 지침 | 범위, 사람이 정하는 것과 에이전트에게 맡긴 것, 권한, 검증 방법, 커밋과 증빙 규칙, 구조, 요구사항 9개 |
| [`AGENTS.md`](AGENTS.md) | 운영 지침 (Codex) | `CLAUDE.md`를 읽게 하고, Hook이 없는 Codex가 직접 지켜야 할 검사 명령을 적었습니다. |
| [`.claude/settings.json`](.claude/settings.json) | 권한 · Hook 등록 | 아래 표 참고 |
| [`.claude/hooks/run_tests.py`](.claude/hooks/run_tests.py) | Hook (PostToolUse) | 에이전트가 `.py` 파일을 고치면 자동 검사를 돌리고, 실패하면 결과를 에이전트에게 돌려줍니다. |
| [`.claude/hooks/check_public.py`](.claude/hooks/check_public.py) | Hook (PreToolUse) | 에이전트가 `git commit`·`git push`를 하려 할 때 비밀값, 메일 주소, 홈 폴더 절대 경로, 개인 식별어를 검사해 걸리면 막습니다. |
| [`.claude/skills/verify/SKILL.md`](.claude/skills/verify/SKILL.md) | Skill | 동작 확인 절차: 자동 검사 → 시험용 서버 → API 확인 → 화면 확인 → 실제 제품 확인 → 끝내기 → 증빙 |
| [`.claude/agents/inspector.md`](.claude/agents/inspector.md) | 서브에이전트 | 읽기 전용(Read, Grep, Glob) 점검 역할. 구현을 요구사항과 대조해 보고하고 파일은 고치지 않습니다. |
| [`.github/workflows/test.yml`](.github/workflows/test.yml) | CI | push와 pull request마다 Ubuntu·macOS, Python 3.9·3.11·3.13에서 자동 검사를 돌리도록 설정했습니다. |

`.claude/settings.json`의 권한:

| 구분 | 대상 |
|---|---|
| 묻지 않고 허용 | 자동 검사(`python3 -m unittest discover -s tests`), 공개 전 검사(`check_public.py --changes`, `--all`) — 정해진 명령 그대로만 |
| 매번 사람에게 확인 | `git push`, `gh repo create`, `codex exec`(유료 실행), `.claude/settings.json`과 `.claude/hooks/` 수정 |
| 금지 | `.env` 읽기, `~/.codex/auth.json` 읽기, `~/.codex/`와 `~/.claude/agents/` 직접 수정 |

MCP는 쓰지 않습니다. 이 도구는 로컬 파일만 읽고 쓰며 외부 서비스나 데이터에 연결할 일이 없기 때문입니다.

공개 전 검사에 쓰는 개인 식별어 목록(`.claude/private-patterns.txt`)은 그 자체가 개인 정보라 올리지 않습니다. 파일이 없으면 그 항목만 건너뛰고 나머지 검사는 그대로 동작합니다.

## 자동 검사

```bash
python3 -m unittest discover -s tests
```

임시 폴더만 쓰고 실제 `~/.claude`, `~/.codex`, `data/`는 건드리지 않습니다. Claude Code와 Codex가 설치되어 있지 않아도 돕니다. Python 3.11 미만에서는 Codex 역할 파일 검사 4개를 건너뜁니다.

## 폴더 구성

| 경로 | 내용 |
|---|---|
| `app.py` | 로컬 서버와 API, 역할 파일·설정 파일 읽기와 쓰기, 검증, 적용 이력과 되돌리기 |
| `index.html` | GUI 전체 |
| `hook.py` | 두 제품의 위임 기록 수집 Hook |
| `tests/` | 자동 검사 |
| `example-project/` | 시험용 예제 폴더 (역할 2개 포함) |
| `fixtures/user-agents/` | 개인 공통 역할 표시를 시험하는 예시 폴더 |
| `evaluation/` | 비교 평가에 쓴 시험 폴더 생성, 조건 C 실행, 판정 스크립트 |
| `CLAUDE.md`, `AGENTS.md`, `.claude/`, `.github/` | Agent / Harness 설정 (위 절) |
| `evidence/` | 기준을 확인한 명령 출력(`*.txt`)과 화면 캡처(`screen-*.jpg`) |
| `inspection/` | Agent Inspection 결과 원문. 받은 그대로 두었기 때문에 그 뒤에 지운 예전 캡처 파일 이름이 남아 있습니다. |
| `실행.command` | macOS에서 더블클릭으로 실행 |

## 확인한 것과 확인하지 못한 것

확인한 것 (근거는 `evidence/`):

- 실제 Claude Code(2.1.329)에서 역할 호출과 위임 기록, 세션 원문 대조: `evidence/28-…txt`
- 다른 위치에 받은 복제본에서 실행, 프로그램 폴더를 옮긴 뒤 다시 적용: `evidence/23-…txt`, `evidence/26-…txt`
- 실제 Codex(0.172.0)에서 역할 파일 인식 조건과 Hook에 들어오는 입력: `evidence/29-…txt`
- README의 "바로 해 보기"를 새 복제본에서 그대로 따라 하기 (프로그램은 Python 3.9로 실행): `evidence/30-…txt`
- 자동 검사: Python 3.13과 3.9에서 통과 (`evidence/24-unittest.txt`)
- 비교 평가(조건마다 1회): 이미 쓰던 설정이 있는 폴더에서 역할 만들기, 모델만 바꾸기, 구성 전환, 복원을 이 프로그램으로 수행하고 스크립트로 판정했습니다. 판정 항목을 모두 통과했고 기존 설정이 보존됐습니다. 같은 과제를 Claude Code에 자연어로 요청한 쪽은 첫 과제만 수행됐습니다: `evidence/31-…txt`

확인하지 못한 것:

- **이 Repo의 `hook.py`를 실제 Codex가 부르는 실행은 해 보지 않았습니다.** Codex 위임 기록 수집은 실제 Codex에서 받은 Hook 입력 형태를 넣는 자동 검사로만 확인했습니다.
- Codex의 SubagentStop Hook은 시험 실행에서 불리지 않아 쓰지 않았습니다. 그래서 Codex 기록의 작업과 결과는 Hook이 아니라 화면에서 조회할 때 자식 세션 기록에서 읽습니다.
- 대화형 Codex에서 폴더 신뢰와 `/hooks` 허용을 누르는 과정은 직접 해 보지 않았습니다.
- Linux에서 화면까지 실행해 보지 않았습니다.
- 사람을 대상으로 한 사용성 평가는 하지 않았습니다. 설계 때 계획한 비교 가운데 사람이 직접 편집하는 조건, 작업 시간, 이해도, 사용자 부담은 재지 않았습니다. 그래서 다른 방법보다 빠르다거나 편하다는 주장은 하지 않습니다.

알려 둘 점:

- 되돌리기는 가장 최근 적용 한 번만 지원합니다. 그 뒤에 밖에서 고친 파일과 위임 기록 수집 설정은 되돌리지 않습니다.
- Claude Code 모델 목록은 Claude Code가 남기는 캐시(`~/.claude/cache/model-catalog/`)에서 읽습니다. 공식 문서화된 형식이 아니어서 버전에 따라 목록이 비어 보일 수 있고, 그때는 최신 계열 이름만 나옵니다.
- 두 제품 모두 한 버전에서만 확인했습니다. 제품이 역할 파일 형식이나 Hook 입력을 바꾸면 맞춰 고쳐야 합니다.
