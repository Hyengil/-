# -*- coding: utf-8 -*-
"""구독 엔진(claude-code) 시험. 진짜 claude 대신 가짜 명령줄 도구를 세워 앱의 처리만 본다. 사용량을 쓰지 않는다.
실행: .venv\\Scripts\\python.exe 시험_구독엔진.py <빈 폴더 절대경로>
"""
import importlib.util
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("auto", HERE / "자동집필.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

base = Path(sys.argv[1])
base.mkdir(parents=True, exist_ok=True)
fake = base / "fake_claude.py"
state = base / "fake_state.json"
fake.write_text(r'''# -*- coding: utf-8 -*-
import json, os, sys
st_p = sys.argv[0].replace("fake_claude.py", "fake_state.json")
st = json.load(open(st_p, encoding="utf-8"))
args = sys.argv[1:]
stdin = sys.stdin.buffer.read().decode("utf-8")
st.setdefault("calls", []).append({"args": args, "has_key": "ANTHROPIC_API_KEY" in os.environ,
                                   "maxtok": os.environ.get("CLAUDE_CODE_MAX_OUTPUT_TOKENS"), "stdin_len": len(stdin)})
mode = st["modes"].pop(0) if st["modes"] else "ok"
json.dump(st, open(st_p, "w", encoding="utf-8"), ensure_ascii=False)
if mode == "badflag" and "--system-prompt-file" in args:
    sys.stderr.write("error: unknown option '--system-prompt-file'\n"); sys.exit(1)
if mode == "limit":
    print(json.dumps({"type": "result", "is_error": True, "result": "Claude AI usage limit reached|1"})); sys.exit(1)
if mode == "auth":
    print(json.dumps({"type": "result", "is_error": True, "result": "Not logged in · Please run /login"})); sys.exit(1)
if "[출력 형식]" in stdin:
    res = "```json\n" + json.dumps({"must_fix": [], "author_needed": []}, ensure_ascii=False) + "\n```"
elif mode == "badjson":
    res = "이건 JSON이 아니다"
else:
    res = "본문 결과"
if mode == "badjson_schema":
    res = "형식 깨짐"
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": res, "total_cost_usd": 0.5,
                  "usage": {"input_tokens": 10, "output_tokens": 20}}, ensure_ascii=False))
''', encoding="utf-8")
os.environ["CLAUDE_CLI"] = sys.executable + "|" + str(fake)
os.environ["ANTHROPIC_API_KEY"] = "test-dummy-not-real"     # 자식 프로세스에 넘어가면 안 된다
time.sleep = lambda s: None                                 # 한도 대기는 건너뛴다

ok = True
def check(name, cond):
    global ok
    ok &= bool(cond)
    print(("통과 " if cond else "실패 ") + name)

def setup(modes):
    json.dump({"modes": modes}, open(state, "w", encoding="utf-8"))
    work = base / f"w{time.time_ns()}"
    work.mkdir()
    c = m.Caller(work, None, dry_run=False, engine="claude-code")
    return c, work

SYS = [("시스템 블록 A", True), ("시스템 블록 B", True)]

c, w = setup(["ok"])
out = c.call("plan1", SYS, "지시", effort="high")
st = json.load(open(state, encoding="utf-8"))
call0 = st["calls"][0]
check("일반 호출: 결과 글을 돌려줌", out == "본문 결과")
check("자식 프로세스에 API 키가 넘어가지 않음(구독으로 청구)", call0["has_key"] is False)
check("모델·effort·도구 끔·세션 저장 안 함 옵션", all(x in call0["args"] for x in
      ["--model", m.MODEL, "--effort", "high", "--disallowedTools", "*", "--no-session-persistence"]))
check("시스템 프롬프트는 파일로 넘김", "--system-prompt-file" in call0["args"]
      and (w / "_자동" / "cc_시스템.txt").read_text(encoding="utf-8") == "시스템 블록 A\n\n시스템 블록 B")
check("최대 출력 길이를 환경변수로 넘김", call0["maxtok"] == "128000")
rec = json.loads((w / "_자동" / "비용.jsonl").read_text(encoding="utf-8").splitlines()[-1])
check("비용 기록: 청구 0, 환산액만 따로, 예산 누적에 안 셈", rec["usd"] == 0 and rec["환산usd"] == 0.5 and c.spent == 0)

c, w = setup(["ok"])
r = c.call("review1화", SYS, "검수", effort="medium", schema=m.REVIEW_SCHEMA)
check("JSON 스키마 호출: 코드 블록에 싸여 와도 객체로 받음", r == {"must_fix": [], "author_needed": []})

c, w = setup(["badflag", "ok"])
out = c.call("plan1", SYS, "지시")
st = json.load(open(state, encoding="utf-8"))
check("--system-prompt-file이 없는 판이면 --append-system-prompt-file로 다시", out == "본문 결과"
      and "--append-system-prompt-file" in st["calls"][1]["args"])

c, w = setup(["limit", "limit", "ok"])
out = c.call("plan1", SYS, "지시")
rep = m.read(w / "보고" / "단계끝_보고.md")
check("구독 한도: 기다렸다가 저절로 이어서 성공", out == "본문 결과" and len(json.load(open(state, encoding='utf-8'))["calls"]) == 3)
check("구독 한도: 보고에 한 번만 남김", rep.count("## 구독 한도") == 1)

c, w = setup(["auth"])
try:
    c.call("plan1", SYS, "지시")
    check("로그인 문제면 멈춤", False)
except m.Stopped as e:
    check("로그인 문제면 멈추고 /login 안내", "/login" in str(e))

# ---------------- ChatGPT 구독(Codex) 엔진 ----------------
cx = base / "fake_codex.py"
cx_state = base / "fake_codex_state.json"
cx.write_text(r'''# -*- coding: utf-8 -*-
import json, os, sys
st_p = sys.argv[0].replace("fake_codex.py", "fake_codex_state.json")
st = json.load(open(st_p, encoding="utf-8"))
args = sys.argv[1:]
stdin = sys.stdin.buffer.read().decode("utf-8")
st.setdefault("calls", []).append({"args": args, "has_key": "OPENAI_API_KEY" in os.environ, "stdin": stdin[:200]})
mode = st["modes"].pop(0) if st["modes"] else "ok"
json.dump(st, open(st_p, "w", encoding="utf-8"), ensure_ascii=False)
out = args[args.index("-o") + 1]
print(json.dumps({"type": "thread.started"}))
if mode == "limit":
    print(json.dumps({"type": "error", "message": "You've hit your usage limit. try again at 5:21 AM."})); sys.exit(1)
if mode == "auth":
    print(json.dumps({"type": "error", "message": "401 Unauthorized: please log in"})); sys.exit(1)
res = json.dumps({"must_fix": [], "author_needed": ["x"]}, ensure_ascii=False) if "--output-schema" in args else "문제 없음"
open(out, "w", encoding="utf-8").write(res)
print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 100, "cached_input_tokens": 0, "output_tokens": 5}}))
''', encoding="utf-8")
os.environ["CODEX_CLI"] = sys.executable + "|" + str(cx)
os.environ["OPENAI_API_KEY"] = "test-dummy-not-real"
real_load_env = m.load_env
m.load_env = lambda k: {"OPENAI_MODEL": "gpt-test", "GPT_ENGINE": "codex"}.get(k)

def cx_setup(modes):
    json.dump({"modes": modes}, open(cx_state, "w", encoding="utf-8"))
    work = base / f"x{time.time_ns()}"
    work.mkdir()
    return m.Caller(work, None, dry_run=False, engine="claude-code"), work

c, w = cx_setup(["ok"])
out = c.gpt_call("arc1-검사", "시스템", "검사할 것")
cc = json.load(open(cx_state, encoding="utf-8"))["calls"][0]
check("Codex: GPT_ENGINE=codex 면 구독으로 검사하고 답을 받음", c.gpt == "codex" and out == "문제 없음")
check("Codex: API 키를 넘기지 않음, 도구 읽기 전용·기록 안 남김", cc["has_key"] is False and all(
      x in cc["args"] for x in ["exec", "-", "-m", "gpt-test", "read-only", "--ephemeral", "--skip-git-repo-check"]))
rec = json.loads((w / "_자동" / "비용.jsonl").read_text(encoding="utf-8").splitlines()[-1])
check("Codex: 비용 기록은 0달러, engine=codex", rec["usd"] == 0 and rec["engine"] == "codex" and c.spent == 0)

c, w = cx_setup(["ok"])
r = c.gpt_call("review1화", "시스템", "검수", schema=m.REVIEW_SCHEMA)
cc = json.load(open(cx_state, encoding="utf-8"))["calls"][0]
check("Codex: 스키마 호출은 --output-schema로 넘기고 객체로 받음", "--output-schema" in cc["args"]
      and r == {"must_fix": [], "author_needed": ["x"]})

c, w = cx_setup(["limit", "ok"])
r1 = c.gpt_call("a", "s", "u")
r2 = c.gpt_call("b", "s", "u")
n = len(json.load(open(cx_state, encoding="utf-8"))["calls"])
check("Codex 한도: 기다리지 않고 이번 검사만 빼고, 초기화 시각까지 다시 부르지 않음", r1 is None and r2 is None and n == 1
      and "ChatGPT 구독 한도" in m.read(w / "보고" / "단계끝_보고.md"))

c, w = cx_setup(["auth"])
r = c.gpt_call("a", "s", "u")
check("Codex 로그인 문제: GPT 검사를 끄고 codex login 안내", r is None and c.gpt is None
      and "codex login" in m.read(w / "보고" / "단계끝_보고.md"))

class Quota:
    class responses:
        @staticmethod
        def create(**kw):
            raise Exception("Error code: 429 - insufficient_quota")
m.load_env = lambda k: {"OPENAI_MODEL": "gpt-test", "OPENAI_API_KEY": "dummy"}.get(k)
c, w = cx_setup(["ok"])
c.gpt, c._gpt_key = Quota(), "dummy"
out = c.gpt_call("plan7-검사", "s", "u")
check("API 크레딧 소진 → 같은 검사를 Codex로 넘겨 이어 감", out == "문제 없음" and c.gpt == "codex"
      and "ChatGPT 구독(Codex)으로" in m.read(w / "보고" / "단계끝_보고.md"))
m.load_env = real_load_env

print("\n전체:", "통과" if ok else "실패")
sys.exit(0 if ok else 1)
