# -*- coding: utf-8 -*-
"""고정 응답 시험: 수정·장부 모델이 지시를 어겼을 때 앱이 막는지 본다 (GPT 검토의견서·개선제안·판c 추가의견 재현).
API를 부르지 않는다. 실행: .venv\\Scripts\\python.exe 시험_수정범위.py <빈 폴더 절대경로>
"""
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("auto", HERE / "자동집필.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

DRAFT = "1화. 시험\n\n“많긴 하네.”\n\n“뚫고 들어가자.”\n\n‘무니 열렸다.’"
FIX_TYPO = {"인용": "무니", "허용범위": "무니", "범위이유": "", "문제": "오타", "방향": "'문이'로. 대사 두 줄과 진입은 그대로"}


def A(k, src, dst):
    return {"지적": k, "결과": "적용", "중복대상": 0, "이유": "", "원문": src, "교체": dst}


def default_ledger(final):
    return {"사실": [{"대상": "문", "내용": "열림" if "열렸다" in final else "닫힘", "근거": "열렸다" if "열렸다" in final else "닫혔다",
                    "아는인물": "독자만", "상태": "확정"}],
            "요약": "문이 " + ("열려" if "열렸다" in final else "닫혀") + " 있다"}


def run(case, revise_rounds, draft=DRAFT, fixes=None, ledger_fn=default_ledger, ledger_retry=None):
    work = Path(sys.argv[1]) / case
    work.mkdir(parents=True, exist_ok=True)
    m.save_state(work, {"plan_done": [1, 2, 3, 4, 5, 6, 7],
                        "arcs": [{"번호": 1, "이름": "시험", "시작화": 1, "끝화": 1, "요약": ""}], "arcs_done": [1]})
    m.write(work / "설계" / "아크01_회차표.md", "| 1 | 시험 |")
    c = m.Caller(work, None, dry_run=True)
    c.dump = None
    rounds = iter(revise_rounds)
    log = {"revise_prompts": [], "ledger_prompts": []}

    def call(tag, system_blocks, user_text, effort="high", max_tokens=0, schema=None, model=None):
        if tag.startswith("draft"):
            return draft
        if tag.startswith("review"):
            return {"must_fix": [FIX_TYPO] if fixes is None else fixes, "author_needed": ["진입 여부"]}
        if tag.startswith("revise"):
            log["revise_prompts"].append(user_text[1] if isinstance(user_text, tuple) else user_text)
            return {"처리": next(rounds)}
        if tag.startswith("ledger"):
            log["ledger_prompts"].append(user_text)
            final = user_text.split("(채택본) =====\n", 1)[1].split("\n\n=====", 1)[0].split("\n\n사실:", 1)[0]
            if tag.endswith("-재"):
                return ledger_retry(final) if ledger_retry else {"사실": [], "요약": ""}
            return ledger_fn(final)
        raise AssertionError(tag)

    c.call = call
    c.gpt_call = lambda *a, **k: None
    m.cmd_write(c, work, 1, 1)
    return {"text": m.read(m.episode_path(work, 1)), "ledger": m.read(work / "설정" / "장부.md"),
            "hold": m.read(work / "설정" / "장부_보류.md"), "summ": m.read(work / "설정" / "회차요약.md"),
            "rep": m.read(work / "보고" / "단계끝_보고.md"), "work": work, **log}


ok = True
def check(name, cond):
    global ok
    ok &= bool(cond)
    print(("통과 " if cond else "실패 ") + name)


# ---------------- 수정 범위 (검토의견서 1절, 개선제안 1절)
bad = [A(1, "“많긴 하네.”\n\n“뚫고 들어가자.”\n\n‘무니 열렸다.’", "“겁나네.”\n\n“돌아가자.”\n\n‘문이 닫혔다.’")]
good = [A(1, "‘무니 열렸다.’", "‘문이 열렸다.’")]
r = run("01_범위밖수정", [bad, good])
check("범위 밖 교체는 거절되고 2회차 바른 교체만 적용", "“많긴 하네.”" in r["text"] and "“뚫고 들어가자.”" in r["text"]
      and "‘문이 열렸다.’" in r["text"] and "겁나네" not in r["text"])
check("장부·요약이 같은 채택본(문 열림)", "열림" in r["ledger"] and "열려" in r["summ"])

r = run("02_끝까지거절", [bad, bad])
check("두 번 다 거절되면 초고 유지", r["text"].strip() == DRAFT)
check("남은 지적이 보고에 남음", "수정 미완" in r["rep"])
check("작가 결정 항목(진입 여부)이 보고에 남음", "진입 여부" in r["rep"])

FX = [{"인용": "무니", "허용범위": "무니", "문제": "", "방향": ""}]
_, applied, rej = m.apply_edits("“가자.”\n\n“가자.”\n\n무니", FX, [{"지적": 1, "원문": "“가자.”", "교체": "“멈춰.”"}])
check("원문이 두 곳과 일치하면 거절", not applied and "2곳" in rej[0][1])

src = "가\n\n“많긴 하네.”\n\n‘무니 열렸다.’\n\n나"
out, applied, rej = m.apply_edits(src, FX, [{"지적": 1, "원문": "무니", "교체": "문이"}])
check("범위 밖 글자·줄바꿈 변경 0건", out == src.replace("무니", "문이") and len(applied) == 1)

line = "“많긴 하네.” “뚫고 들어가자.” 무니 열렸다."
for name, dst, want in [
        ("한 줄 안: '문이 열렸다'로 고치면 통과", "“많긴 하네.” “뚫고 들어가자.” 문이 열렸다.", True),
        ("한 줄 안: '문이 닫혔다'로 바꾸면 거절", "“많긴 하네.” “뚫고 들어가자.” 문이 닫혔다.", False),
        ("한 줄 안: 앞 대사를 손대면 거절", "“겁나네.” “뚫고 들어가자.” 문이 열렸다.", False),
        ("한 줄 안: 뒷 대사를 손대면 거절", "“많긴 하네.” “돌아가자.” 문이 열렸다.", False)]:
    out, applied, rej = m.apply_edits(line, FX, [{"지적": 1, "원문": line, "교체": dst}])
    check(name, (out == dst) if want else (out == line and len(rej) == 1))

wide = [{"인용": "무니", "허용범위": "무니 열렸다.", "문제": "", "방향": ""}]
out, applied, rej = m.apply_edits(line, wide, [{"지적": 1, "원문": "무니 열렸다.", "교체": "문이 닫혔다."}])
check("검수자가 넓힌 허용범위 안의 변경은 통과", out.endswith("문이 닫혔다.") and "“많긴 하네.”" in out)

ex = m.exemplar_text()
check("승인 견본(많긴 하네/뚫고 들어가자)이 견본 블록에 있음", "살린 것" in ex and "뚫고 들어가자" in ex)

# ---------------- 지적 추적 (판c 추가의견 1절)
D3 = "1화. 시험\n\n“많긴 하네.”\n\n‘무니 열렸다.’\n\n“안 되요.”"
F3 = [dict(FIX_TYPO, 출처="Claude"), dict(FIX_TYPO, 출처="GPT"),
      {"인용": "되요", "허용범위": "되요", "범위이유": "", "문제": "맞춤법", "방향": "돼요"}]
r1 = [A(1, "무니", "문이"), {"지적": 2, "결과": "중복", "중복대상": 1, "이유": "", "원문": "", "교체": ""}]   # 3을 빠뜨림
r2 = [A(1, "문이", "무이"), A(3, "되요", "돼요")]                                                         # 1을 다시 바꾸려 함
r = run("10_지적추적", [r1, r2], draft=D3, fixes=F3)
check("빠뜨린 3번만 2회차에 재요청", "3. [" in r["revise_prompts"][1] and "1. [" not in r["revise_prompts"][1]
      and "2. [" not in r["revise_prompts"][1])
check("이미 적용한 1번을 다시 바꾸려는 응답은 거절", "‘문이 열렸다.’" in r["text"] and "무이" not in r["text"])
check("3번은 2회차에 적용", "“안 돼요.”" in r["text"])
check("허용 안 된 응답이 보고에 남음", "이번에 처리할 번호가 아니어서 거절" in r["rep"])
rec = json.loads(m.read(r["work"] / "_자동" / "수정기록.jsonl").splitlines()[-1])
check("수정기록: 1 적용, 2 중복, 3 적용, 남음 없음", rec["처리"] == {"1": "적용", "2": "중복", "3": "적용"} and not rec["남음"])

r = run("11_불필요이유없음", [[{"지적": 1, "결과": "불필요", "중복대상": 0, "이유": "", "원문": "", "교체": ""}]] * 2)
check("이유 없는 '수정 불필요'는 처리로 안 쳐서 보고에 남음", "원문을 살린 이유가 없다" in r["rep"])

# ---------------- 장부 근거 대조 (판c 추가의견 2절)
def fake_ledger(final):
    return {"사실": [{"대상": "문", "내용": "열림", "근거": "열렸다", "아는인물": "독자만", "상태": "확정"},
                    {"대상": "보물", "내용": "금고에 있음", "근거": "금고 안에 보물이 있었다", "아는인물": "독자만", "상태": "확정"}],
            "요약": "시험"}
r = run("20_근거없음", [good], ledger_fn=fake_ledger,
        ledger_retry=lambda f: {"사실": [{"대상": "보물", "내용": "금고에 있음", "근거": "보물은 금고에", "아는인물": "독자만",
                                          "상태": "확정"}], "요약": ""})
check("원고에 없는 근거는 확정 장부에 안 들어감", "보물" not in r["ledger"] and "[문] 열림" in r["ledger"])
check("재추출 뒤에도 못 찾으면 보류 파일로", "보물" in r["hold"] and "장부 보류" in r["rep"])

D_alive = "1화. 시험\n\n“아마 살아 있을 거야.”"
r = run("21_추정", [], draft=D_alive, fixes=[],
        ledger_fn=lambda f: {"사실": [{"대상": "동료", "내용": "생존", "근거": "아마 살아 있을 거야.", "아는인물": "독자만",
                                       "상태": "확정"}], "요약": "시험"})
check("'아마 살아 있을 거야'는 확정이 아니라 화자의 추정으로", "짐작" in r["ledger"] and "(화자의 추정) 생존" in r["ledger"]
      and "/ 확정 /" not in r["ledger"])

# ---------------- 알게 된 인물 (판c 추가의견 3절)
r = run("30_알게됨", [good])
check("장부 지시에 '알게 됨' 기록 규칙이 있음", "알게 됨" in r["ledger_prompts"][0])
w = r["work"]
(w / "설정" / "장부.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in [
    {"화": 3, "대상": "장비 결함", "내용": "냉각부 균열", "근거": "-", "아는인물": "주인공", "상태": "확정"},
    {"화": 12, "대상": "장비 결함", "내용": "정비사가 알게 됨(주인공에게 들음): 냉각부 균열", "근거": "-",
     "아는인물": "정비사", "상태": "확정"}]) + "\n", encoding="utf-8")
check("11화 시점 정비사는 결함을 모름", "정비사" not in m.knowers(w, "장비 결함", 11))
check("13화 시점 정비사는 결함을 앎", {"주인공", "정비사"} <= m.knowers(w, "장비 결함", 13))

# ---------------- 대사 길이 문구 (판c 추가의견 4절)
check("견본 안내에서 '깎지 않고 덧붙여서' 문구가 빠지고 짧은 대사 보존 문구가 들어감",
      "깎지 않고 덧붙여서" not in ex.split("\n\n")[0] and "그 길이를 살린다" in ex)

print("\n전체:", "통과" if ok else "실패")
sys.exit(0 if ok else 1)
