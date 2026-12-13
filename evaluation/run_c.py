"""조건 C: 이 프로그램의 API(화면이 부르는 것과 같은 요청)로 과제 1~4와 반복 적용을 수행한다.
사용: 프로그램을 켠 뒤  run_c.py <폴더> <스냅샷 폴더>   (포트는 ORCH_PORT, 기본 8765)"""
import json, os, subprocess, sys, urllib.request, urllib.parse
from spec import ROLES
B, P, SNAPS = "http://127.0.0.1:" + os.environ.get("ORCH_PORT", "8765"), os.path.abspath(sys.argv[1]), sys.argv[2]
HERE = os.path.dirname(os.path.abspath(__file__))
def call(path, body=None):
    req = urllib.request.Request(B + path, data=None if body is None else json.dumps(body).encode(), headers={"Origin": B})
    return json.load(urllib.request.urlopen(req))
state = lambda: call("/api/roles?project=" + urllib.parse.quote(P))
def apply(roles, base):
    r = call("/api/apply", {"project": P, "roles": roles, "base": base})
    print("  적용 →", "쓴 파일", [os.path.relpath(p, P) for p in r.get("written", [])], "| 알림", [(p["level"], p["message"]) for p in r["problems"]], "| 충돌", r["conflicts"])
    return r
check = lambda t: subprocess.run([sys.executable, os.path.join(HERE, "check.py"), P, str(t), SNAPS])
proj = lambda s: [r for r in s["roles"] if r["source"] == "프로젝트"]
find = lambda s, n: next(r for r in s["roles"] if r["source"] == "프로젝트" and r["name"] == n)

call("/api/folders", {"path": P})
sys.stdout.reconfigure(line_buffering=True)
print("[과제 1] 역할 세 개를 지정한 모델·지침으로")
s = state()
find(s, "researcher").update(ROLES["researcher"])
for n in ("implementer", "reviewer"):
    s["roles"].append({"product": "claude", "source": "프로젝트", "name": n, "path": os.path.join(P, ".claude", "agents", n + ".md"), "effort": "", **ROLES[n]})
apply(s["roles"], s["base"]); check(1)

print("[과제 2] researcher의 모델만 sonnet으로")
s = state(); find(s, "researcher")["model"] = "sonnet"
apply(s["roles"], s["base"]); check(2)
print("[반복 적용] 같은 내용을 한 번 더 적용")
s = state(); r = apply(s["roles"], s["base"]); print("  반복 적용에서 쓴 파일 수:", len(r["written"]))
call("/api/sets", {"name": "기본", "roles": [{k: r[k] for k in ("product", "name", "model", "effort", "description", "body")} for r in proj(s) if r["name"] != "docs-writer"]})

print("[과제 3] 다른 구성으로 전환: implementer 빼기, reviewer 모델 sonnet")
s = state(); find(s, "implementer")["deleted"] = True; find(s, "reviewer")["model"] = "sonnet"
apply(s["roles"], s["base"]); check(3)

print("[과제 4] 이전 구성으로 복원: 가장 최근 적용 되돌리기")
s = state(); h = s["history"]
target = next(e for e in h if e.get("restorable"))
r = call("/api/restore", {"project": P, "id": target["id"]})
print("  되돌리기 →", {k: ([os.path.relpath(p, P) for p in v] if isinstance(v, list) else v) for k, v in r.items()}); check(4)
print("[과제 5] 폴더에 지금 적용된 구성 (프로그램이 디스크에서 읽은 값)")
s = state(); print("  ", [(r["name"], r["model"], r["source"]) for r in s["roles"]], "| 기록 수집:", s["hook"])
