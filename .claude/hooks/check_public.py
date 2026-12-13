#!/usr/bin/env python3
"""공개 Repo에 올라가면 안 되는 내용을 찾는다: API Key 모양, 홈 폴더 절대 경로, 메일 주소, 따로 적어 둔 개인 식별어.

- Claude Code PreToolUse Hook(인자 없이 실행): 에이전트가 git commit 이나 git push 를 하려 할 때 불린다.
  걸리는 내용이 있으면 종료 코드 2로 그 명령을 막고 어디가 걸렸는지 돌려준다.
- 직접 실행: --changes 는 아직 커밋하지 않은 변경만, --all 은 추적 중인 파일 전체와 지난 커밋 전체를 본다.

개인 식별어(이름, 소속 등)를 이 파일에 적으면 그것부터 공개되므로 .claude/private-patterns.txt 에
한 줄에 하나씩 정규식으로 적는다. 그 파일은 .gitignore 에 있어 올라가지 않는다. 없으면 공통 규칙만 검사한다.
"""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RULES = [
    ("API Key 모양", r"\b(sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|xox[abprs]-[A-Za-z0-9-]{10,})"),
    ("비밀 키 파일 내용", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ("홈 폴더 절대 경로", r"/(Users|home)/[A-Za-z0-9._-]+/"),
    ("메일 주소", r"[A-Za-z0-9._%+-]+@(?!anthropic\.com|users\.noreply\.github\.com|example\.)[A-Za-z0-9-]+\.[A-Za-z]{2,}"),
]
PRIVATE = os.path.join(ROOT, ".claude", "private-patterns.txt")
if os.path.exists(PRIVATE):
    with open(PRIVATE, encoding="utf-8") as f:
        RULES += [(f"개인 식별어 {n}번", line.strip()) for n, line in enumerate(f, 1) if line.strip() and not line.startswith("#")]
RULES = [(name, re.compile(rx)) for name, rx in RULES]


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, errors="replace").stdout


def scan(where, text):
    return [f"  [{name}] {where}: {line.strip()[:120]}" for line in text.split("\n") for name, rx in RULES if rx.search(line)]


def scan_diff(diff, prefix=""):
    """diff에서 새로 들어가는 줄만 본다."""
    hits, where = [], prefix
    for line in diff.split("\n"):
        if line.startswith("commit "):
            prefix = where = line.split()[1][:7] + " "
        elif line.startswith("+++ "):
            where = prefix + line[6:]
        elif line.startswith("+") or not line.startswith(("-", "@@", "diff ", "index ", "--- ")):
            hits += scan(where, line[1:] if line.startswith("+") else line)  # +가 없는 줄은 커밋 메시지다
    return hits


def scan_files(paths):
    hits = []
    for p in paths:
        try:
            with open(os.path.join(ROOT, p), encoding="utf-8") as f:
                hits += scan(p, f.read())
        except (OSError, UnicodeDecodeError):  # 그림 같은 파일은 글자를 검사할 수 없다
            pass
    return hits


def check(mode, message=""):
    untracked = [p for p in git("ls-files", "-o", "--exclude-standard", "-z").split("\0") if p]
    hits = scan("커밋 메시지", message) + scan_diff(git("diff", "HEAD", "-U0", "--no-color")) + scan_files(untracked)
    if mode == "all":
        hits += scan_files(p for p in git("ls-files", "-z").split("\0") if p)
        hits += scan_diff(git("log", "--all", "-p", "-U0", "--no-color", "--format=commit %H%n%B"))
        mails = set(git("log", "--all", "--format=%ae%n%ce").split())
        own = [m for m in mails if not m.endswith(("@users.noreply.github.com", "@anthropic.com", "@github.com"))]
        if own:  # 주소 자체는 출력하지 않는다
            hits.append(f"  [커밋 작성자 주소] noreply 주소가 아닌 작성자 주소가 {len(own)}개 있습니다. 공개하면 그대로 보입니다.")
    return list(dict.fromkeys(hits))


if __name__ == "__main__":
    if sys.argv[1:] in (["--changes"], ["--all"]):
        mode, message = sys.argv[1][2:], ""
    else:
        try:
            message = (json.load(sys.stdin).get("tool_input") or {}).get("command") or ""
        except ValueError:
            message = ""
        found = re.search(r"\bgit\b[^|;&]*\b(commit|push)\b", message)
        if not found:
            sys.exit(0)
        mode = "all" if found.group(1) == "push" else "changes"
    hits = check(mode, message)
    if hits:
        sys.stderr.write(f"공개 Repo에 올라가면 안 되는 내용이 {len(hits)}곳 있습니다. 지우거나 ~ 로 바꾼 뒤 다시 하세요.\n" + "\n".join(hits[:40]) + "\n")
        sys.exit(2)
    if sys.argv[1:]:
        print("공개 전 검사: 걸린 내용이 없습니다.")
