#!/usr/bin/env python3
"""코딩 에이전트 오케스트레이션 설정 관리자. 실행: python3 app.py"""
import difflib
import functools
import glob
import hashlib
import json
import os
import re
import subprocess
import threading
import time
import unicodedata
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

try:
    import tomllib  # Python 3.11부터 들어 있다
except ImportError:  # 그보다 낮은 Python에서는 Codex 역할 파일(TOML)을 읽지 못하므로 Codex 기능만 끈다
    tomllib = None

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("ORCH_DATA") or os.path.join(HERE, "data")
SETS = os.path.join(DATA, "sets.json")
LIBRARY = os.path.join(DATA, "library.json")  # 프로그램에 저장해 둔 역할과 등록한 폴더 목록
EXAMPLE = os.path.join(HERE, "example-project")
DELEGATIONS = os.path.join(DATA, "delegations.jsonl")
HISTORY = os.path.join(DATA, "history.json")  # 적용할 때마다 바꾼 파일의 이전·이후 내용. 복원과 외부 수정 확인에 쓴다
CODEX_CHILDREN = os.path.join(DATA, "codex-children.json")  # 끝난 Codex 자식 세션에서 읽어 둔 수행·결과
USER_AGENTS = os.environ.get("ORCH_USER_AGENTS") or os.path.expanduser("~/.claude/agents")
CODEX_AGENTS = os.environ.get("ORCH_CODEX_AGENTS") or os.path.join(
    os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex"), "agents")
HOOK_RUN = f'python3 "{os.path.join(HERE, "hook.py")}"'
# 이 프로그램 폴더를 옮기거나 지우면 python3가 종료 코드 2로 끝나 Claude Code가 오류를 대화에 싣는다. 그래서 항상 0으로 끝낸다.
HOOK_CMD = HOOK_RUN + " || true"
CODEX_HOOK_CMD = HOOK_RUN + " codex || true"
# 이 프로그램이 넣은 Hook 명령의 모양. 프로그램 폴더를 옮긴 뒤에도 예전 경로의 줄을 알아보고 그 자리에서 바꾼다.
OUR_HOOK = re.compile(r'python3 "[^"]*[/\\]hook\.py"( \|\| true)?')
OUR_CODEX_HOOK = re.compile(r'python3 "[^"]*[/\\]hook\.py" codex( \|\| true)?')
PORT = int(os.environ.get("ORCH_PORT", "8765"))

# 제품별로 역할 파일이 놓이는 곳과 이름 규칙. Codex 개인 공통 역할은 읽기만 한다.
PRODUCTS = {
    "claude": {"label": "Claude Code", "dir": os.path.join(".claude", "agents"), "ext": ".md",
               "user_dir": USER_AGENTS, "name": r"[a-z0-9][a-z0-9-]*"},
    "codex": {"label": "Codex", "dir": os.path.join(".codex", "agents"), "ext": ".toml",
              "user_dir": CODEX_AGENTS, "name": r"[a-z0-9][a-z0-9_-]*"},
}
FIELDS = ("model", "effort", "description", "body")
# 제품이 폴더에서 읽는 지침 파일. 원문을 보여 주기만 하고 고치지 않는다.
DOCS = ("CLAUDE.md", os.path.join(".claude", "CLAUDE.md"), "AGENTS.md")


def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def write_text(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    crlf = False
    if os.path.isfile(path):  # 원래 줄바꿈 방식을 따른다
        with open(path, "rb") as f:
            crlf = b"\r\n" in f.read()
    with open(path, "w", encoding="utf-8", newline="\r\n" if crlf else "\n") as f:
        f.write(text)


def digest(text):
    """파일 내용의 지문. 없는 파일은 빈 문자열로 둔다."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest() if text else ""


def product_of(role):
    return role.get("product") if role.get("product") in PRODUCTS else "claude"


# ---------- 역할 파일 (YAML 머리말 + Markdown) ----------
def parse_role(text):
    fm, body = "", text
    if text.startswith("---\n") and "\n---" in text[4:]:
        end = text.index("\n---", 4)
        fm, body = text[4:end], text[end + 4:]
    fields, key = {}, None
    for line in fm.splitlines():
        if key and (not line.strip() or line.startswith((" ", "\t"))):  # 앞 키의 값이 여러 줄에 걸쳐 이어진다
            fields[key] = (fields[key] + " " + line.strip()).strip()
            continue
        key = None
        if ":" in line and not line.startswith((" ", "\t", "#")):
            k, v = line.split(":", 1)
            key, v = k.strip(), v.strip()
            try:
                fields[key] = json.loads(v) if v.startswith('"') else v.strip("'")
            except ValueError:
                fields[key] = v.strip("\"'")
            if re.fullmatch(r"[>|][+-]?", v):  # 블록 표기(> 또는 |)는 다음 줄부터가 값이다
                fields[key] = ""
    return fm, fields, body.strip("\n")


def yaml_value(v):
    """콜론·샵 등이 들어가 YAML이 깨질 수 있는 값은 따옴표로 감싼다."""
    if ": " in v or " #" in v or v.endswith(":") or v[:1] in "[{\"'-&*!|>%@`#?,":
        return json.dumps(v, ensure_ascii=False)
    return v


def read_roles(directory, source, product="claude"):
    if product == "codex":
        return read_codex_roles(directory, source)
    roles = []
    for path in sorted(glob.glob(os.path.join(directory, "*.md"))):
        text = read_text(path)
        _, f, body = parse_role(text)
        roles.append({"product": "claude", "source": source, "path": path, "hash": digest(text),
                      "name": f.get("name", os.path.basename(path)[:-3]),
                      "model": f.get("model", ""), "effort": f.get("effort", ""), "description": f.get("description", ""), "body": body})
    return roles


def render_role(path, role):
    """현재 파일에서 model·effort·description·지침만 바꾼 새 내용을 만든다. 바뀐 게 없으면 원문 그대로.
    파일이 없으면 새 역할 파일 전체를 만든다."""
    if not os.path.exists(path):
        vals = {k: " ".join(role.get(k, "").split()) for k in ("description", "model", "effort")}
        lines = [f"name: {role['name']}"] + [f"{k}: {yaml_value(v)}" for k, v in vals.items() if v]
        return "", "---\n" + "\n".join(lines) + "\n---\n\n" + role["body"].strip("\n") + "\n"
    old = read_text(path)
    fm, f, body = parse_role(old)
    keys = ("model", "effort", "description")
    want = {k: " ".join(role.get(k, f.get(k, "")).split()) for k in keys}  # 예전 구성 세트에는 effort가 없다
    if all(want[k] == f.get(k, "") for k in keys) and body == role["body"].strip("\n"):
        return old, old
    lines = fm.splitlines()
    if not fm and not old.startswith("---"):  # 머리말이 없던 파일에는 이름부터 적는다
        lines = [f"name: {role['name']}"]
    for key in keys:
        if want[key] == f.get(key, ""):
            continue
        idx = []  # 이 키의 줄과, 그 값이 이어지는 들여쓴 줄
        for i, l in enumerate(lines):
            if l.startswith(key + ":") or (idx and idx[-1] == i - 1 and l.startswith((" ", "\t"))):
                idx.append(i)
        if idx and want[key]:
            lines[idx[0]] = f"{key}: {yaml_value(want[key])}"
            idx = idx[1:]
        elif want[key]:
            lines.append(f"{key}: {yaml_value(want[key])}")
        lines = [l for i, l in enumerate(lines) if i not in idx]  # 비우면 줄을 지워 Claude Code 기본값을 따르게 한다
    return old, "---\n" + "\n".join(lines) + "\n---\n\n" + role["body"].strip("\n") + "\n"


# ---------- Codex 역할 파일 (TOML) ----------
# 화면의 항목 이름 → Codex 역할 파일의 키
CODEX_KEYS = {"model": "model", "effort": "model_reasoning_effort", "description": "description", "body": "developer_instructions"}


def read_codex_roles(directory, source):
    roles = []
    for path in sorted(glob.glob(os.path.join(directory, "*.toml"))) if tomllib else []:
        text = read_text(path)
        role = {"product": "codex", "source": source, "path": path, "hash": digest(text),
                "name": os.path.basename(path)[:-len(".toml")], "model": "", "effort": "", "description": "", "body": ""}
        try:
            d = tomllib.loads(text)
            role["name"] = str(d.get("name") or role["name"])
            role.update({k: codex_value(d, tk) for k, tk in CODEX_KEYS.items()})
        except tomllib.TOMLDecodeError as e:
            role["error"] = str(e)  # 문법이 깨진 파일은 목록에 보여 주되 고치지 않는다
        roles.append(role)
    return roles


def codex_value(d, key):
    v = d.get(key)
    return v.strip("\n") if isinstance(v, str) else ""


def toml_str(s, block=False):
    """TOML 문자열 표기. 여러 줄이면 큰따옴표 세 개로 감싼다."""
    if not block and "\n" not in s:
        return json.dumps(s, ensure_ascii=False)  # JSON 문자열 표기는 TOML 기본 문자열로도 읽힌다
    s = s.replace("\\", "\\\\").replace('"""', '""\\"')
    s = "".join(c if c in "\n\t" or (ord(c) >= 32 and ord(c) != 127) else "\\u%04x" % ord(c) for c in s)
    return '"""\n' + s + '\n"""'


def toml_statements(lines):
    """맨 위 수준의 `키 = 값` 문장을 [(키, 시작 줄, 끝 줄)]로 찾는다. 첫 [표]에서 멈춘다.
    여러 줄 값은 그 조각이 TOML로 읽힐 때까지 한 줄씩 늘려 끝을 찾는다."""
    out, i = [], 0
    while i < len(lines):
        s = lines[i].strip()
        if s.startswith("["):
            break
        if not s or s.startswith("#"):
            i += 1
            continue
        j = i + 1
        while True:
            try:
                tomllib.loads("\n".join(lines[i:j]))
                break
            except tomllib.TOMLDecodeError:
                j += 1
                if j > len(lines):
                    raise
        m = re.match(r"\s*([A-Za-z0-9_-]+)\s*=", lines[i])
        out.append((m.group(1) if m else None, i, j))
        i = j
    return out


def render_codex(path, role):
    """현재 파일에서 model·model_reasoning_effort·description·developer_instructions만 바꾼 새 내용을 만든다.
    다른 키, [표], 주석은 원문 줄 그대로 둔다. 파일이 없으면 새 역할 파일 전체를 만든다."""
    want = {tk: (role.get(k) or "").strip("\n") if k in ("description", "body") else (role.get(k) or "").strip()
            for k, tk in CODEX_KEYS.items()}

    def line(tk):
        return f"{tk} = {toml_str(want[tk], tk == 'developer_instructions')}"

    if not os.path.exists(path):
        keys = ("description", "model", "model_reasoning_effort", "developer_instructions")
        return "", "\n".join([f"name = {toml_str(role['name'])}"] + [line(k) for k in keys if want[k]]) + "\n"
    old = read_text(path)
    d = tomllib.loads(old)
    cur = {tk: codex_value(d, tk) for tk in want}
    if cur == want:
        return old, old
    lines = old.split("\n")
    stmts = toml_statements(lines)
    found = {k for k, _, _ in stmts}
    end = stmts[-1][2] if stmts else 0  # 새 키는 첫 [표] 앞에 넣어야 그 표 안으로 들어가지 않는다
    lines[end:end] = [l for tk in want if want[tk] and tk not in found for l in line(tk).split("\n")]
    for key, i, j in reversed(stmts):
        if key in want and want[key] != cur[key]:
            lines[i:j] = line(key).split("\n") if want[key] else []  # 비우면 줄을 지워 Codex 기본값을 따르게 한다
    new = "\n".join(lines)
    check = tomllib.loads(new)
    others_kept = {k: v for k, v in check.items() if k not in want} == {k: v for k, v in d.items() if k not in want}
    if not others_kept or any(codex_value(check, tk) != want[tk] for tk in want):
        raise ValueError("이 파일은 형식이 특이해 자동으로 고칠 수 없습니다. 파일을 직접 고친 뒤 새로 고치세요.")
    return old, new


# ---------- 위임 기록 수집 Hook ----------
def nfc(c):
    return unicodedata.normalize("NFC", c or "")


def ours(entry, pattern, matcher):
    """이 프로그램이 넣은 Hook 항목인지. 경로는 달라도(프로그램 폴더를 옮긴 경우) 모양이 같으면 우리 것이다."""
    hooks = entry.get("hooks") or []
    return entry.get("matcher") == matcher and len(hooks) == 1 and bool(pattern.fullmatch(nfc(hooks[0].get("command"))))


def render_hook(path, event, pattern, matcher, command):
    """Hook 설정 파일의 event 목록에 위임 수집 Hook이 정확히 하나 있게 한다.
    다른 Hook과 다른 설정은 보존한다. 예전 경로를 가리키는 우리 항목은 새로 추가하지 않고 그 자리에서 바꾼다."""
    old = read_text(path) if os.path.exists(path) else ""
    cfg = json.loads(old) if old.strip() else {}
    entries = cfg.setdefault("hooks", {}).setdefault(event, [])
    mine = [e for e in entries if ours(e, pattern, matcher)]
    if len(mine) == 1 and nfc(mine[0]["hooks"][0]["command"]) == nfc(command):
        return path, old, old
    if mine:
        mine[0]["hooks"][0]["command"] = command
        cfg["hooks"][event] = [e for e in entries if e is mine[0] or not ours(e, pattern, matcher)]
    else:  # 맨 뒤에 추가해 기존 Hook의 순서를 바꾸지 않는다
        entry = {"hooks": [{"type": "command", "command": command}]}
        entries.append({"matcher": matcher, **entry} if matcher else entry)
    indent = re.search(r'\n([ \t]+)"', old)  # 원래 파일의 들여쓰기 폭을 따른다
    return path, old, json.dumps(cfg, indent=indent.group(1) if indent else 2, ensure_ascii=False) + "\n"


def hook_file(project, product):
    return os.path.join(project, ".claude", "settings.json") if product == "claude" else os.path.join(project, ".codex", "hooks.json")


def render_product_hook(project, product):
    if product == "claude":
        return render_hook(hook_file(project, product), "PostToolUse", OUR_HOOK, "Agent|Task", HOOK_CMD)
    # Codex는 자식 세션이 시작될 때 역할·자식 ID·자식 원문 경로를 알려 준다
    return render_hook(hook_file(project, product), "SubagentStart", OUR_CODEX_HOOK, None, CODEX_HOOK_CMD)


def hook_installed(project, product="claude"):
    try:
        _, old, new = render_product_hook(project, product)
        return bool(old) and old == new
    except Exception:
        return False


# ---------- 적용 계획 / 검증 ----------
def role_dir(project, product):
    return os.path.join(project, PRODUCTS[product]["dir"])


def plan(project, roles):
    """→ (바뀔 파일 [(path, old, new)], 알림 [{level, name, product, message}]). new가 빈 문자열이면 파일을 지운다.
    이 폴더의 역할 파일, Claude Code 개인 공통 역할 파일, 이 폴더의 Hook 설정 파일만 대상이다."""
    changes, problems, kept = [], [], set()

    def note(level, role, message):
        problems.append({"level": level, "name": role.get("name", ""), "product": product_of(role), "message": message})

    for r in roles:
        product, path, name = product_of(r), r.get("path") or "", r.get("name", "")
        spec = PRODUCTS[product]
        project_dir = os.path.realpath(role_dir(project, product))
        allowed = {project_dir} | ({os.path.realpath(USER_AGENTS)} if product == "claude" else set())
        in_project = os.path.dirname(os.path.realpath(path)) == project_dir
        if os.path.dirname(os.path.realpath(path)) not in allowed or not path.endswith(spec["ext"]):
            continue  # 그 밖의 파일은 건드리지 않는다
        if product == "codex" and not tomllib:
            continue
        if r.get("deleted"):
            if os.path.exists(path):
                changes.append((path, read_text(path), ""))
            continue
        if not os.path.exists(path) and not (re.fullmatch(spec["name"], name) and os.path.basename(path) == name + spec["ext"]):
            note("error", r, "역할 이름은 영어 소문자·숫자·하이픈으로 적습니다." + (" Codex는 밑줄(_)도 됩니다." if product == "codex" else ""))
            continue  # 새 역할은 이름과 파일 이름이 맞을 때만 만든다
        try:
            old, new = render_codex(path, r) if product == "codex" else render_role(path, r)
        except ValueError as e:  # TOML 문법 오류도 ValueError다. 문법 오류는 validate가 알린다
            if not r.get("error"):
                note("warn", r, str(e))
            continue
        changes.append((path, old, new))
        if in_project:
            kept.add(product)
    changed = {same_path(p) for p, old, new in changes if old != new}
    problems += validate(project, roles, changed)
    if "codex" not in kept:
        kept.add("claude")  # Codex 역할만 있는 폴더가 아니면 Claude Code 기록 수집 설정을 넣는다
    for product in sorted(kept):  # Codex 기록 수집 설정은 이 폴더에 Codex 역할이 있을 때만 넣는다
        try:
            changes.append(render_product_hook(project, product))
        except (ValueError, AttributeError, TypeError):
            problems.append({"level": "error", "name": "", "product": product,
                             "message": f"{hook_file(project, product)} 파일이 올바른 JSON이 아니어서 위임 기록 수집 설정을 넣을 수 없습니다. 파일을 고친 뒤 새로 고치세요."})
    return changes, problems


def validate(project, roles, changed):
    """적용 전에 걸러 낼 문제. 바뀌는 파일의 문제는 적용을 막고(error), 그대로 두는 파일의 문제는 알리기만 한다(warn)."""
    out = []
    for product, spec in PRODUCTS.items():
        label = spec["label"]
        mine = [r for r in roles if product_of(r) == product and not r.get("deleted") and not r.get("error")]
        project_dir = os.path.realpath(role_dir(project, product))
        proj = [r for r in mine if os.path.dirname(os.path.realpath(r.get("path") or "")) == project_dir]
        personal = {r.get("name") for r in mine if r not in proj}
        names = [r.get("name") for r in proj]
        catalog = product_models(product)
        known = {m["id"]: m for m in catalog["models"]}
        targets = {a["id"]: a["target"] for a in catalog.get("aliases", [])}
        for r in proj:
            def note(level, message):
                out.append({"level": level, "name": r.get("name", ""), "product": product, "message": message})
            level = "error" if same_path(r["path"]) in changed else "warn"
            if not (r.get("description") or "").strip():
                note(level, f"설명이 비어 있습니다. {label}가 이 역할에 일을 맡길지 판단하는 근거라서 꼭 필요합니다.")
            if not (r.get("body") or "").strip():
                note(level if product == "codex" else "warn", "지침이 비어 있습니다." + (" Codex는 지침이 없는 역할 파일을 읽지 않습니다." if product == "codex" else ""))
            if names.count(r.get("name")) > 1:
                note(level, "이 폴더에 같은 이름의 역할 파일이 둘 이상 있습니다. 어느 쪽이 쓰일지 알 수 없습니다.")
            if r.get("name") in personal:
                note("warn", "개인 공통 역할과 이름이 같습니다." + (" Claude Code는 이 폴더의 역할을 우선합니다." if product == "claude" else ""))
            model, effort = (r.get("model") or "").strip(), (r.get("effort") or "").strip()
            if model and catalog["synced"] and model != "inherit" and model not in known and model not in targets:
                note("warn", f"모델 '{model}'은(는) 이 기기의 {label} 모델 목록에 없습니다. 이름을 확인하세요.")
            efforts = (known.get(targets.get(model, model)) or {}).get("efforts") or []
            if effort and catalog["synced"] and effort not in (efforts if model and efforts else catalog["all_efforts"]):
                note("warn", f"추론 단계 '{effort}'은(는) " + (f"모델 '{model}'이(가)" if model and efforts else f"{label}가") + " 지원하는 단계가 아닙니다.")
    for r in roles:
        if r.get("error") and not r.get("deleted"):
            out.append({"level": "warn", "name": r.get("name", ""), "product": product_of(r),
                        "message": f"문법 오류가 있어 Codex가 읽지 못하는 파일입니다. 이 프로그램도 고치지 않습니다: {r['error']}"})
    return out


def conflicts_of(changes, base):
    """화면이 읽은 뒤 프로그램 밖에서 바뀐 파일. 이런 파일이 하나라도 있으면 아무것도 쓰지 않는다."""
    known = {same_path(p): h for p, h in base.items()}
    return [p for p, old, new in changes if old != new and digest(old) != known.get(same_path(p), "")]


def write_all(todo):
    """[(path, 지금, 새 내용)]을 쓴다. → (오류 또는 None, 되돌린 파일).
    하나라도 실패하면 쓰던 파일까지 모두 되돌려 일부만 바뀐 상태로 두지 않는다."""
    done = []
    try:
        for path, old, new in todo:
            done.append((path, old))
            write_text(path, new) if new else os.remove(path)
    except (OSError, ValueError) as e:
        for path, old in reversed(done):
            try:
                write_text(path, old) if old else os.remove(path)
            except OSError:
                pass
        return str(e), [p for p, _ in done[:-1]]
    return None, []


def apply_changes(project, changes, label=""):
    todo = [(p, old, new) for p, old, new in changes if old != new]
    error, rolled_back = write_all(todo)
    if error:
        return {"written": [], "error": error, "rolled_back": rolled_back}
    if todo:
        add_history(project, todo, label or ", ".join(os.path.basename(p) for p, _, _ in todo))
    return {"written": [p for p, _, _ in todo]}


# ---------- 적용 이력 / 복원 ----------
def load_history():
    return json.loads(read_text(HISTORY)) if os.path.exists(HISTORY) else []


def add_history(project, files, label, restores=None):
    hist = load_history()
    new_id = max([int(time.time() * 1000)] + [int(h["id"]) + 1 for h in hist])  # 같은 순간에 두 번 적용해도 겹치지 않게
    hist.append({"id": str(new_id), "time": time.strftime("%Y-%m-%d %H:%M:%S"), "project": project,
                 "label": label, "restores": restores, "undone": False,
                 "files": [{"path": p, "before": old, "after": new} for p, old, new in files]})
    mine = [h for h in hist if same_path(h["project"]) == same_path(project)]
    drop = {h["id"] for h in mine[:-30]}  # 폴더마다 최근 30번만 남긴다
    save_json(HISTORY, [h for h in hist if h["id"] not in drop])


def is_role_file(project, path):
    """복원 대상은 역할 파일뿐이다. 기록 수집 Hook 설정은 되돌리지 않는다."""
    d = os.path.dirname(os.path.realpath(path))
    return d in {os.path.realpath(role_dir(project, p)) for p in PRODUCTS} | {os.path.realpath(USER_AGENTS)}


def current(path):
    return read_text(path) if os.path.exists(path) else ""


def last_written(project):
    """이 폴더에서 프로그램이 마지막으로 쓴 내용 {경로: 내용}."""
    last = {}
    for h in load_history():
        if same_path(h["project"]) == same_path(project):
            last.update({same_path(f["path"]): f["after"] for f in h["files"]})
    return last


def restore_target(project):
    """되돌릴 수 있는 적용: 아직 되돌리지 않은 가장 최근 적용."""
    for h in reversed(load_history()):
        if same_path(h["project"]) == same_path(project) and any(is_role_file(project, f["path"]) for f in h["files"]):
            return None if h["undone"] or h["restores"] else h  # 되돌린 뒤에는 그 앞의 적용으로 더 거슬러 가지 않는다
    return None


def restore_plan(project, entry):
    """→ (되돌릴 파일 [(path, 지금, 이전)], 적용 뒤 밖에서 고쳐져 그대로 둘 파일 [path]).
    파일 내용이 그때 프로그램이 쓴 내용과 같을 때만 그 이전 내용으로 되돌린다."""
    changes, skipped = [], []
    for f in entry["files"]:
        if not is_role_file(project, f["path"]):
            continue
        now = current(f["path"])
        if now == f["after"]:
            changes.append((f["path"], now, f["before"]))
        elif now != f["before"]:
            skipped.append(f["path"])
    return changes, skipped


def history_view(project):
    target = restore_target(project)
    out = []
    for h in reversed(load_history()):
        if same_path(h["project"]) != same_path(project):
            continue
        item = {k: h[k] for k in ("id", "time", "label", "restores", "undone")}
        item["files"] = [f["path"] for f in h["files"]]
        if target and h["id"] == target["id"]:
            changes, skipped = restore_plan(project, h)
            item.update({"restorable": True, "diff": diff_of(changes), "skipped": skipped})
        out.append(item)
    return out


def restore(project, entry_id):
    target = restore_target(project)
    if not target or target["id"] != entry_id:
        return {"error": "되돌릴 수 있는 것은 가장 최근 적용뿐입니다. 화면을 새로 고치세요."}
    changes, skipped = restore_plan(project, target)
    error, _ = write_all(changes)
    if error:
        return {"error": "되돌리지 못했습니다: " + error}
    if changes:
        add_history(project, changes, f"{target['time']} 적용 되돌리기", restores=target["id"])
    hist = load_history()
    for h in hist:
        if h["id"] == target["id"]:
            h["undone"] = True
    save_json(HISTORY, hist)
    return {"written": [p for p, _, _ in changes], "skipped": skipped}


def diff_of(changes):
    out = []
    for path, old, new in changes:
        d = "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), "현재 " + path, "적용 후 " + path))
        if d:
            out.append({"path": path, "diff": d})
    return out


# ---------- 모델 카탈로그 (Claude Code가 계정별로 갱신하는 캐시를 그대로 읽는다) ----------
CATALOG_DIR = os.path.expanduser("~/.claude/cache/model-catalog")
ALL_EFFORTS = ["low", "medium", "high", "xhigh", "max"]
# Claude Code 앱(한국어)의 노력 메뉴에 나오는 이름. 여기 없는 새 단계는 카탈로그의 이름을 그대로 쓴다.
EFFORT_LABELS = {"low": "낮음", "medium": "중간", "high": "높음", "xhigh": "엑스트라", "max": "최대"}


@functools.lru_cache(maxsize=None)
def claude_version():
    try:
        out = subprocess.run(["claude", "--version"], capture_output=True, text=True, timeout=10).stdout
        return tuple(int(x) for x in out.split()[0].split("."))
    except Exception:
        return None


def load_models():
    """호출할 때마다 카탈로그를 다시 읽으므로 Claude Code가 갱신하면 목록도 따라 바뀐다.
    카탈로그 파일은 계정·실행 환경(CLI, 데스크톱)별로 여러 개라서 가장 최근에 받아 온 것을 쓴다."""
    best = None
    for path in glob.glob(os.path.join(CATALOG_DIR, "*.json")):
        try:
            d = json.loads(read_text(path))
            cfg = d["catalog"]["config"]
            cfg["models"][0]["id"]
        except Exception:
            continue  # 카탈로그가 아닌 파일이거나 형식이 바뀐 파일
        if best is None or d.get("fetchedAt", 0) > best[0]:
            best = (d.get("fetchedAt", 0), cfg)
    if best is None:  # Claude Code를 실행한 적이 없거나 캐시 형식이 바뀐 경우: 별칭만 제공한다
        return {"synced": False, "fetched_at": "", "models": [], "all_efforts": ALL_EFFORTS, "effort_labels": EFFORT_LABELS,
                "aliases": [{"id": a, "target": ""} for a in ("fable", "haiku", "opus", "sonnet")]}
    fetched, cfg = best
    installed = claude_version()
    models, labels = [], {}
    for m in cfg["models"]:
        rt = m.get("runtime") or {}
        need = m.get("min_claude_code_version", "")
        try:
            usable = not (need and installed) or installed >= tuple(int(x) for x in need.split("."))
        except ValueError:
            usable = True
        for o in (m.get("thinking") or {}).get("effort_options") or []:
            labels.setdefault(o["id"], o.get("name", o["id"]))
        models.append({"id": m["id"], "name": m.get("name", m["id"]), "family": m.get("short_name", ""), "efforts": rt.get("effort_levels") or [],
                       "default_effort": rt.get("default_effort", ""), "usable": usable, "needs_version": need})
    vocab = (cfg.get("settings_vocabulary") or {}).get("effort_level") or {}
    aliases = [{"id": a, "target": t.get("default", "")} for a, t in sorted((cfg.get("provider_alias_targets") or {}).items())]
    return {"synced": True, "fetched_at": time.strftime("%Y-%m-%d %H:%M", time.localtime(fetched / 1000)),
            "claude_version": ".".join(map(str, installed)) if installed else "",
            "aliases": aliases, "models": models, "all_efforts": sorted(vocab, key=vocab.get) or ALL_EFFORTS,
            "effort_labels": {**labels, **EFFORT_LABELS}}


@functools.lru_cache(maxsize=None)
def codex_models():
    """설치된 Codex가 알려 주는 모델 목록. Codex가 없거나 형식이 바뀌면 빈 목록을 주고 화면에서 직접 적게 한다."""
    empty = {"synced": False, "fetched_at": "", "models": [], "aliases": [], "all_efforts": ALL_EFFORTS, "effort_labels": EFFORT_LABELS}
    try:
        out = subprocess.run(["codex", "debug", "models"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL).stdout
        models = [{"id": m["slug"], "name": m.get("display_name", m["slug"]), "family": "",
                   "efforts": [e["effort"] for e in m.get("supported_reasoning_levels") or []],
                   "default_effort": m.get("default_reasoning_level", ""), "usable": m.get("visibility") == "list", "needs_version": ""}
                  for m in json.loads(out)["models"]]
    except Exception:
        return empty
    seen = [e for m in models for e in m["efforts"]]
    efforts = [e for e in ALL_EFFORTS if e in seen] + sorted(set(seen) - set(ALL_EFFORTS))
    return {**empty, "synced": bool(models), "models": models, "all_efforts": efforts or ALL_EFFORTS}


def product_models(product):
    return codex_models() if product == "codex" else load_models()


# ---------- 구성 세트 / 위임 기록 ----------
def same_path(p):
    """경로 비교용 값. macOS는 같은 한글 경로를 다른 유니코드 형태로 돌려주기도 한다."""
    return unicodedata.normalize("NFC", os.path.realpath(p))


def load_sets():
    return json.loads(read_text(SETS)) if os.path.exists(SETS) else {}


def load_library():
    lib = json.loads(read_text(LIBRARY)) if os.path.exists(LIBRARY) else {}
    return {"roles": lib.get("roles", []), "folders": lib.get("folders", [EXAMPLE])}


def save_json(path, obj):
    write_text(path + ".tmp", json.dumps(obj, ensure_ascii=False, indent=2))
    os.replace(path + ".tmp", path)  # 쓰다 멈춰도 원래 파일이 잘리지 않는다


def read_codex_child(path):
    """Codex 자식 세션 원문에서 실제로 적용된 역할·모델·수행한 작업·결과를 읽는다.
    부모 대화를 이어받은 자식은 앞부분에 부모 기록이 복사돼 있어서, 자식 자신의 구간만 본다."""
    info = {"applied_role": None, "parent_id": None, "model": None, "effort": None, "actions": [], "result": None, "state": "진행 중"}
    start = 0
    for n, line in enumerate(read_text(path).split("\n")):
        try:
            e = json.loads(line)
            p = e.get("payload") or {}
        except ValueError:
            continue
        if n == 0 and e.get("type") == "session_meta":
            spawn = ((p.get("source") or {}).get("subagent") or {}).get("thread_spawn") or {} if isinstance(p.get("source"), dict) else {}
            info.update({"applied_role": p.get("agent_role") or spawn.get("agent_role"), "parent_id": p.get("parent_thread_id")})
            start = p.get("subagent_history_start_ordinal") or 0
        if (e.get("ordinal") or 0) < start:
            continue
        if e.get("type") == "turn_context":
            info.update({"model": p.get("model") or info["model"], "effort": p.get("effort") or info["effort"]})
        elif e.get("type") == "response_item" and p.get("type") in ("function_call", "custom_tool_call", "local_shell_call"):
            arg = p.get("input") or p.get("arguments") or json.dumps(p.get("action") or "", ensure_ascii=False)
            cmd = re.search(r'cmd:\s*"((?:[^"\\]|\\.)*)"', arg)  # 셸 명령은 exec 도구의 스크립트 안에 들어 있다
            info["actions"].append(f"{p.get('name') or 'shell'} {cmd.group(1) if cmd else arg}".strip()[:300])
        elif e.get("type") == "event_msg" and p.get("type") == "task_complete":
            info.update({"result": p.get("last_agent_message"), "state": "완료"})
        elif e.get("type") == "event_msg" and p.get("type") == "turn_aborted" and info["state"] != "완료":
            info["state"] = "중단됨"
    return info


def fill_codex(recs):
    """Codex 기록에 자식 세션 원문에서 읽은 내용을 붙인다. 끝난 세션은 data/에 보관해 원문이 지워져도 남는다."""
    cache = json.loads(read_text(CODEX_CHILDREN)) if os.path.exists(CODEX_CHILDREN) else {}
    dirty = False
    for r in recs:
        if r.get("product") != "codex":
            continue
        info = cache.get(r["id"])
        path = r.get("child_transcript") or ""
        if not (info and info["state"] == "완료") and os.path.exists(path):
            try:
                fresh = read_codex_child(path)
            except OSError:
                fresh = None
            if fresh and fresh != info:
                info = cache[r["id"]] = fresh
                dirty = True
        r.update({k: v for k, v in (info or {"state": "원문 없음"}).items() if v or k not in r})
    if dirty:
        save_json(CODEX_CHILDREN, cache)


def load_delegations(project=None):
    """위임 기록(최신순). 각 기록에 등록된 폴더 경로(folder)를 붙인다. project를 주면 그 폴더 것만."""
    if not os.path.exists(DELEGATIONS):
        return []
    known = {same_path(p): p for p in load_library()["folders"]}
    recs = []
    for l in read_text(DELEGATIONS).split("\n"):
        try:
            recs.append(json.loads(l))
        except ValueError:
            continue  # 깨진 줄 하나 때문에 화면 전체가 멈추지 않게 건너뛴다
    recs.reverse()
    fill_codex(recs)
    for r in recs:
        r.setdefault("product", "claude")
        r["folder"] = known.get(same_path(r.get("project") or ""), r.get("project") or "")
    return [r for r in recs if not project or same_path(r["folder"]) == same_path(project)]


def folder_roles(project):
    """폴더의 현재 상태: 디스크에서 읽은 두 제품의 역할(프로젝트 + 개인 공통)."""
    roles = []
    for product, spec in PRODUCTS.items():
        roles += read_roles(role_dir(project, product), "프로젝트", product) + read_roles(spec["user_dir"], "개인 공통", product)
    return roles


def project_docs(project):
    docs = []
    for name in DOCS:
        path = os.path.join(project, name)
        if os.path.isfile(path):
            try:
                docs.append({"path": path, "text": read_text(path)})
            except (OSError, UnicodeDecodeError) as e:
                docs.append({"path": path, "error": str(e)})
    return docs


def folder_summaries():
    """등록한 폴더와 위임 기록이 있는 폴더의 현재 상태."""
    recs = load_delegations()
    registered = load_library()["folders"]
    paths = list(registered)
    for r in recs:
        if r["folder"] and r["folder"] not in paths:
            paths.append(r["folder"])
    return [{"path": p, "registered": p in registered, "exists": os.path.isdir(p),
             "hook": {product: hook_installed(p, product) for product in PRODUCTS},
             "roles": [{k: r[k] for k in ("product", "name", "model", "effort")} for r in folder_roles(p) if r["source"] == "프로젝트"],
             "records": sum(r["folder"] == p for r in recs)} for p in paths]


def text_of(content):
    if isinstance(content, str):
        return content
    return "\n".join(c.get("text", "") for c in content or [] if isinstance(c, dict) and c.get("type") == "text")


def raw_compare_codex(rec):
    """Codex는 위임 요청을 암호화해 저장하므로 요청은 대조할 수 없다.
    Hook이 받은 역할·부모 세션을 자식 세션 원문에 남은 값과 대조하고, 결과가 원문에 있는지 본다."""
    path = rec.get("child_transcript") or ""
    raw = read_codex_child(path) if os.path.exists(path) else {}
    return {"raw": {"request": None, "role": raw.get("applied_role"), "result": raw.get("result")},
            "match": {"request": None, "role": bool(raw) and raw["applied_role"] == rec.get("role"),
                      "parent": bool(raw) and raw["parent_id"] == rec.get("session_id"),
                      "result": bool(raw.get("result")) and raw["result"] == rec.get("result")}}


def raw_compare(rec):
    """세션 원문(transcript)에서 같은 호출 ID의 요청·결과를 찾아 기록과 대조한다."""
    if rec.get("product") == "codex":
        return raw_compare_codex(rec)
    raw = {"request": None, "role": None, "result": None}
    path = rec.get("transcript_path") or ""
    if os.path.exists(path):
        for line in read_text(path).split("\n"):
            try:
                content = (json.loads(line).get("message") or {}).get("content")
            except Exception:
                continue
            for c in content if isinstance(content, list) else []:
                if not isinstance(c, dict):
                    continue
                if c.get("type") == "tool_use" and c.get("id") == rec["id"]:
                    raw["request"] = c["input"].get("prompt")
                    raw["role"] = c["input"].get("subagent_type")
                if c.get("type") == "tool_result" and c.get("tool_use_id") == rec["id"]:
                    raw["result"] = text_of(c.get("content"))
    # 원문은 결과를 들여쓰고 안내 문구를 끼워 넣어 저장하므로, 기록의 모든 줄이 원문에 있는지로 판정한다
    raw_lines = {l.strip() for l in (raw["result"] or "").splitlines()}
    rec_lines = [l.strip() for l in (rec.get("result") or "").splitlines() if l.strip()]
    result_ok = bool(rec_lines) and all(l in raw_lines for l in rec_lines)
    return {"raw": raw, "match": {"request": raw["request"] == rec.get("request"),
                                  "role": raw["role"] == rec.get("role"), "result": result_ok}}


# ---------- HTTP ----------
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, obj, ctype="application/json"):
        body = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        """다른 웹사이트가 브라우저를 통해 이 로컬 API를 호출하지 못하게 Host·Origin을 확인한다."""
        hosts = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
        origin = self.headers.get("Origin")
        if self.headers.get("Host") in hosts and (origin is None or origin in {"http://" + h for h in hosts}):
            return True
        self.send_error(403)
        return False

    def guarded(self, handle):
        if not self.allowed():
            return
        try:
            handle()
        except (KeyError, ValueError, StopIteration):  # 빠진 항목, 잘못된 JSON, 없는 id
            self.send_error(400)

    def do_GET(self):
        self.guarded(self.get)

    def do_POST(self):
        self.guarded(self.post)

    def get(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/":
            return self.send(open(os.path.join(HERE, "index.html"), "rb").read(), "text/html")
        if u.path == "/api/state":
            products = {p: {"label": spec["label"], "user_dir": spec["user_dir"], "models": product_models(p),
                            "available": p != "codex" or bool(tomllib)} for p, spec in PRODUCTS.items()}
            return self.send({"home": os.path.expanduser("~"), "products": products, "roles": load_library()["roles"],
                              "sets": load_sets(), "folders": folder_summaries()})
        if u.path == "/api/roles":
            project = q["project"]
            if not os.path.isdir(project):
                return self.send_error(404)
            roles, last, recs = folder_roles(project), last_written(project), load_delegations(project)
            for r in roles:
                wrote = last.get(same_path(r["path"]))
                r["external"] = wrote is not None and wrote != read_text(r["path"])  # 마지막 적용 뒤 프로그램 밖에서 고쳐짐
                called = "applied_role" if r["product"] == "codex" else "role"
                r["seen"] = next((d["time"] for d in recs if d["product"] == r["product"] and d.get(called) == r["name"]), "")
            base = {r["path"]: r["hash"] for r in roles}
            base.update({hook_file(project, p): digest(current(hook_file(project, p))) for p in PRODUCTS})
            return self.send({"project": project, "hook": {p: hook_installed(project, p) for p in PRODUCTS},
                              "roles": roles, "base": base, "history": history_view(project), "docs": project_docs(project)})
        if u.path == "/api/delegations":
            return self.send(load_delegations())
        if u.path == "/api/raw":
            rec = next(r for r in load_delegations() if r["id"] == q["id"])
            return self.send(raw_compare(rec))
        self.send_error(404)

    def post(self):
        b = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or "{}")
        if self.path == "/api/library":  # 역할 보관함 전체를 바꿔 저장한다
            lib = load_library()
            lib["roles"] = [{"product": product_of(r), **{k: r.get(k, "") for k in ("name",) + FIELDS}} for r in b["roles"]]
            save_json(LIBRARY, lib)
            return self.send({})
        if self.path in ("/api/folders", "/api/folders/remove"):
            lib = load_library()
            path = os.path.abspath(os.path.expanduser(b["path"]))
            same = [p for p in lib["folders"] if same_path(p) == same_path(path)]
            if self.path == "/api/folders/remove":  # 목록에서만 뺀다. 폴더의 파일은 그대로 둔다
                lib["folders"] = [p for p in lib["folders"] if p not in same]
            elif not os.path.isdir(path):
                return self.send_error(404)
            elif same_path(path) == same_path(os.path.expanduser("~")) or any(
                    same_path(role_dir(path, p)) == same_path(spec["user_dir"]) for p, spec in PRODUCTS.items()):
                return self.send_error(400)  # 홈 폴더: 개인 공통 역할 폴더가 프로젝트 역할 폴더로 다뤄진다
            elif not same:
                lib["folders"].append(path)
            save_json(LIBRARY, lib)
            return self.send({"path": same[0] if same else path})
        if self.path == "/api/sets":
            sets = load_sets()
            versions = sets.setdefault(b["name"], [])
            versions.append({"version": len(versions) + 1, "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                             "products": sorted({product_of(r) for r in b["roles"]}), "roles": b["roles"]})
            save_json(SETS, sets)
            return self.send({"name": b["name"], "version": len(versions)})
        if self.path == "/api/sets/delete":
            sets = load_sets()
            sets.pop(b["name"], None)
            save_json(SETS, sets)
            return self.send({})
        if self.path in ("/api/preview", "/api/apply"):
            changes, problems = plan(b["project"], b["roles"])
            conflicts = conflicts_of(changes, b["base"])
            if self.path == "/api/preview":
                return self.send({"diff": diff_of(changes), "problems": problems, "conflicts": conflicts})
            if conflicts or any(p["level"] == "error" for p in problems):  # 하나라도 걸리면 아무 파일도 쓰지 않는다
                return self.send({"written": [], "problems": problems, "conflicts": conflicts})
            return self.send({**apply_changes(b["project"], changes), "problems": problems, "conflicts": []})
        if self.path == "/api/restore":
            return self.send(restore(b["project"], b["id"]))
        if self.path == "/api/quit":
            self.send({})
            return threading.Thread(target=self.server.shutdown).start()
        self.send_error(404)


if __name__ == "__main__":
    url = f"http://127.0.0.1:{PORT}"
    print(f"오케스트레이션 설정 관리자 실행 중: {url}  (종료: Ctrl+C)")
    if not os.environ.get("ORCH_NO_BROWSER"):
        webbrowser.open(url)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
    print("종료했습니다.")
