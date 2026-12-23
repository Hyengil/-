# -*- coding: utf-8 -*-
"""장부 압축: 집필 입력에 넣는 장부만 줄인다. 원본(설정\\장부.md, 장부.jsonl)은 읽기만 한다.

- 최근 KEEP화는 한 사실씩 그대로, 그보다 오래된 회차는 STEP화씩 묶어 대상별 현재 상태로 합친다.
- 모델은 '합칠 것'과 '뺄 것'만 낸다. 말하지 않은 사실은 그대로 남는다(빠뜨려도 잃지 않는다).
- 앱이 거르는 것: 없는 번호, 원본에 없는 숫자, 아는 인물이 다른 사실끼리 합치기, 상태(확정·짐작·작가미결) 바꾸기,
  대신할 사실이 남지 않는 삭제.
- 그다음 다른 호출이 원본과 대조해 되돌릴 변경을 고른다. 되돌린 것은 원래 사실로 남는다.
- 바뀐 것은 전부 설정\\장부_압축기록.jsonl에 원래 문장과 함께 남는다.
"""
import collections
import json
import os
import re

KEEP = 10      # 압축하지 않고 그대로 두는 최근 회차 수
STEP = 10      # 한 번에 압축하는 회차 수

COMPACT_SCHEMA = {
    "type": "object",
    "properties": {
        "합침": {"type": "array", "items": {
            "type": "object",
            "properties": {"출처": {"type": "array", "items": {"type": "string"}}, "대상": {"type": "string"},
                           "내용": {"type": "string"}},
            "required": ["출처", "대상", "내용"], "additionalProperties": False}},
        "삭제": {"type": "array", "items": {
            "type": "object",
            "properties": {"번호": {"type": "string"}, "이유": {"type": "string", "enum": ["대체", "중복", "지난일"]},
                           "대신": {"type": "string"}},
            "required": ["번호", "이유", "대신"], "additionalProperties": False}}},
    "required": ["합침", "삭제"], "additionalProperties": False}

VERIFY_SCHEMA = {
    "type": "object",
    "properties": {"되돌릴": {"type": "array", "items": {
        "type": "object",
        "properties": {"변경": {"type": "integer"}, "이유": {"type": "string"}},
        "required": ["변경", "이유"], "additionalProperties": False}}},
    "required": ["되돌릴"], "additionalProperties": False}


# ------------------------------------------------------------ 읽기·보여 주기
def load_facts(work):
    """원본 장부.jsonl. 줄 번호가 사실 번호(f1, f2, ...)다. 파일은 뒤에 붙기만 하므로 번호가 변하지 않는다."""
    p = work / "설정" / "장부.jsonl"
    if not p.exists():
        return []
    out = []
    for i, line in enumerate(p.read_text(encoding="utf-8-sig").splitlines(), 1):
        if line.strip():
            r = json.loads(line)
            out.append({"id": f"f{i}", "처음": r["화"], "끝": r["화"], "대상": r["대상"], "내용": r["내용"],
                        "아는인물": r["아는인물"], "상태": r["상태"], "출처": [f"f{i}"]})
    return out


def load_compact(work):
    p = work / "설정" / "장부_압축.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8-sig"))
    return {"upto": 0, "next": 1, "entries": []}


def people(s):
    return frozenset(w.strip() for w in re.split(r"[,·/]", s) if w.strip())


def protagonist(facts):
    """혼자 아는 사실이 가장 많은 인물. 이 인물만 아는 사실에는 '아는 인물' 표시를 생략한다."""
    c = collections.Counter(f["아는인물"].strip() for f in facts
                            if len(people(f["아는인물"])) == 1 and f["아는인물"].strip() != "독자만")
    return c.most_common(1)[0][0] if c else ""


def line(e, hero, with_id=False, with_target=True):
    ep = f"{e['처음']}화" if e["처음"] == e["끝"] else f"{e['처음']}~{e['끝']}화"
    tail = []
    if e["아는인물"].strip() != hero:
        tail.append("아는 인물: " + e["아는인물"])
    if e["상태"] != "확정":
        tail.append(e["상태"])
    return ("- " + (f"{e['id']} " if with_id else "") + (f"[{e['대상']}] " if with_target else "") + f"({ep}) {e['내용']}"
            + (f" ({' / '.join(tail)})" if tail else ""))


def view(work):
    """집필·검수·장부 호출에 넣는 장부. 근거 인용은 앱이 이미 대조했으므로 뺀다. 장부가 없으면 빈 문자열."""
    facts = load_facts(work)
    if not facts:
        return ""
    st, hero = load_compact(work), protagonist(facts)
    out = ["[읽는 법] (N화)는 그 사실이 나온 회차다. '아는 인물' 표시가 없는 사실은 "
           + (f"{hero}만 안다" if hero else "독자만 안다") + ". 상태 표시가 없으면 확정이다. "
           "같은 대상에 서로 다른 값이 있으면 뒤 회차가 지금 상태다."]
    if st["entries"]:
        out.append(f"\n# 1~{st['upto']}화 정리 (대상별)")
        groups = {}
        for e in st["entries"]:
            groups.setdefault(e["대상"], []).append(e)
        for target, es in groups.items():
            out.append(f"\n## {target}")
            out += [line(e, hero, with_target=False) for e in sorted(es, key=lambda e: (e["끝"], e["처음"]))]
    recent = [f for f in facts if f["끝"] > st["upto"]]
    if recent:
        out.append("\n# 최근 회차 (한 사실씩)")
        out += [line(f, hero) for f in recent]
    return "\n".join(out)


# ------------------------------------------------------------ 거르기
def numbers(s):
    return {x.replace(",", "").rstrip(".") for x in re.findall(r"\d[\d,.]*", s)}


def strange_numbers(text, src):
    """출처에 없는 숫자. '4화에'처럼 출처가 나온 회차 범위 안의 회차 표기와 대상 이름 속 숫자는 괜찮다."""
    lo, hi = min(s["처음"] for s in src), max(s["끝"] for s in src)
    text = re.sub(r"(\d+)화", lambda m: "" if lo <= int(m.group(1)) <= hi else m.group(0), text)
    return numbers(text) - set().union(*(numbers(s["대상"] + " " + s["내용"]) for s in src))


def screen(pool, out):
    """모델 답에서 앱 규칙을 지킨 것만 남긴다. (변경 목록, 거절 목록). 거절되면 원래 사실이 그대로 남는다."""
    changes, rejected, used = [], [], set()
    for m in out.get("합침", []):
        ids = list(dict.fromkeys(m["출처"]))
        src = [pool[i] for i in ids if i in pool]
        why = ""
        learned = [s for s in src if "알게 됨" in s["내용"]]
        base = [s for s in src if "알게 됨" not in s["내용"]]
        main = base or learned
        if len(src) != len(ids):
            why = "없는 번호"
        elif len(ids) < 2 and not (src and len(m["내용"]) < len(src[0]["내용"])):
            why = "합칠 것이 둘이 안 되고 줄지도 않았다"
        elif used & set(ids):
            why = "이미 다른 변경에 쓴 번호"
        elif not m["내용"].strip():
            why = "내용이 비었다"
        elif m["대상"] not in {s["대상"] for s in src}:
            why = "대상 이름이 출처에 없다"
        elif len({s["상태"] for s in main}) > 1:
            why = "상태가 다른 사실끼리 합쳤다"
        elif len({people(s["아는인물"]) for s in main}) > 1:
            why = "아는 인물이 다른 사실끼리 합쳤다"
        elif base and learned and len(base) > 1:
            why = "'알게 됨'은 사실 하나에만 합칠 수 있다"
        elif strange_numbers(m["내용"], src):
            why = "출처에 없는 숫자"
        if why:
            rejected.append({"변경": m, "이유": why})
            continue
        who = main[0]["아는인물"]
        if base and learned:                   # 새로 안 인물을 더한다. 독자만 알던 사실이면 그 표시는 뺀다
            names = [] if who.strip() == "독자만" else [who]
            for s in learned:
                if not any(people(s["아는인물"]) <= people(x) for x in names):
                    names.append(s["아는인물"])
            who = ", ".join(dict.fromkeys(w.strip() for x in names for w in x.split(",") if w.strip()))
        used |= set(ids)
        changes.append({"종류": "합침", "ids": ids, "새": {
            "처음": min(s["처음"] for s in src), "끝": max(s["끝"] for s in src), "대상": m["대상"],
            "내용": m["내용"].strip(), "아는인물": who, "상태": main[0]["상태"],
            "출처": [x for s in src for x in s["출처"]]}})
    for d in out.get("삭제", []):
        i, why = d["번호"], ""
        if i not in pool:
            why = "없는 번호"
        elif i in used:
            why = "이미 다른 변경에 쓴 번호"
        elif d["이유"] == "지난일" and pool[i]["상태"] == "작가미결":
            why = "작가미결은 지난일로 뺄 수 없다"
        elif d["이유"] != "지난일" and (d["대신"] not in pool or d["대신"] == i):
            why = "대신할 사실의 번호가 없다"
        elif d["이유"] != "지난일" and pool[d["대신"]]["끝"] < pool[i]["끝"] and d["이유"] == "대체":
            why = "더 앞 회차의 사실로 대체했다"
        if why:
            rejected.append({"변경": d, "이유": why})
            continue
        used.add(i)
        changes.append({"종류": "삭제", "ids": [i], "이유": d["이유"], "대신": d["대신"] if d["이유"] != "지난일" else ""})
    return changes, rejected


def settle(changes, dropped):
    """되돌릴 변경(dropped: 1부터 센 번호)을 뺀다. 대신할 사실이 끝내 남지 않는 삭제도 함께 되돌린다."""
    live = {k: c for k, c in enumerate(changes, 1) if k not in dropped}
    while True:
        gone = {c["ids"][0]: c for c in live.values() if c["종류"] == "삭제"}

        def survives(i):
            seen = set()
            while i in gone:
                if i in seen or not gone[i]["대신"]:
                    return False
                seen.add(i)
                i = gone[i]["대신"]
            return True
        lost = [k for k, c in live.items() if c["종류"] == "삭제" and c["대신"] and not survives(c["대신"])]
        if not lost:
            return live
        del live[lost[0]]


# ------------------------------------------------------------ 압축 한 묶음
RULES = """아래는 연재 소설의 장부다. 앞으로 200화 넘게 이어 쓰는 동안 집필자가 매 화 이것을 읽는다. 뒤 회차가 모순되지 않게 쓰는 데
필요한 사실은 모두 남기면서 분량을 줄여라. '합침'과 '삭제'만 낸다. 아무 말도 하지 않은 사실은 그대로 남으니, 손댈 필요가 없으면 내지 않는다.

[합침] 같은 대상의 사실 둘 이상을 짧은 한 항목으로 합친다.
- 지금 상태를 앞에 쓰고, 뒤에 필요한 경과만 짧게 붙인다. 물건·돈·탄약의 변동은 마지막 값과 중요한 전환점만 남긴다.
- 아는 인물이 똑같은 사실끼리만, 상태(확정/짐작/작가미결)가 같은 사실끼리만 합친다. 앱이 어기면 거절한다.
  '○○가 알게 됨' 항목은 그 사실 하나와 합치면 아는 인물에 앱이 자동으로 더한다.
- 출처에 없는 숫자를 쓰지 않는다(더하거나 빼서 새 숫자를 만들지 않는다). '4화에'처럼 출처의 회차를 적는 것은 된다. 대상은 출처에 있는 이름을 그대로 쓴다.
- 서로 관계없는 사실을 길게 이어 붙이지 않는다. 한 항목은 한 주제, 150자 안쪽으로 한다.
- 긴 사실 하나를 짧게 줄이는 것도 출처 한 개로 낼 수 있다.

[삭제]
- 대체: 뒤 회차의 값으로 바뀌어 더는 유효하지 않은 것. '대신'에 새 값이 있는 번호.
- 중복: 다른 항목이 같은 내용을 담은 것. '대신'에 그 번호.
- 지난일: 그 장면에서 끝났고 뒤에 다시 쓰일 일이 없는 잔일(그날의 이동 경로, 한 번 쏜 발수, 지나간 단역의 동작). '대신'은 빈 문자열.

[반드시 남길 것] 인물의 이름·관계·소속·말투·외모·부상, 누가 비밀을 알고 모르는지, 능력의 규칙·한도·비용, 가진 물건과 지금 수량·상태,
돈의 지금 잔액과 빚, 약속·계약·기한, 장소의 특징, 탑의 층별 몬스터와 첫 기록, 세계의 규칙·제도·가격, 이미 쓴 농담·별명·버릇,
아직 안 풀린 떡밥과 '작가미결'. 헷갈리면 남긴다."""

VERIFY = """너는 연재 장부의 대조 담당이다. 다른 담당이 장부를 줄이며 낸 변경 목록을 원래 사실과 하나씩 대조해, 되돌려야 할 변경의 번호만 낸다.
되돌릴 것:
- 원래 사실에 있던 중요한 정보(이름·관계·말투·부상, 비밀을 아는 사람, 능력의 규칙·한도, 지금 가진 물건·수량·돈, 약속·기한, 장소 특징,
  층별 몬스터·기록, 세계 규칙·가격, 별명·버릇, 안 풀린 떡밥)가 새 내용에서 빠졌고 다른 항목에도 없다
- 뜻이 달라졌다(원인과 결과, 사람, 시점, 앞뒤 순서가 바뀜. 짐작이 사실처럼 됨. 옛 값이 지금 값처럼 됨)
- 뒤 회차에 다시 쓰일 만한 것을 '지난일'로 뺐다. 앞으로의 아크 목록에 나오는 사람·물건·장소면 되돌린다
- '대체'·'중복'이라는데 대신할 사실이 실제로는 그 내용을 담거나 바꾸지 않는다
표현만 짧아졌거나 그 장면에서 끝난 잔일이 빠진 것은 되돌리지 않는다."""


def compact_step(c, work, upto, effort="medium"):
    """장부_압축.json이 다룬 다음 회차부터 upto화까지를 압축해 저장한다. 결과 요약을 돌려준다."""
    facts, st = load_facts(work), load_compact(work)
    hero = protagonist(facts)
    new = [f for f in facts if st["upto"] < f["끝"] <= upto]
    entries = st["entries"]
    pool = {e["id"]: e for e in entries + new}
    arcs_p = work / "설계" / "아크목록.md"
    arcs = arcs_p.read_text(encoding="utf-8-sig") if arcs_p.exists() else "(없음)"
    note = f"번호 뒤 괄호는 나온 회차. '아는 인물' 표시가 없으면 {hero or '독자'}만 안다. 상태 표시가 없으면 확정이다."
    old_txt = "\n".join(line(e, hero, True) for e in entries) or "(없음)"
    new_txt = "\n".join(line(f, hero, True) for f in new)
    plan = "\n\n===== 앞으로의 아크 목록(떡밥 판단용) =====\n" + arcs
    out = c.call(f"compact{upto}화", [(RULES + plan, True)],
                 f"{note}\n\n===== 이미 정리한 항목 =====\n{old_txt}\n\n===== 새로 정리할 {st['upto'] + 1}~{upto}화 사실 =====\n"
                 f"{new_txt}\n\n새 사실을 정리하고, 새 사실 때문에 낡은 '이미 정리한 항목'도 합치거나 뺀다. "
                 "이미 정리한 항목 가운데 새 사실과 상관없는 것은 건드리지 않는다.",
                 effort=effort, max_tokens=64000, schema=COMPACT_SCHEMA)
    changes, rejected = screen(pool, out)
    back = {}
    if changes:
        listed = []
        for k, ch in enumerate(changes, 1):
            src = "\n".join("   원래 " + line(pool[i], hero, True) for i in ch["ids"])
            if ch["종류"] == "합침":
                listed.append(f"{k}. 합침\n{src}\n   새 내용 " + line(dict(ch["새"], id=""), hero))
            else:
                alt = f" → 대신 {line(pool[ch['대신']], hero, True)}" if ch["대신"] else ""
                listed.append(f"{k}. 삭제({ch['이유']})\n{src}{alt}")
        touched = {i for ch in changes for i in ch["ids"]}
        rest = "\n".join(line(e, hero, True) for i, e in pool.items() if i not in touched) or "(없음)"
        ver = c.call(f"compact-check{upto}화", [(VERIFY + plan, True)],
                     f"{note}\n\n===== 손대지 않고 남는 항목 =====\n{rest}\n\n===== 변경 목록 =====\n" + "\n".join(listed),
                     effort=effort, max_tokens=32000, schema=VERIFY_SCHEMA)
        back = {x["변경"]: x["이유"] for x in ver.get("되돌릴", []) if 1 <= x["변경"] <= len(changes)}
    live = settle(changes, set(back))
    removed = {i for ch in live.values() for i in ch["ids"]}
    result = [e for i, e in pool.items() if i not in removed]
    nxt = st["next"]
    for ch in live.values():
        if ch["종류"] == "합침":
            result.append(dict(ch["새"], id=f"c{nxt}"))
            nxt += 1
    with (work / "설정" / "장부_압축기록.jsonl").open("a", encoding="utf-8") as fp:
        for k, ch in enumerate(changes, 1):
            fp.write(json.dumps({"upto": upto, "적용": k in live, "되돌린이유": back.get(k, "" if k in live else "대신할 사실이 남지 않음"),
                                 "종류": ch["종류"], "이유": ch.get("이유", ""), "대신": ch.get("대신", ""),
                                 "원래": [{x: pool[i][x] for x in ("id", "끝", "대상", "내용", "아는인물", "상태")} for i in ch["ids"]],
                                 "새": ch.get("새")}, ensure_ascii=False) + "\n")
        for r in rejected:
            fp.write(json.dumps({"upto": upto, "적용": False, "앱거절": r["이유"], "변경": r["변경"]}, ensure_ascii=False) + "\n")
    p = work / "설정" / "장부_압축.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"upto": upto, "next": nxt, "entries": result}, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, p)
    return {"upto": upto, "전": len(pool), "후": len(result), "적용": len(live), "되돌림": len(changes) - len(live),
            "앱거절": len(rejected)}


def compact_due(c, work, written):
    """written화까지 끝난 시점에 압축할 묶음이 쌓였으면 압축한다. 최근 KEEP화는 늘 그대로 둔다."""
    done = []
    while written - load_compact(work)["upto"] >= KEEP + STEP:
        r = compact_step(c, work, load_compact(work)["upto"] + STEP)
        print(f"  장부 압축 ~{r['upto']}화: 항목 {r['전']} → {r['후']} (적용 {r['적용']}, 되돌림 {r['되돌림']}, "
              f"앱 거절 {r['앱거절']})", flush=True)
        done.append(r)
    return done
