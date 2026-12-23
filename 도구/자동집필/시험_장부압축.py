# -*- coding: utf-8 -*-
"""고정 응답 시험: 장부 압축이 사실을 잃지 않는지. API를 부르지 않는다.
실행: .venv\\Scripts\\python.exe 시험_장부압축.py <빈 폴더 절대경로>"""
import json
import sys
from pathlib import Path

import 장부압축 as L

work = Path(sys.argv[1]) / "장부압축"
(work / "설정").mkdir(parents=True, exist_ok=True)
ok = True


def check(name, cond):
    global ok
    ok &= bool(cond)
    print(("통과 " if cond else "실패 ") + name)


def F(ep, t, body, who="주인공", st="확정"):
    return {"화": ep, "대상": t, "내용": body, "근거": "-", "아는인물": who, "상태": st}


base = [F(1, "돈", "잔고 10만 원"), F(2, "돈", "잔고 30만 원"), F(3, "비밀", "아이템화 능력", "주인공"),
        F(4, "비밀", "동료가 알게 됨(직접 봄): 아이템화 능력", "동료"), F(5, "떡밥", "편지의 발신인", "주인공", "작가미결"),
        F(6, "길", "버스로 갔다"), F(7, "상점", "주인은 존댓말", "주인공, 상점 주인"), F(8, "소문", "탑이 무너진다", "주인공", "짐작")]
facts = base + [F(n, "잡일", f"{n}화의 일") for n in range(9, 31)]
src = work / "설정" / "장부.jsonl"
raw = "\n".join(json.dumps(x, ensure_ascii=False) for x in facts) + "\n"
src.write_text(raw, encoding="utf-8")


class Fake:
    def __init__(self, replies):
        self.replies, self.prompts = iter(replies), []

    def call(self, tag, system, user, **k):
        self.prompts.append((tag, user))
        return next(self.replies)


# ---- 앱이 거르는 것
pool = {f["id"]: f for f in L.load_facts(work)}
M = lambda ids, t, b: {"합침": [{"출처": ids, "대상": t, "내용": b}], "삭제": []}
D = lambda i, why, alt="": {"합침": [], "삭제": [{"번호": i, "이유": why, "대신": alt}]}
for name, out in [("없는 번호", M(["f1", "f99"], "돈", "잔고")), ("출처에 없는 숫자", M(["f1", "f2"], "돈", "잔고 40만 원")),
                  ("아는 인물이 다른 사실끼리", M(["f1", "f7"], "돈", "잔고와 상점")), ("짐작과 확정", M(["f6", "f8"], "길", "버스, 탑 붕괴")),
                  ("출처에 없는 대상", M(["f1", "f2"], "현금", "잔고 30만 원")), ("작가미결을 지난일로", D("f5", "지난일")),
                  ("대신할 번호 없는 대체", D("f1", "대체")), ("앞 회차로 대체", D("f2", "대체", "f1"))]:
    ch, rej = L.screen(pool, out)
    check(f"거절: {name}", not ch and len(rej) == 1)
ch, _ = L.screen(pool, M(["f3", "f4"], "비밀", "아이템화 능력"))
check("'알게 됨'을 합치면 아는 인물이 더해진다", ch and L.people(ch[0]["새"]["아는인물"]) == {"주인공", "동료"})
ch, _ = L.screen(pool, M(["f1", "f2"], "돈", "2화에 잔고 30만 원"))
check("출처 회차 표기(2화에)는 허용", len(ch) == 1)
ch, rej = L.screen(pool, M(["f1", "f2"], "돈", "9화에 잔고 30만 원"))
check("거절: 출처 범위 밖의 회차 표기", not ch and len(rej) == 1)
ch, rej = L.screen(pool, {"합침": M(["f1", "f2"], "돈", "잔고 30만 원")["합침"], "삭제": D("f2", "중복", "f1")["삭제"]})
check("한 사실을 두 변경에 쓰지 못한다", len(ch) == 1 and len(rej) == 1)
ch, _ = L.screen(pool, {"합침": [], "삭제": [{"번호": "f1", "이유": "대체", "대신": "f2"}, {"번호": "f2", "이유": "지난일", "대신": ""}]})
check("대신할 사실이 사라지는 삭제는 되돌린다", {c["ids"][0] for c in L.settle(ch, set()).values()} == {"f2"})

# ---- 한 묶음 압축
fake = Fake([{"합침": [{"출처": ["f3", "f4"], "대상": "비밀", "내용": "아이템화 능력"}],
              "삭제": [{"번호": "f1", "이유": "대체", "대신": "f2"}, {"번호": "f6", "이유": "지난일", "대신": ""}]},
             {"되돌릴": [{"변경": 3, "이유": "버스가 뒤에 다시 나온다"}]}, {"합침": [], "삭제": []}])
done = L.compact_due(fake, work, 30)
st = L.load_compact(work)
ids = [e["id"] for e in st["entries"]]
check("30화까지 썼으면 20화까지만 두 묶음으로 압축", st["upto"] == 20 and len(done) == 2)
check("대체된 옛 잔고는 빠지고 새 잔고는 남는다", "f1" not in ids and "f2" in ids)
check("검증이 되돌린 삭제(버스)는 남는다", "f6" in ids)
check("모델이 언급하지 않은 사실은 전부 남는다", {"f5", "f7", "f8", "f9", "f20"} <= set(ids))
covered = {x for e in st["entries"] for x in e["출처"]}
check("원본 20개 중 빠진 것은 기록에 있는 1개뿐", {f"f{i}" for i in range(1, 21)} - covered == {"f1"})
log = [json.loads(x) for x in (work / "설정" / "장부_압축기록.jsonl").read_text(encoding="utf-8").splitlines()]
check("빠진 사실의 원래 문장이 기록에 있다", any(r["적용"] and r["원래"][0]["내용"] == "잔고 10만 원" for r in log))
check("원본 장부는 그대로", src.read_text(encoding="utf-8") == raw)
v = L.view(work)
check("집필용 장부: 최근 10화는 한 사실씩", all(f"({n}화) {n}화의 일" in v for n in range(21, 31)))
check("집필용 장부: 아는 인물·상태 표시", "(3~4화) 아이템화 능력 (아는 인물: 주인공, 동료)" in v and "작가미결" in v and "짐작" in v)
check("29화까지면 압축하지 않는다", not L.compact_due(Fake([]), work, 39))
check("장부가 없으면 빈 문자열", L.view(work / "없음") == "")

print("\n전체:", "통과" if ok else "실패")
sys.exit(0 if ok else 1)
