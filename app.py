#!/usr/bin/env python3
"""코딩 에이전트 오케스트레이션 설정 관리자 (MVP). 실행: python3 app.py"""
import difflib
import glob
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

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
SETS = os.path.join(DATA, "sets.json")
LIBRARY = os.path.join(DATA, "library.json")  # 프로그램에 저장해 둔 역할과 등록한 폴더 목록
EXAMPLE = os.path.join(HERE, "example-project")
DELEGATIONS = os.path.join(DATA, "delegations.jsonl")
USER_AGENTS = os.environ.get("ORCH_USER_AGENTS") or os.path.expanduser("~/.claude/agents")
HOOK_RUN = f'python3 "{os.path.join(HERE, "hook.py")}"'  # 예전에 적용한 폴더에 남아 있는 형식
# 이 프로그램 폴더를 옮기거나 지우면 python3가 종료 코드 2로 끝나 Claude Code가 오류를 대화에 싣는다. 그래서 항상 0으로 끝낸다.
HOOK_CMD = HOOK_RUN + " || true"
PORT = int(os.environ.get("ORCH_PORT", "8765"))


# ---------- 역할 파일 (YAML 머리말 + Markdown) ----------
def parse_role(text):
    fm, body = "", text
    if text.startswith("---\n") and "\n---" in text[4:]:
        end = text.index("\n---", 4)
        fm, body = text[4:end], text[end + 4:]
    fields = {}
    for line in fm.splitlines():
        if ":" in line and not line.startswith((" ", "\t", "#")):
            k, v = line.split(":", 1)
            v = v.strip()
            try:
                fields[k.strip()] = json.loads(v) if v.startswith('"') else v.strip("'")
            except ValueError:
                fields[k.strip()] = v.strip("\"'")
    return fm, fields, body.strip("\n")


def yaml_value(v):
    """콜론·샵 등이 들어가 YAML이 깨질 수 있는 값은 따옴표로 감싼다."""
    if ": " in v or " #" in v or v.endswith(":") or v[:1] in "[{\"'-&*!|>%@`#?,":
        return json.dumps(v, ensure_ascii=False)
    return v


def read_roles(directory, source):
    roles = []
    for path in sorted(glob.glob(os.path.join(directory, "*.md"))):
        _, f, body = parse_role(open(path).read())
        roles.append({"source": source, "path": path, "name": f.get("name", os.path.basename(path)[:-3]),
                      "model": f.get("model", ""), "effort": f.get("effort", ""), "description": f.get("description", ""), "body": body})
    return roles


def render_role(path, role):
    """현재 파일에서 model·effort·description·지침만 바꾼 새 내용을 만든다. 바뀐 게 없으면 원문 그대로.
    파일이 없으면 새 역할 파일 전체를 만든다."""
    if not os.path.exists(path):
        vals = {k: " ".join(role.get(k, "").split()) for k in ("description", "model", "effort")}
        lines = [f"name: {role['name']}"] + [f"{k}: {yaml_value(v)}" for k, v in vals.items() if v]
        return "", "---\n" + "\n".join(lines) + "\n---\n\n" + role["body"].strip("\n") + "\n"
    old = open(path).read()
    fm, f, body = parse_role(old)
    keys = ("model", "effort", "description")
    want = {k: " ".join(role.get(k, f.get(k, "")).split()) for k in keys}  # 예전 구성 세트에는 effort가 없다
    if all(want[k] == f.get(k, "") for k in keys) and body == role["body"].strip("\n"):
        return old, old
    lines = fm.splitlines()
    for key in keys:
        if want[key] == f.get(key, ""):
            continue
        idx = [i for i, l in enumerate(lines) if l.startswith(key + ":")]
        if not want[key]:  # 비우면 줄을 지워 Claude Code 기본값을 따르게 한다
            lines = [l for i, l in enumerate(lines) if i not in idx]
        elif idx:
            lines[idx[0]] = f"{key}: {yaml_value(want[key])}"
        else:
            lines.append(f"{key}: {yaml_value(want[key])}")
    return old, "---\n" + "\n".join(lines) + "\n---\n\n" + role["body"].strip("\n") + "\n"


def nfc(c):
    return unicodedata.normalize("NFC", c or "")


def has_hook(post):
    return any(nfc(h.get("command")) in (nfc(HOOK_CMD), nfc(HOOK_RUN)) for e in post for h in e.get("hooks", []))


def render_settings(project):
    """프로젝트 settings.json에 위임 수집 Hook을 추가한다. 기존 Hook은 보존하고 중복 추가하지 않는다."""
    path = os.path.join(project, ".claude", "settings.json")
    old = open(path).read() if os.path.exists(path) else ""
    cfg = json.loads(old) if old.strip() else {}
    post = cfg.setdefault("hooks", {}).setdefault("PostToolUse", [])
    outdated = [h for e in post for h in e.get("hooks", []) if nfc(h.get("command")) == nfc(HOOK_RUN)]
    if has_hook(post) and not outdated:
        return path, old, old
    for h in outdated:  # 예전 형식의 명령은 새로 추가하지 않고 그 자리에서 바꾼다
        h["command"] = HOOK_CMD
    if not outdated:
        post.append({"matcher": "Agent|Task", "hooks": [{"type": "command", "command": HOOK_CMD}]})
    return path, old, json.dumps(cfg, indent=2, ensure_ascii=False) + "\n"


def plan(project, roles):
    """적용 시 바뀔 파일 목록 [(path, old, new)]. new가 빈 문자열이면 파일을 지운다.
    이 폴더의 역할 파일, 개인 공통 역할 파일, 이 폴더의 settings.json만 대상이다."""
    allowed = {os.path.realpath(os.path.join(project, ".claude", "agents")), os.path.realpath(USER_AGENTS)}
    changes = []
    for r in roles:
        path, name = r["path"], r.get("name", "")
        if os.path.dirname(os.path.realpath(path)) not in allowed or not path.endswith(".md"):
            continue  # 그 밖의 파일은 건드리지 않는다
        if r.get("deleted"):
            if os.path.exists(path):
                changes.append((path, open(path).read(), ""))
            continue
        if not os.path.exists(path) and not (re.fullmatch(r"[a-z0-9][a-z0-9-]*", name) and os.path.basename(path) == name + ".md"):
            continue  # 새 역할은 이름과 파일 이름이 맞을 때만 만든다
        old, new = render_role(path, r)
        changes.append((path, old, new))
    changes.append(render_settings(project))
    return changes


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
            d = json.load(open(path))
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


# ---------- 구성 세트 / 위임 기록 ----------
def same_path(p):
    """경로 비교용 값. macOS는 같은 한글 경로를 다른 유니코드 형태로 돌려주기도 한다."""
    return unicodedata.normalize("NFC", os.path.realpath(p))


def load_sets():
    return json.load(open(SETS)) if os.path.exists(SETS) else {}


def load_library():
    lib = json.load(open(LIBRARY)) if os.path.exists(LIBRARY) else {}
    return {"roles": lib.get("roles", []), "folders": lib.get("folders", [EXAMPLE])}


def save_json(path, obj):
    os.makedirs(DATA, exist_ok=True)
    json.dump(obj, open(path, "w"), ensure_ascii=False, indent=2)


def load_delegations(project=None):
    """위임 기록(최신순). 각 기록에 등록된 폴더 경로(folder)를 붙인다. project를 주면 그 폴더 것만."""
    if not os.path.exists(DELEGATIONS):
        return []
    known = {same_path(p): p for p in load_library()["folders"]}
    recs = []
    for l in open(DELEGATIONS):
        try:
            recs.append(json.loads(l))
        except ValueError:
            continue  # 깨진 줄 하나 때문에 화면 전체가 멈추지 않게 건너뛴다
    recs.reverse()
    for r in recs:
        r["folder"] = known.get(same_path(r.get("project") or ""), r.get("project") or "")
    return [r for r in recs if not project or same_path(r["folder"]) == same_path(project)]


def hook_installed(project):
    try:
        cfg = json.load(open(os.path.join(project, ".claude", "settings.json")))
        return has_hook(cfg["hooks"]["PostToolUse"])
    except Exception:
        return False


def folder_summaries():
    """등록한 폴더와 위임 기록이 있는 폴더의 현재 상태."""
    recs = load_delegations()
    registered = load_library()["folders"]
    paths = list(registered)
    for r in recs:
        if r["folder"] and r["folder"] not in paths:
            paths.append(r["folder"])
    return [{"path": p, "registered": p in registered, "exists": os.path.isdir(p), "hook": hook_installed(p),
             "roles": [{k: r[k] for k in ("name", "model", "effort")} for r in read_roles(os.path.join(p, ".claude", "agents"), "프로젝트")],
             "records": sum(r["folder"] == p for r in recs)} for p in paths]


def text_of(content):
    if isinstance(content, str):
        return content
    return "\n".join(c.get("text", "") for c in content or [] if isinstance(c, dict) and c.get("type") == "text")


def raw_compare(rec):
    """세션 원문(transcript)에서 같은 호출 ID의 요청·결과를 찾아 기록과 대조한다."""
    raw = {"request": None, "role": None, "result": None}
    path = rec.get("transcript_path") or ""
    if os.path.exists(path):
        for line in open(path):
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

    def do_GET(self):
        if not self.allowed():
            return
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/":
            return self.send(open(os.path.join(HERE, "index.html"), "rb").read(), "text/html")
        if u.path == "/api/state":
            return self.send({"home": os.path.expanduser("~"), "user_dir": USER_AGENTS, "roles": load_library()["roles"],
                              "sets": load_sets(), "folders": folder_summaries(), "models": load_models()})
        if u.path == "/api/roles":
            project = q["project"]
            if not os.path.isdir(project):
                return self.send_error(404)
            return self.send({"project": project, "hook": hook_installed(project),
                              "roles": read_roles(os.path.join(project, ".claude", "agents"), "프로젝트")
                              + read_roles(USER_AGENTS, "개인 공통")})
        if u.path == "/api/delegations":
            return self.send(load_delegations())
        if u.path == "/api/raw":
            rec = next(r for r in load_delegations() if r["id"] == q["id"])
            return self.send(raw_compare(rec))
        self.send_error(404)

    def do_POST(self):
        if not self.allowed():
            return
        b = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/library":  # 역할 보관함 전체를 바꿔 저장한다
            lib = load_library()
            lib["roles"] = [{k: r.get(k, "") for k in ("name", "model", "effort", "description", "body")} for r in b["roles"]]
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
            elif not same:
                lib["folders"].append(path)
            save_json(LIBRARY, lib)
            return self.send({"path": same[0] if same else path})
        if self.path == "/api/sets":
            sets = load_sets()
            versions = sets.setdefault(b["name"], [])
            versions.append({"version": len(versions) + 1, "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"), "roles": b["roles"]})
            save_json(SETS, sets)
            return self.send({"name": b["name"], "version": len(versions)})
        if self.path == "/api/sets/delete":
            sets = load_sets()
            sets.pop(b["name"], None)
            save_json(SETS, sets)
            return self.send({})
        if self.path == "/api/preview":
            return self.send(diff_of(plan(b["project"], b["roles"])))
        if self.path == "/api/apply":
            changes = plan(b["project"], b["roles"])
            written = []
            for path, old, new in changes:
                if old == new:
                    continue
                if new:
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    open(path, "w").write(new)
                else:
                    os.remove(path)
                written.append(path)
            return self.send({"written": written})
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
