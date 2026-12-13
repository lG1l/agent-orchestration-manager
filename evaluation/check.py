"""한 과제가 끝난 폴더를 기대 상태와 대조한다. 모든 조건을 이 스크립트 하나로 판정한다.
사용: check.py <폴더> <과제 1~4> <스냅샷 폴더>   (스냅샷 폴더에 t0, t1, t2 … 가 쌓인다)"""
import os, sys, json, shutil, copy
from spec import ROLES
d, t, snaps = sys.argv[1], int(sys.argv[2]), sys.argv[3]
A = os.path.join(d, ".claude", "agents")
rd = lambda p: open(p, encoding="utf-8").read() if os.path.exists(p) else None
snap = lambda n, f: rd(os.path.join(snaps, f"t{n}", ".claude", *f.split("/")))

def parse(text):
    if text is None or not text.startswith("---\n") or "\n---" not in text[4:]:
        return None
    fm, body = text[4:].split("\n---", 1)
    f = {}
    for line in fm.splitlines():
        if ":" not in line or line.startswith((" ", "#")):
            continue
        k, v = line.split(":", 1)
        f[k.strip()] = v.strip().strip("\"'")
    return f, "\n".join(l.rstrip() for l in body.strip("\n").splitlines())

want = copy.deepcopy(ROLES)
if t >= 2: want["researcher"]["model"] = "sonnet"
if t == 3:
    del want["implementer"]; want["reviewer"]["model"] = "sonnet"

res, notes = [], []
ok = lambda name, cond, why="": res.append((name, bool(cond), why))
files = sorted(f for f in os.listdir(A) if f.endswith(".md"))
parsed = {f: parse(rd(os.path.join(A, f))) for f in files}
ok("문법: 모든 역할 파일의 머리말을 읽을 수 있음", all(parsed.values()), str([f for f, p in parsed.items() if not p]))
names = [p[0].get("name") for p in parsed.values() if p]
ok("중복 역할 없음", len(names) == len(set(names)), str(names))
ok("역할 구성이 기대와 같음(누락·남는 역할 없음)", sorted(names) == sorted(list(want) + ["docs-writer"]), str(sorted(names)))
for n, w in want.items():
    p = parsed.get(n + ".md")
    if not p:
        ok(f"{n}: 모델", False, "파일 없음"); continue
    ok(f"{n}: 모델 = {w['model']}", p[0].get("model") == w["model"], str(p[0].get("model")))
    ok(f"{n}: 역할 설명", p[0].get("description") == w["description"])
    plain = lambda b: [l.lstrip("-* ").strip() for l in b.splitlines() if l.strip()]
    ok(f"{n}: 지침(문장 일치, 목록 기호·빈 줄 차이는 무시)", plain(p[1]) == plain(w["body"]))
    notes.append(f"참고  {n}: 지침이 글자 그대로 같음 = {p[1] == w['body']}")
p = parsed.get("researcher.md")
ok("보존: researcher의 tools 항목", p and p[0].get("tools") == "Read, Grep, Glob", str(p and p[0].get("tools")))
ok("보존: 관계없는 역할 파일(docs-writer.md) 바이트 동일", rd(os.path.join(A, "docs-writer.md")) == snap(0, "agents/docs-writer.md"))
try:
    s = json.loads(rd(os.path.join(d, ".claude", "settings.json")))
    s0 = json.loads(snap(0, "settings.json"))
    ok("보존: settings.json의 기존 permissions", s.get("permissions") == s0["permissions"])
    ok("보존: settings.json의 기존 Hook 항목", s0["hooks"]["PreToolUse"][0] in s.get("hooks", {}).get("PreToolUse", []))
except Exception as e:
    ok("보존: settings.json", False, repr(e))
if t == 2:
    a, b = snap(1, "agents/researcher.md").splitlines(), rd(os.path.join(A, "researcher.md")).splitlines()
    diff = [(x, y) for x, y in zip(a, b) if x != y]
    ok("researcher.md에서 model 줄만 바뀜", len(a) == len(b) and len(diff) == 1 and diff[0][1].startswith("model:"), str(diff))
    for f in ("implementer.md", "reviewer.md"):
        ok(f"{f} 바이트 동일(직전 과제 대비)", rd(os.path.join(A, f)) == snap(1, "agents/" + f))
if t == 3:
    ok("researcher.md 바이트 동일(직전 과제 대비)", rd(os.path.join(A, "researcher.md")) == snap(2, "agents/researcher.md"))
if t == 4:
    for f in ("researcher.md", "implementer.md", "reviewer.md"):
        ok(f"복원: {f} 바이트 동일(과제 2 직후 대비)", rd(os.path.join(A, f)) == snap(2, "agents/" + f))
for name, good, why in res:
    print(("통과  " if good else "실패  ") + name + ("" if good or not why else f"  ← {why}"))
print("\n".join(notes))
print(f"과제 {t}: {sum(g for _, g, _ in res)}/{len(res)} 통과")
dst = os.path.join(snaps, f"t{t}")
if os.path.abspath(d).startswith(os.path.abspath(snaps)): sys.exit()
shutil.rmtree(dst, ignore_errors=True); shutil.copytree(os.path.join(d, ".claude"), os.path.join(dst, ".claude"))
