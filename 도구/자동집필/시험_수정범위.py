# -*- coding: utf-8 -*-
"""고정 응답 시험: 수정 모델이 지시를 어겼을 때 앱이 막는지 본다 (GPT 검토의견서 1절·4절 재현).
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
QUOTE = "무니"


def run(case, revise_rounds):
    work = Path(sys.argv[1]) / case
    work.mkdir(parents=True, exist_ok=True)
    m.save_state(work, {"plan_done": [1, 2, 3, 4, 5, 6, 7],
                        "arcs": [{"번호": 1, "이름": "시험", "시작화": 1, "끝화": 1, "요약": ""}], "arcs_done": [1]})
    m.write(work / "설계" / "아크01_회차표.md", "| 1 | 시험 |")
    c = m.Caller(work, None, dry_run=True)
    c.dump = None
    rounds = iter(revise_rounds)
    seen = {}

    def call(tag, system_blocks, user_text, effort="high", max_tokens=0, schema=None):
        if tag.startswith("draft"):
            return DRAFT
        if tag.startswith("review"):
            return {"must_fix": [{"인용": QUOTE, "문제": "오타", "방향": "'문이'로. 대사 두 줄과 진입은 그대로"}],
                    "author_needed": ["진입 여부"]}
        if tag.startswith("revise"):
            return {"edits": next(rounds)}
        if tag.startswith("ledger"):
            final = user_text.split("(채택본) =====\n", 1)[1].split("\n\n사실:", 1)[0]
            seen["ledger_input"] = final
            return {"사실": ["문 상태: " + ("열림" if "열렸다" in final else "닫힘")],
                    "요약": "문이 " + ("열려" if "열렸다" in final else "닫혀") + " 있다"}
        raise AssertionError(tag)

    c.call = call
    c.gpt_call = lambda *a, **k: None
    m.cmd_write(c, work, 1, 1)
    text = m.read(m.episode_path(work, 1))
    ledger = m.read(work / "설정" / "장부.md")
    summ = m.read(work / "설정" / "회차요약.md")
    rep = m.read(work / "보고" / "단계끝_보고.md")
    return text, ledger, summ, rep


ok = True
def check(name, cond):
    global ok
    ok &= cond
    print(("통과 " if cond else "실패 ") + name)


# 1) 의견서의 시나리오: 수정 모델이 지적과 상관없는 대사·사건까지 바꾼 교체를 돌려준다
bad = [{"지적": 1, "원문": "“많긴 하네.”\n\n“뚫고 들어가자.”\n\n‘무니 열렸다.’",
        "교체": "“겁나네.”\n\n“돌아가자.”\n\n‘문이 닫혔다.’"}]
good = [{"지적": 1, "원문": "‘무니 열렸다.’", "교체": "‘문이 열렸다.’"}]
text, ledger, summ, rep = run("1_범위밖수정", [bad, good])
check("범위 밖 교체는 거절되고 2회차 바른 교체만 적용", "“많긴 하네.”" in text and "“뚫고 들어가자.”" in text
      and "‘문이 열렸다.’" in text and "겁나네" not in text)
check("장부·요약이 같은 채택본(문 열림)", "열림" in ledger and "열려" in summ)

# 2) 두 번 다 범위 밖이면 초고 그대로 두고 보고
text, ledger, summ, rep = run("2_끝까지거절", [bad, bad])
check("두 번 다 거절되면 초고 유지", text.strip() == DRAFT)
check("거절 내용이 보고에 남음", "수정 거절" in rep)
check("작가 결정 항목(진입 여부)이 보고에 남음", "진입 여부" in rep)

# 3) 원문이 두 곳과 일치하면 거절
dup_text, applied, rej = m.apply_edits("“가자.”\n\n“가자.”\n\n무니", [{"인용": "무니", "문제": "", "방향": ""}],
                                       [{"지적": 1, "원문": "“가자.”", "교체": "“멈춰.”"}])
check("원문이 두 곳과 일치하면 거절", not applied and "2곳" in rej[0][1])

# 4) 범위 밖 글자·줄바꿈 변경 0건
src = "가\n\n“많긴 하네.”\n\n‘무니 열렸다.’\n\n나"
out, applied, rej = m.apply_edits(src, [{"인용": "무니", "문제": "", "방향": ""}],
                                  [{"지적": 1, "원문": "무니", "교체": "문이"}])
check("범위 밖 글자·줄바꿈 변경 0건", out == src.replace("무니", "문이") and len(applied) == 1)

print("\n전체:", "통과" if ok else "실패")
sys.exit(0 if ok else 1)
