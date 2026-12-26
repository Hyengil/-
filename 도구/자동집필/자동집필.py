# -*- coding: utf-8 -*-
"""장편 웹소설 자동 생성 파이프라인 (Claude API).

순서: plan(기획 1~7단계) -> arcs(아크별 전 회차표) -> write(1화부터 끝까지).
단계가 끝날 때마다 '보고\\단계끝_보고.md'에 문제·결정 필요 항목만 모은다.
작가가 '피드백.md'를 쓰면 feedback 명령으로 기획 파일에 반영한다.

키: 이 폴더의 .env 파일에 ANTHROPIC_API_KEY=... 한 줄(작가가 직접 만든다).
     전역 환경변수로 두지 않는다(Claude Code가 그 키로 과금을 바꿀 수 있어서).

예:
  python 자동집필.py plan  --work 무기고 --theme "주제 문장" --budget 30
  python 자동집필.py arcs  --work 무기고 --episodes 220 --budget 30
  python 자동집필.py write --work 무기고 --to 12 --budget 30
  python 자동집필.py all   --work 무기고 --theme "..." --episodes 220 --budget 300
  (--dry-run 을 붙이면 API를 부르지 않고 흐름만 시험한다)
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import 장부압축

HERE = Path(__file__).resolve().parent
SYS_DIR = HERE.parent.parent                      # 집필시스템
HOME = Path(os.path.expanduser("~"))
MODEL = "claude-opus-5-6"
WRITE_MODEL = "claude-opus-5-6"    # 회차 초안·수정에 쓰는 모델. 장부·기획은 MODEL
REVIEW_MODEL = "claude-fable-5-2"  # 회차 냉정 검수(Claude 쪽)만 이 모델로. GPT 교차검수는 따로 돈다
WRITE_EFFORT = "medium"            # 초안·수정 강도. high는 한 화에 생각을 7만 토큰쯤 써서 구독 한도가 빨리 닳는다
# 집필 프롬프트를 바꿀 때마다 올린다. 초고검사.jsonl에 같이 적혀, 판별로 초고 품질을 비교할 수 있다.
PROMPT_VERSION = "2026-12-09d 지적추적+장부대조+대사길이"
# 1M 토큰당 달러 (claude-api 스킬 가격표, 2026-11-03 기준). 캐시 쓰기 5분 = 입력의 1.25배.
PRICE = {"in": 4.00, "out": 20.00, "cache_read": 0.20, "cache_write": 5.00}

PLAN_STAGES = [
    (1, "1_주제", "주제 읽기"),
    (2, "2_메인설정", "메인 설정"),
    (3, "3_파생설정", "파생 설정"),
    (4, "4_줄기", "큰 줄기"),
    (5, "5_장치", "핵심 장치"),
    (6, "6_인물", "인물"),
    (7, "7_연대기", "연대기"),
]


class BudgetExceeded(Exception):
    pass


class Stopped(Exception):
    pass


# ----------------------------------------------------------------- 파일 도구
def read(p):
    p = Path(p)
    return p.read_text(encoding="utf-8-sig") if p.exists() else ""


def write(p, text):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text.rstrip() + "\n", encoding="utf-8")


def strip_frontmatter(t):
    return re.sub(r"\A---\n.*?\n---\n", "", t, flags=re.S)


def load_env(name):
    env = HERE / ".env"
    if not env.exists():
        return None
    for line in read(env).splitlines():
        if line.strip().startswith(name + "="):
            v = line.split("=", 1)[1].strip().strip('"').strip("'")
            return v or None
    return None


def load_key():
    return load_env("ANTHROPIC_API_KEY")


# ----------------------------------------------------------------- 모델 호출
def find_claude_cli():
    """Claude Code 명령줄 도구 위치. CLAUDE_CLI 환경변수(시험용)가 있으면 그것을 쓴다."""
    import shutil
    if os.environ.get("CLAUDE_CLI"):
        return os.environ["CLAUDE_CLI"].split("|")
    for cand in (shutil.which("claude"), str(HOME / ".local" / "bin" / "claude.exe")):
        if cand and Path(cand).exists():
            return [cand]
    return None


def find_codex_cli():
    """Codex 명령줄(ChatGPT 구독) 위치. CODEX_CLI 환경변수(시험용, '|'로 나눔)가 있으면 그것을 쓴다."""
    import shutil
    if os.environ.get("CODEX_CLI"):
        return os.environ["CODEX_CLI"].split("|")
    for name in ("codex.cmd", "codex"):
        cand = shutil.which(name)
        if cand and not cand.lower().endswith(".ps1"):
            return [cand]
    # 분리 실행(WMI)에서는 사용자 PATH가 빠질 수 있어 npm 기본 위치도 본다
    for base in (os.environ.get("APPDATA"), os.path.expanduser(r"~\AppData\Roaming")):
        if base:
            cand = os.path.join(base, "npm", "codex.cmd")
            if os.path.isfile(cand):
                return [cand]
    return None


# 구독 한도·로그인 문제를 알아보는 말(문서에 정확한 문구가 없어 넓게 잡는다)
CC_LIMIT = re.compile(r"usage limit|rate limit|limit reached|hit your limit|limit.*reset|resets? (at|in)|한도", re.I)
CC_AUTH = re.compile(r"not logged in|please run /login|/login|login expired|time limit|invalid api key|authentication|"
                     r"unauthori[sz]ed|credit balance", re.I)


class Caller:
    def __init__(self, work_dir, budget, dry_run=False, engine="api"):
        self.work = work_dir
        self.budget = budget
        self.dry = dry_run
        self.engine = engine
        self.log_path = work_dir / "_자동" / "비용.jsonl"
        self.spent = self._spent_so_far()
        if engine == "claude-code" and not dry_run:
            self.cli = find_claude_cli()
            if not self.cli:
                sys.exit("Claude Code 명령줄 도구가 없습니다. 사용법.md의 '구독으로 돌리기' 설치 단계를 먼저 해 주세요.")
        elif not dry_run:
            import anthropic
            key = load_key()
            if not key:
                sys.exit("키가 없습니다: 도구\\자동집필\\.env 에 ANTHROPIC_API_KEY=... 한 줄을 직접 넣어 주세요.")
            self.client = anthropic.Anthropic(api_key=key, max_retries=4)
        # GPT 교차검수(선택): 키와 모델이 있으면 검수 단계마다 같이 돈다
        self.gpt_model = load_env("OPENAI_MODEL")
        self.gpt = None
        if load_env("OPENAI_API_KEY") and self.gpt_model:
            if dry_run:
                self.gpt = "dry"
            else:
                import openai
                self.gpt = openai.OpenAI(api_key=load_env("OPENAI_API_KEY"), max_retries=4)
        elif dry_run and os.environ.get("MOCK_GPT"):
            self.gpt, self.gpt_model = "dry", "mock-gpt"
        # GPT_ENGINE=codex 이면 처음부터 ChatGPT 구독(Codex 명령줄)으로. api(기본)면 크레딧이 떨어질 때 Codex로 넘어간다.
        self.codex = None if dry_run else find_codex_cli()
        self._codex_until = 0.0
        if not dry_run and (load_env("GPT_ENGINE") or "").lower() == "codex" and self.gpt_model:
            if self.codex:
                self.gpt = "codex"
            else:
                print("  GPT_ENGINE=codex 인데 Codex 명령줄이 없습니다. GPT 검사는 빠집니다.", flush=True)
        # GPT 단가(1M 토큰당 달러). .env의 OPENAI_PRICE_IN / OPENAI_PRICE_OUT, 없으면 0으로 두고 토큰만 기록
        self.gpt_price = (float(load_env("OPENAI_PRICE_IN") or 0), float(load_env("OPENAI_PRICE_OUT") or 0),
                          float(load_env("OPENAI_PRICE_CACHED") or load_env("OPENAI_PRICE_IN") or 0))
        # 프롬프트 전문 덤프(모의 실행 전용): PROMPT_DUMP=<파일> 이면 실제로 보낼 프롬프트를 그대로 적는다
        self.dump = os.environ.get("PROMPT_DUMP") if dry_run else None
        self._dump_blocks, self._dump_tags = {}, set()

    def _dump(self, model, tag, effort, max_tokens, schema, system_blocks, user_parts):
        if not self.dump:
            return
        kind = re.sub(r"\d+", "N", tag)                # 같은 종류 호출은 첫 번째만
        if kind in self._dump_tags:
            return
        self._dump_tags.add(kind)
        out = [f"\n\n---\n\n## 호출: `{kind}`\n",
               f"- 모델: {model} / effort: {effort} / max_tokens: {max_tokens} / "
               f"출력 형식: {'JSON 스키마' if schema else '자유 텍스트'}\n"]
        for i, (text, cache) in enumerate(system_blocks, 1):
            key = hash(text)
            if key in self._dump_blocks:
                out.append(f"\n### 시스템 블록 {i}{' (캐시)' if cache else ''}: 「{self._dump_blocks[key]}」와 같음\n")
                continue
            label = f"{kind} 시스템 {i}"
            self._dump_blocks[key] = label
            out.append(f"\n### 시스템 블록 {i}{' (캐시)' if cache else ''} 「{label}」\n\n````text\n{text}\n````\n")
        for name, text in user_parts:
            out.append(f"\n### {name}\n\n````text\n{text}\n````\n")
        if schema:
            out.append(f"\n### 출력 스키마\n\n```json\n{json.dumps(schema, ensure_ascii=False, indent=1)}\n```\n")
        with open(self.dump, "a", encoding="utf-8") as f:
            f.write("".join(out))

    def gpt_call(self, tag, system_text, user_text, schema=None, effort="medium"):
        """GPT 한 번 부르기. 키가 없으면 None."""
        if not self.gpt:
            return None
        if self.budget is not None and self.spent >= self.budget:
            raise BudgetExceeded(f"예산 {self.budget}달러에 닿았습니다(지금까지 {self.spent:.2f}달러).")
        if self.gpt == "codex":
            return self._codex_call(tag, system_text, user_text, schema, effort)
        if self.gpt == "dry":
            self._dump(self.gpt_model + " (GPT)", "GPT-" + tag, effort, 32000, schema,
                       [(system_text, False)], [("사용자 입력", user_text)])
            out = Caller._fake(tag, schema)
            uin, uout = 1000, 500
        else:
            k = load_env("OPENAI_API_KEY")      # 돌아가는 중에 작가가 .env의 키를 바꾸면 다음 호출부터 새 키로
            if k and k != getattr(self, "_gpt_key", None):
                import openai
                self.gpt = openai.OpenAI(api_key=k, max_retries=4)
                self._gpt_key = k
            kw = {"model": self.gpt_model, "instructions": system_text, "input": user_text,
                  "max_output_tokens": 32000}
            if self.gpt_model.startswith(("gpt-5", "gpt-6", "o")):
                kw["reasoning"] = {"effort": effort}
            if schema:
                kw["text"] = {"format": {"type": "json_schema", "name": "result", "schema": schema, "strict": True}}
            try:
                r = self.gpt.responses.create(**kw)
            except Exception as e:      # GPT가 실패해도 Claude 검수로 계속 간다. 실패는 보고에 남긴다
                low = str(e).lower()
                if "insufficient_quota" in low or "quota" in low or "billing" in low:
                    if self.codex:      # 크레딧 소진: ChatGPT 구독(Codex)으로 넘어간다
                        self.gpt = "codex"
                        msg = f"GPT 크레딧이 떨어져 {tag}부터 ChatGPT 구독(Codex)으로 검수합니다."
                        print("  " + msg, flush=True)
                        report(self.work, "GPT 교차검수", msg)
                        return self._codex_call(tag, system_text, user_text, schema, effort)
                    self.gpt = None     # Codex도 없으면 이후로는 Claude만 검수
                    msg = f"GPT 크레딧이 떨어져 {tag}부터 Claude만 검수합니다."
                else:
                    msg = f"GPT-{tag} 실패: {type(e).__name__}: {str(e)[:300]}"
                print("  " + msg, flush=True)
                report(self.work, "GPT 교차검수", msg)
                return None
            out = r.output_text
            uin, uout = r.usage.input_tokens or 0, r.usage.output_tokens or 0
            det = getattr(r.usage, "input_tokens_details", None)
            ucached = (getattr(det, "cached_tokens", 0) or 0) if det else 0
        if self.gpt == "dry":
            ucached = 0
        usd = ((uin - ucached) * self.gpt_price[0] + ucached * self.gpt_price[2] + uout * self.gpt_price[1]) / 1e6
        self.spent += usd
        rec = {"t": datetime.datetime.now().isoformat(timespec="seconds"), "tag": "GPT-" + tag,
               "model": self.gpt_model, "usd": round(usd, 4), "total": round(self.spent, 4),
               "input_tokens": uin, "output_tokens": uout}
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(f"  [GPT-{tag}] {usd:.3f}$ (누적 {self.spent:.2f}$)", flush=True)
        if schema:
            try:
                return json.loads(out)
            except Exception:
                return None
        return out

    def _codex_call(self, tag, system_text, user_text, schema, effort):
        """ChatGPT 구독(Codex 명령줄)으로 GPT 검사 한 번. 한도에 걸리면 기다리지 않고 이번 검사만 빼고,
        초기화 시각까지는 GPT 검사를 건너뛴다(Claude 쪽 진행을 막지 않으려고)."""
        now = time.time()
        if now < self._codex_until:
            return None
        cdir = self.work / "_자동" / "cc_빈폴더"
        cdir.mkdir(parents=True, exist_ok=True)
        outf = self.work / "_자동" / "cx_답.txt"
        if outf.exists():
            outf.unlink()
        args = list(self.codex) + ["exec", "-", "-m", self.gpt_model, "-c", f"model_reasoning_effort={effort}",
                                   "-c", 'approval_policy="never"', "-s", "read-only", "--skip-git-repo-check",
                                   "--ephemeral", "--ignore-rules", "-C", str(cdir), "-o", str(outf), "--json"]
        if schema:
            sf = self.work / "_자동" / "cx_스키마.json"
            sf.write_text(json.dumps(schema, ensure_ascii=False), encoding="utf-8")
            args += ["--output-schema", str(sf)]
        prompt = ("[지시] 파일을 읽거나 명령을 실행하지 말고, 아래 내용만 보고 바로 답하라.\n\n"
                  + system_text + "\n\n[입력]\n" + user_text)
        env = {k: v for k, v in os.environ.items() if k not in ("OPENAI_API_KEY", "CODEX_API_KEY")}
        # codex.cmd 옆 폴더와 node 폴더를 PATH 앞에 둔다(분리 실행에서 PATH가 짧을 때 대비)
        extra = [os.path.dirname(self.codex[0])] + [d for d in (r"C:\Program Files\nodejs",) if os.path.isdir(d)]
        env["PATH"] = os.pathsep.join(extra + [env.get("PATH", "")])
        try:
            p = subprocess.run(args, input=prompt.encode("utf-8"), capture_output=True, timeout=3600, env=env)
        except subprocess.TimeoutExpired:
            msg = f"GPT-{tag}(구독) 시간 초과로 이번 검사는 뺍니다."
            print("  " + msg, flush=True)
            report(self.work, "GPT 교차검수", msg)
            return None
        text = (p.stdout or b"").decode("utf-8", "replace") + "\n" + (p.stderr or b"").decode("utf-8", "replace")
        usage, err = {}, ""
        for line in text.splitlines():
            try:
                ev = json.loads(line)
            except Exception:
                continue
            if ev.get("type") == "turn.completed":
                usage = ev.get("usage") or {}
            elif ev.get("type") in ("error", "turn.failed"):
                err = ev.get("message") or (ev.get("error") or {}).get("message", "") or err
        out = outf.read_text(encoding="utf-8") if outf.exists() else ""
        if not out.strip():
            err = err or text.strip()[-300:]
            if re.search(r"usage limit|rate limit|try again", err, re.I):
                wait = 30 * 60
                m_ = re.search(r"try again at (\d{1,2}):(\d{2})\s*([AP]M)?", err, re.I)
                if m_:
                    h, mi = int(m_.group(1)), int(m_.group(2))
                    if m_.group(3):
                        h = h % 12 + (12 if m_.group(3).upper() == "PM" else 0)
                    t = datetime.datetime.now().replace(hour=h, minute=mi, second=0, microsecond=0)
                    if t < datetime.datetime.now():
                        t += datetime.timedelta(days=1)
                    wait = (t - datetime.datetime.now()).total_seconds() + 120
                self._codex_until = now + min(wait, 7 * 24 * 3600)
                until = datetime.datetime.fromtimestamp(self._codex_until).strftime("%m-%d %H:%M")
                msg = f"ChatGPT 구독 한도: {until}까지 GPT 검사를 빼고 Claude만 검사합니다."
            elif re.search(r"log ?in|auth|unauthori[sz]ed|401", err, re.I):
                self.gpt = None
                msg = "ChatGPT 구독(Codex) 로그인이 풀려 GPT 검사를 뺍니다. 명령창에서 codex login 후 다시 실행하세요."
            else:
                msg = f"GPT-{tag}(구독) 실패: {err[:300]}"
            print("  " + msg, flush=True)
            report(self.work, "GPT 교차검수", msg)
            return None
        rec = {"t": datetime.datetime.now().isoformat(timespec="seconds"), "tag": "GPT-" + tag,
               "model": self.gpt_model, "engine": "codex", "usd": 0, "total": round(self.spent, 4),
               "input_tokens": usage.get("input_tokens", 0), "cached_input_tokens": usage.get("cached_input_tokens", 0),
               "output_tokens": usage.get("output_tokens", 0)}
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(f"  [GPT-{tag}] 구독(Codex)", flush=True)
        if schema:
            try:
                return self._json_from(out)
            except Exception:
                return None
        return out

    def cross_critique(self, tag, system_blocks, prompt, effort="high"):
        """Claude와 GPT가 각각 문제를 찾고 합친다. 둘 다 '문제 없음'이면 '문제 없음'."""
        a = self.call(tag, system_blocks, prompt, effort=effort).strip()
        b = self.gpt_call(tag, "\n\n".join(t for t, _ in system_blocks), prompt)
        b = (b or "").strip()
        parts = []
        if a and a != "문제 없음":
            parts.append("[Claude 검사]\n" + a)
        if b and b != "문제 없음":
            parts.append("[GPT 검사]\n" + b)
        return "\n\n".join(parts) if parts else "문제 없음"

    def _spent_so_far(self):
        total = 0.0
        if self.log_path.exists():
            for line in self.log_path.read_text(encoding="utf-8").splitlines():
                try:
                    total += json.loads(line)["usd"]
                except Exception:
                    pass
        return total

    def call(self, tag, system_blocks, user_text, effort="high", max_tokens=128000, schema=None, model=None):
        model = model or MODEL
        """system_blocks: [(text, cache)] 순서대로. cache=True인 블록 끝에 캐시 지점을 둔다.
        user_text: 문자열, 또는 (캐시할 앞부분, 지시) 튜플."""
        if isinstance(user_text, tuple):
            ctx, instr = user_text
            content = [{"type": "text", "text": ctx, "cache_control": {"type": "ephemeral"}},
                       {"type": "text", "text": instr}]
            user_text = ctx + "\n\n" + instr      # 모의 실행용
        else:
            content = user_text
        if self.budget is not None and self.spent >= self.budget:
            raise BudgetExceeded(f"예산 {self.budget}달러에 닿았습니다(지금까지 {self.spent:.2f}달러).")
        system = []
        for text, cache in system_blocks:
            block = {"type": "text", "text": text}
            if cache:
                block["cache_control"] = {"type": "ephemeral"}
            system.append(block)
        output_config = {"effort": effort}
        if schema:
            output_config["format"] = {"type": "json_schema", "schema": schema}

        if self.dry:
            if isinstance(content, list):
                parts = [("사용자 입력 1 (캐시: 회차 맥락)", content[0]["text"]), ("사용자 입력 2 (지시)", content[1]["text"])]
            else:
                parts = [("사용자 입력", content)]
            self._dump(model, tag, effort, max_tokens, schema, system_blocks, parts)
            text = self._fake(tag, schema)
            usage = {"input_tokens": 1000, "output_tokens": 500,
                     "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
            stop = "end_turn"
        elif self.engine == "claude-code":
            return self._cc_call(tag, system_blocks, content, effort, max_tokens, schema, model)
        else:
            import anthropic
            try:
                with self.client.beta.messages.stream(
                    model=model,
                    max_tokens=max_tokens,
                    system=system,
                    messages=[{"role": "user", "content": content}],
                    output_config=output_config,
                    betas=["server-side-fallback-2026-07-01"],
                    fallbacks="default",
                ) as stream:
                    msg = stream.get_final_message()
            except anthropic.APIStatusError as e:
                low = str(e).lower()
                if "credit" in low or "billing" in low:
                    raise Stopped(f"{tag}: Claude 크레딧이 떨어졌습니다. 충전 후 같은 명령으로 이어 하면 됩니다.")
                raise Stopped(f"{tag}: Claude API 오류 {e.status_code}: {str(e)[:300]}")
            except anthropic.APIConnectionError as e:
                raise Stopped(f"{tag}: 네트워크 오류로 멈춤(재시도 후). 같은 명령으로 이어 하면 됩니다: {e}")
            stop = msg.stop_reason
            text = "".join(b.text for b in msg.content if b.type == "text")
            u = msg.usage
            usage = {"input_tokens": u.input_tokens or 0, "output_tokens": u.output_tokens or 0,
                     "cache_read_input_tokens": getattr(u, "cache_read_input_tokens", 0) or 0,
                     "cache_creation_input_tokens": getattr(u, "cache_creation_input_tokens", 0) or 0}
        usd = (usage["input_tokens"] * PRICE["in"] + usage["output_tokens"] * PRICE["out"]
               + usage["cache_read_input_tokens"] * PRICE["cache_read"]
               + usage["cache_creation_input_tokens"] * PRICE["cache_write"]) / 1e6
        self.spent += usd
        rec = {"t": datetime.datetime.now().isoformat(timespec="seconds"), "tag": tag, "stop": stop,
               "usd": round(usd, 4), "total": round(self.spent, 4), **usage}
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(f"  [{tag}] {usd:.3f}$ (누적 {self.spent:.2f}$) stop={stop}", flush=True)
        if stop == "refusal":
            raise Stopped(f"{tag}: 모델이 거절했습니다(대체 모델 포함). 비용.jsonl과 해당 단계 입력을 확인하세요.")
        if stop == "max_tokens":
            raise Stopped(f"{tag}: 출력이 max_tokens에서 잘렸습니다.")
        if schema:
            return json.loads(text)
        return text

    # ------------------------------------------------- 구독(Claude Code 명령줄)으로 부르기
    def _cc_run(self, sys_file, prompt, effort, max_tokens, model=None):
        """claude -p 한 번. (결과 객체, 원문 출력). 한도면 초기화까지 기다렸다 다시, 로그인 문제면 멈춤."""
        cwd = self.work / "_자동" / "cc_빈폴더"      # 프로젝트 CLAUDE.md·기억을 읽지 않게 빈 폴더에서 돈다
        cwd.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ)
        for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT"):
            env.pop(k, None)                       # API 키가 보이면 구독 대신 API로 청구된다
        env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = str(max_tokens)
        args = self.cli + ["-p", "표준 입력으로 받은 글이 이번 작업 지시 전부다. 그대로 수행하고 결과만 출력한다. "
                                 "파일을 읽거나 도구를 쓰지 않는다.",
                           "--output-format", "json", "--model", model or MODEL, "--effort", effort,
                           "--disallowedTools", "*", "--max-turns", "3", "--no-session-persistence",
                           self._sys_flag, str(sys_file)]
        waited = 0
        while True:
            r = subprocess.run(args, input=prompt.encode("utf-8"), capture_output=True, cwd=str(cwd), env=env,
                               timeout=3 * 3600)
            out = (r.stdout or b"").decode("utf-8", errors="replace").strip()
            err = (r.stderr or b"").decode("utf-8", errors="replace").strip()
            if r.returncode != 0 and self._sys_flag == "--system-prompt-file" and re.search(
                    r"unknown option|unrecognized|system-prompt-file", err, re.I):
                self._sys_flag = "--append-system-prompt-file"   # 대체 옵션으로 한 번 더
                args[-2] = self._sys_flag
                continue
            try:
                obj = json.loads(out[out.find("{"):]) if "{" in out else {}
            except Exception:
                obj = {}
            msg = (obj.get("result") if isinstance(obj.get("result"), str) else "") + "\n" + err + "\n" + out[-500:]
            failed = r.returncode != 0 or obj.get("is_error") or not obj
            if failed and CC_LIMIT.search(msg):
                if waited == 0:
                    report(self.work, "구독 한도", f"주간·시간 한도에 닿아 기다립니다. 초기화되면 저절로 이어 갑니다.\n{msg.strip()[:300]}")
                m = re.search(r"\|(\d{10})", msg)        # 'limit reached|<초기화 시각>' 형식이면 그때까지
                sleep = max(60, int(m.group(1)) - int(datetime.datetime.now().timestamp()) + 60) if m else 1800
                print(f"  구독 한도: {sleep // 60}분 뒤 다시 시도", flush=True)
                import time
                time.sleep(min(sleep, 6 * 3600))
                waited += 1
                continue
            if failed and CC_AUTH.search(msg):
                raise Stopped("Claude Code 로그인 문제로 멈춤. 명령창에서 claude 를 실행해 /login 으로 구독 계정에 다시 "
                              f"로그인한 뒤 같은 명령으로 이어 하세요.\n{msg.strip()[:300]}")
            if failed:
                raise Stopped(f"Claude Code 실행 실패(종료 코드 {r.returncode}).\n{msg.strip()[:500]}")
            return obj, out

    def _cc_call(self, tag, system_blocks, content, effort, max_tokens, schema, model=None):
        if not hasattr(self, "_sys_flag"):
            self._sys_flag = "--system-prompt-file"
        user = content if isinstance(content, str) else content[0]["text"] + "\n\n" + content[1]["text"]
        if schema:
            user += ("\n\n[출력 형식] 다른 말 없이 아래 JSON 스키마에 맞는 JSON 객체 하나만 출력한다. "
                     "코드 블록 표시(```)도 쓰지 않는다.\n" + json.dumps(schema, ensure_ascii=False))
        sys_file = self.work / "_자동" / "cc_시스템.txt"
        sys_file.parent.mkdir(parents=True, exist_ok=True)
        sys_file.write_text("\n\n".join(t for t, _ in system_blocks), encoding="utf-8")
        obj, raw = self._cc_run(sys_file, user, effort, max_tokens, model)
        text = obj.get("result", "")
        stop = obj.get("stop_reason") or obj.get("subtype") or ""
        self._cc_log(tag, obj, stop, model or MODEL)
        if stop in ("max_tokens", "error_max_tokens"):
            raise Stopped(f"{tag}: 출력이 최대 길이에서 잘렸습니다.")
        if not schema:
            return text
        parsed = self._json_from(text)
        if parsed is None:                         # JSON이 깨졌으면 한 번만 고쳐 받는다
            fix, _ = self._cc_run(sys_file, "아래 글을 지정된 JSON 스키마에 맞는 JSON 객체 하나로만 다시 출력하라. "
                                  "내용은 바꾸지 않는다.\n\n[스키마]\n" + json.dumps(schema, ensure_ascii=False)
                                  + "\n\n[글]\n" + text, "low", 32000)
            self._cc_log(tag + "-JSON수리", fix, fix.get("subtype", ""))
            parsed = self._json_from(fix.get("result", ""))
        if parsed is None or not all(k in parsed for k in schema.get("required", [])):
            raise Stopped(f"{tag}: Claude Code가 형식에 맞는 JSON을 돌려주지 않았습니다.\n{text[:300]}")
        return parsed

    @staticmethod
    def _json_from(text):
        t = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
        a, b = t.find("{"), t.rfind("}")
        if a == -1 or b <= a:
            return None
        try:
            return json.loads(t[a:b + 1])
        except Exception:
            return None

    def _cc_log(self, tag, obj, stop, model=None):
        """구독 호출은 실제 청구가 없다. 명령줄 도구가 알려 주는 API 환산 금액만 따로 적는다(예산에 안 셈)."""
        u = obj.get("usage") or {}
        rec = {"t": datetime.datetime.now().isoformat(timespec="seconds"), "tag": tag, "stop": stop, "engine": "claude-code",
               "model": model or MODEL,
               "usd": 0, "환산usd": round(float(obj.get("total_cost_usd") or 0), 4), "total": round(self.spent, 4),
               "input_tokens": u.get("input_tokens", 0), "output_tokens": u.get("output_tokens", 0),
               "cache_read_input_tokens": u.get("cache_read_input_tokens", 0),
               "cache_creation_input_tokens": u.get("cache_creation_input_tokens", 0)}
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(f"  [{tag}] 구독 (API 환산 {rec['환산usd']:.3f}$) stop={stop}", flush=True)

    @staticmethod
    def _fake(tag, schema):
        if schema and "arcs" in json.dumps(schema):
            return json.dumps({"arcs": [
                {"번호": 1, "이름": "모의 아크1", "시작화": 1, "끝화": 3, "요약": "모의"},
                {"번호": 2, "이름": "모의 아크2", "시작화": 4, "끝화": 6, "요약": "모의"}]}, ensure_ascii=False)
        if schema and "처리" in schema["properties"]:
            return json.dumps({"처리": [{"지적": 1, "결과": "적용", "중복대상": 0, "이유": "",
                                         "원문": "모의 본문 문장이다. 모의", "교체": "모의 본문 문장이다. 고친"}]},
                              ensure_ascii=False)
        if schema and "사실" in schema["properties"]:
            return json.dumps({"사실": [{"대상": "모의", "내용": "모의 사실", "근거": "모의", "아는인물": "독자만",
                                         "상태": "확정"}], "요약": "모의 요약"}, ensure_ascii=False)
        if schema:
            return json.dumps({"must_fix": [{"인용": "모의 본문 문장이다.", "허용범위": "모의 본문 문장이다.", "범위이유": "",
                                             "문제": "모의", "방향": "모의"}],
                               "author_needed": []}, ensure_ascii=False)
        m = re.search(r"(\d+)화", tag)
        if tag.startswith("draft") or tag.startswith("revise"):
            n = m.group(1) if m else "1"
            return f"{n}화. 모의 제목\n\n" + ("모의 본문 문장이다. " * 400)
        return f"# {tag} (모의 출력)\n\n- 문제 없음"


# ----------------------------------------------------------------- 공용 프롬프트 조각
def guide_text():
    return read(SYS_DIR / "AI교육용_프롬프트_완성본.md")


def planner_text():
    return strip_frontmatter(read(HOME / ".claude" / "skills" / "novel-planner" / "SKILL.md"))


def writing_rules():
    parts = []
    for name in ("1_문장규칙.md", "2_이야기규칙.md", "3_작가수정사례.md"):
        parts.append(f"===== 규칙\\{name} =====\n" + read(SYS_DIR / "규칙" / name))
    note = ("\n\n[적용 주의] 위 규칙 중 《행성 최악의 악당들을 농장으로 잡아왔다》에만 해당하는 항목"
            "(악당 포획·농장·부려먹기 갭, 특정 인물명)은 이 작품에 적용하지 않는다. 그 자리에는 이 작품의 "
            "'제목 장치'와 기획 파일의 규칙을 쓴다. 문장 규칙·작가 손맛·회차 끝 규칙은 그대로 쓴다.")
    return "\n\n".join(parts) + note


def reviewer_text():
    """novel-reviewer 에이전트 + 그 에이전트가 읽으라고 하는 검수패널 1·2절(비결함 목록, 결과 형식).
    API에서는 파일을 열 수 없으므로 필요한 내용을 붙여 넣는다."""
    rv = strip_frontmatter(read(HOME / ".claude" / "agents" / "novel-reviewer.md"))
    panel = read(SYS_DIR / "규칙" / "4_검수패널.md")
    m = re.search(r"^## 1\..*?(?=^## 3\.)", panel, flags=re.S | re.M)
    note = ("[API 실행 주의] 위 지시 중 '파일을 읽어라', 'lint를 돌려라'는 할 수 없다. 필요한 규칙·기획·장부·"
            "자동 검사 결과는 이 프롬프트에 이미 붙어 있다. 《행성》 전용 점검(악당 포획, 특정 인물·설정 파일)은 "
            "이 작품의 기획 파일로 바꿔 읽는다.")
    return rv + "\n\n===== 규칙\\4_검수패널.md 1·2절 =====\n" + (m.group(0) if m else "") + "\n\n" + note


def exemplar_text():
    """3_작가수정사례.md의 표를 '원래 → 작가' 견본으로 바꾼다. 금지 목록보다 견본을 더 잘 따르기 때문."""
    src = read(SYS_DIR / "규칙" / "3_작가수정사례.md")
    items, keep, approve = [], [], False
    for ln in src.splitlines():
        if ln.startswith("## "):
            approve = "승인" in ln
        cells = [x.strip() for x in ln.strip().strip("|").split("|")]
        if len(cells) != 3 or cells[0] in ("원래", "장면", "") or set(cells[0]) <= set("-"):
            continue
        if approve:                            # 살린 표현: 고치지 말아야 할 견본
            keep.append(f"- 살린 것: {cells[1]}\n  (장면: {cells[0]} / 근거: {cells[2]})")
            continue
        before, after, lesson = cells
        if after.startswith("(") or len(after) <= 3:   # 작가 문장이 아니라 설명·수치뿐인 줄
            continue
        items.append(f"- 원래: {before}\n  작가: {after}\n  (바꾼 방식: {lesson})")
    head = ("[작가 수정 견본] 다른 연재작에서 작가가 AI 초고를 직접 고친 실제 사례다. 인물 이름·소재는 그 작품의 것이므로 "
            "가져오지 않는다('관리자'는 그 작품의 1인칭 주인공이다. 이 작품 주인공의 성향은 기획을 따른다). 배울 것은 '어떻게 바꿨는가'다: 잘린 말을 끝까지 말하게, 지칭을 명사로, 판단 뒤에 근거를, "
            "단정을 짐작으로, 요약 서술을 인물의 반응·대사로. 청자가 대상이나 이유를 알 수 없어 뜻이 끊긴 대사는 "
            "필요한 만큼 보완한다. 둘 다 무엇을 말하는지 알고 있고 짧은 말로 용건이 끝났다면 그 길이를 살린다. "
            "“잡았어?”에 대상을 다시 붙이거나, “많긴 하네.”와 “뚫고 들어가자.” 사이에 이미 전달된 감상을 풀어 쓰지 않는다.")
    out = head + "\n\n" + "\n".join(items)
    if keep:
        out += ("\n\n[작가 승인 견본 — 공식처럼 보여도 작가가 살린 표현. 이런 것은 쓰고, 고치지 않는다]\n" + "\n".join(keep))
    return out


# 지시 맨 끝(쓰기 직전)에 다시 붙이는 핵심 문체 규칙. 긴 맥락 중간의 규칙보다 끝의 규칙이 잘 지켜진다.
TAIL_CORE = [
    "대사는 뜻을 끝까지 말한다: 청자가 모르거나 장면에 처음 나오는 것은 지칭·이유·감정 반응을 갖춘 말로. 조각 대사, "
    "도치, '그거/그날/그 사람' 같은 모호한 지칭 금지. 단, 둘 다 아는 것을 짧게 묻고 받는 말('잡았어?')은 그대로 둔다.",
    "같은 장면에서 이미 한 감상·품평을 어미만 바꿔 되풀이하지 않는다('많긴 하네.' 뒤에 '빠르긴 하네.'). "
    "감상 뒤에 오는 지시·행동('뚫고 들어가자.')은 반복이 아니다.",
    "동작의 주체와 동사를 맞춘다: '주인 눈이 발치로 내려갔다' → '주인이 제 발을 내려다봤다'. 번역투 금지.",
    "서술 '~다.'가 4문장 이어지면 속생각 한 줄, '~겠지./~네./~려나.', 의문문, 대사로 끊는다. 과거형 4연속도 0.",
    "서술 끝 비율: 과거형 30~43%, 현재형 38~54%.",
    "급하지 않은 설명·이동·배경은 연결어미(~고, ~는데, ~자, ~더니)로 잇는다. 짧게 끊는 문장은 긴장이 높은 순간에만.",
    "눈길 끄는 꾸밈말·비유 금지(정적이 흐른다, 공기가 얼어붙었다, 칼날 같은, 심연, 의미심장). 평범한 일상어로.",
    "서술 공식 금지: '그게 전부였다', '~ㄹ 뿐이다', '~는 얼굴이다', 셋씩 늘어놓기, 'A. 아니, B', 대구, '~거다.' 해설.",
    "서술자가 의미·복선·아이러니·감정을 풀어 설명하지 않는다. 그 자리를 인물의 반응·대사로 채운다.",
    "격언형 한마디, 감성 클리셰 대사, 논리가 안 맞는 말장난 받아치기 금지. 근거와 논리로 대답한다. "
    "인물다운 핀잔·장르식 과장은 그 한마디가 관계를 보여 주면 둔다.",
    "주요 주변 인물은 크게 반응하고 속을 대사로 뱉으며, 기획에 정한 고유 어휘·말버릇이 묻어난다. 같은 인물도 "
    "상대·관계·용건에 따라 말이 달라진다. 단역은 평범해도 된다.",
    "화 끝은 다음 행동이나 대사로 끊는다(여운 한 줄·교훈·수사 의문문 금지). 첫 3줄 안에 질문이나 이상한 것 하나.",
]

GATE_HINT = {
    "다4연속": "서술 '~다.' 4연속 → 속생각·대사·'~겠지./~네.'로 끊기",
    "과거4연속": "과거형 4연속 → 일부를 현재형으로",
    "과거형%": "과거형 비율 범위 밖(30~43%)",
    "현재형%": "현재형 비율 범위 밖(38~54%)",
    "SAME3": "같은 끝 2음절 3연속",
    "이다": "'~이다.' 과다(10 이하)",
    "있다": "'~있다.' 과다(10 이하)",
    "본다": "'~본다.' 1~3회",
    "한참": "'한참' 과다",
    "글자수": "분량 3,000자 미달",
}


def draft_log_path(work):
    return work / "_자동" / "초고검사.jsonl"


def frequent_habits(work, top=5):
    """이 작품 초고에서 자주 걸린 자동 검사 항목. 2화 이상에서 걸린 것만."""
    p = draft_log_path(work)
    if not p.exists():
        return []
    cnt, total = {}, 0
    for line in read(p).splitlines():
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get("단계") != "초고" or r.get("검사") == "미실행" or "\ufffd" in line:   # 글자가 깨진 옛 기록은 뺀다
            continue
        total += 1
        keys = {g.split("=")[0] for g in r.get("수치미달", [])} | set(r.get("분류", {}))
        for k in keys:
            cnt[k] = cnt.get(k, 0) + 1
    out = []
    for k, v in sorted(cnt.items(), key=lambda x: -x[1])[:top]:
        if v < 2:
            continue
        label = GATE_HINT.get(k, f"자동 검사 '{k}'")
        out.append(f"{label} — 지난 초고 {total}화 중 {v}화에서 걸림")
    return out


def tail_rules(work):
    t = "\n\n[쓰기 직전 다시 확인 — 문체 핵심]\n" + "\n".join(f"{i}. {x}" for i, x in enumerate(TAIL_CORE, 1))
    hab = frequent_habits(work)
    if hab:
        t += "\n\n[이 작품 초고에서 자주 걸린 버릇 — 이번 화에서 특히 피한다]\n" + "\n".join(f"- {x}" for x in hab)
    return t


AUTHOR_PRINCIPLE = """[작가 원칙 — 반드시 지킨다]
- 작가는 자잘한 결정에 개입하지 않는다. 작은 결정은 네가 정하고 자기 검사로 거른다.
- 작가에게 올리는 것은 '설정 붕괴, 인과 구멍, 재미가 크게 떨어지는 지점, 작가만 정할 수 있는 큰 갈림길'뿐이다.
- 작가가 준 주제·규칙·이름·결말은 바꾸지 않는다.
- 다른 작품의 설정·고유명사·장면을 가져오지 않는다."""


def plan_files(work):
    out = []
    fb = read(work / "기획" / "작가피드백.md")
    if fb:
        out.append("===== 기획\\작가피드백.md (작가가 직접 준 지시. 아래 기획 파일과 어긋나면 이것이 이긴다) =====\n" + fb)
    for _, fname, title in PLAN_STAGES:
        t = read(work / "기획" / f"{fname}.md")
        if t:
            out.append(f"===== 기획\\{fname}.md ({title}) =====\n{t}")
    return "\n\n".join(out)


def report(work, title, body):
    p = work / "보고" / "단계끝_보고.md"
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    prev = read(p)
    write(p, (prev + "\n\n" if prev else "# 단계 끝 보고 (문제·결정 필요 항목만)\n\n")
          + f"## {title} ({stamp})\n\n{body.strip()}\n")


# ----------------------------------------------------------------- 1. 기획
def cmd_plan(c, work, theme):
    state = load_state(work)
    if theme:
        write(work / "기획" / "0_작가주제.md", theme)
    theme = read(work / "기획" / "0_작가주제.md")
    if not theme:
        sys.exit("주제가 없습니다. --theme 으로 주제 문장을 주세요.")
    system = [(AUTHOR_PRINCIPLE + "\n\n===== 기획 스킬 =====\n" + planner_text()
               + "\n\n===== AI교육용_프롬프트_완성본 =====\n" + guide_text(), True)]
    issues = []
    for n, fname, title in PLAN_STAGES:
        if n in state.get("plan_done", []):
            print(f"{n}단계 {title}: 이미 있음, 건너뜀")
            continue
        print(f"{n}단계 {title}")
        prev = plan_files(work)
        ask = (f"작가 주제:\n{theme}\n\n지금까지의 기획 파일:\n{prev or '(없음)'}\n\n"
               f"기획 스킬의 {n}단계({title})를 수행해 `기획\\{fname}.md` 파일의 내용만 마크다운으로 써라. "
               "앞 파일을 근거로 쓰고, 스킬이 요구하는 표와 자기 검사를 모두 채운다. "
               "작가 확인 단계라도 멈추지 않는다: 스스로 정해서 진행하고, 작가만 정할 수 있는 큰 갈림길만 "
               "파일 끝 '작가 확인' 칸에 3개 이하로 적는다. 파일 내용 외의 말은 쓰지 않는다.")
        draft_path = work / "_자동" / f"초안_plan{n}.md"
        draft = read(draft_path) if draft_path.exists() else ""
        if draft:
            print(f"  plan{n} 초안 재사용")
        else:
            draft = c.call(f"plan{n}", system, ask, effort="high")
            write(draft_path, draft)
        crit = c.cross_critique(f"plan{n}-검사", system,
                      f"작가 주제:\n{theme}\n\n앞 기획 파일:\n{prev or '(없음)'}\n\n검사할 {n}단계 초안:\n{draft}\n\n"
                      "이 초안에서 '문제'만 찾아라: 설정 붕괴, 들어갈 때·나올 때 같은 인과의 구멍, 앞 파일과의 모순, "
                      "주인공 성향과 어긋남, 무난해서 재미가 떨어지는 선택(시그니처가 될 수 있는데 평범한 것을 고름), "
                      "핵심 소재가 늦게 나옴, 스킬 자기 검사 항목 누락. 각 문제는 '- [위치] 문제 → 고칠 방향' 한 줄. "
                      "문제가 없으면 정확히 '문제 없음'만 써라.", effort="high")
        if crit.strip() != "문제 없음":
            draft = c.call(f"plan{n}-수정", system,
                           f"작가 주제:\n{theme}\n\n앞 기획 파일:\n{prev or '(없음)'}\n\n초안:\n{draft}\n\n"
                           f"검사 결과:\n{crit}\n\n검사 결과를 모두 반영해 `기획\\{fname}.md` 전체를 다시 써라. "
                           "파일 내용 외의 말은 쓰지 않는다.", effort="high")
        write(work / "기획" / f"{fname}.md", draft)
        m = re.search(r"#+\s*작가 확인[^\n]*\n(.*?)(?=\n#+\s|\Z)", draft, flags=re.S)
        if m and m.group(1).strip() and "묻지 않는다" not in m.group(1):
            issues.append(f"### {n}단계 {title}\n{m.group(1).strip()}")
        state.setdefault("plan_done", []).append(n)
        save_state(work, state)
    if issues:
        report(work, "기획(1~7단계) 끝", "\n\n".join(issues))
    else:
        report(work, "기획(1~7단계) 끝", "작가가 정할 갈림길 없음.")
    print("기획 끝. 보고: 보고\\단계끝_보고.md")


# ----------------------------------------------------------------- 피드백 반영
def cmd_feedback(c, work):
    fb = read(work / "피드백.md")
    if not fb.strip():
        sys.exit("피드백.md 가 비어 있습니다.")
    system = [(AUTHOR_PRINCIPLE + "\n\n===== 기획 스킬 =====\n" + planner_text(), True)]
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M")
    # 작가 피드백은 원문 그대로 누적해 두고, 이후 모든 단계(아크·집필)가 기획과 함께 읽는다.
    acc = work / "기획" / "작가피드백.md"
    if not read(acc):
        write(acc, "# 작가 피드백 (원문 누적, 기획보다 우선)\n")
    if fb.strip() not in read(acc):
        with open(acc, "a", encoding="utf-8") as f:
            f.write(f"\n\n## {stamp}\n\n{fb.strip()}\n")
    state = load_state(work)
    fbstate = state.setdefault("feedback", {})
    if fbstate.get("stamp_src") != fb.strip()[:200]:
        fbstate.clear()
        fbstate["stamp_src"] = fb.strip()[:200]
        fbstate["done"] = []
        save_state(work, state)
    allplan = plan_files(work)
    ask_head = (f"이번 작가 피드백:\n{fb}\n\n전체 기획(맨 앞은 작가 피드백 누적본):\n{allplan}\n\n")
    for n, fname, title in PLAN_STAGES:
        p = work / "기획" / f"{fname}.md"
        if not p.exists() or fname in fbstate["done"]:
            continue
        print(f"피드백 반영: {fname}")
        draft = work / "_자동" / f"초안_fb_{fname}.md"      # 끊겨도 초안은 다시 쓰지 않는다
        out = read(draft) or c.call(f"fb-{fname}", system, ask_head + f"고칠 파일: 기획\\{fname}.md\n\n"
                     "작가 피드백이 이 파일에 영향을 주면, 피드백을 반영하고 그 여파(수치, 회차, 표, 자기 검사)까지 "
                     "맞춘 파일 전체를 다시 써라. 작가가 답한 질문은 '작가 확인' 칸에서 지우고 답을 본문에 확정으로 쓴다. "
                     "'기본값으로 진행한 검토안' 같은 상태 문구도 답에 맞게 고친다. 작가가 짧게 하라고 한 곳은 짧게 줄이고, "
                     "작가가 빼라고 한 이야기는 흔적 없이 뺀다. 영향이 없으면 정확히 '변경 없음'만 써라. "
                     "파일 내용 외의 말은 쓰지 않는다.", effort="high")
        write(draft, out)
        if out.strip() != "변경 없음":
            crit = c.cross_critique(f"fb-{fname}-검사", system, ask_head + f"피드백을 반영한 기획\\{fname}.md:\n{out}\n\n"
                                    "문제만 찾아라: 작가 피드백의 항목 중 이 파일에 반영되지 않았거나 어긋나게 반영된 것, "
                                    "작가가 빼라고 한 이야기가 남은 곳, 다른 기획 파일과의 모순, 반영하면서 새로 생긴 인과 구멍. "
                                    "'- 문제 → 고칠 방향' 한 줄씩. 없으면 정확히 '문제 없음'.", effort="medium")
            if crit.strip() != "문제 없음":
                out = c.call(f"fb-{fname}-수정", system, ask_head + f"기획\\{fname}.md:\n{out}\n\n검사 결과:\n{crit}\n\n"
                             "모두 반영해 파일 전체를 다시 써라. 파일 내용 외의 말은 쓰지 않는다.", effort="high")
            write(p, out)
            fbstate.setdefault("changed", []).append(fname)
            allplan = plan_files(work)
            ask_head = (f"이번 작가 피드백:\n{fb}\n\n전체 기획(맨 앞은 작가 피드백 누적본):\n{allplan}\n\n")
        fbstate["done"].append(fname)
        save_state(work, state)
        if draft.exists():
            draft.unlink()
    changed = fbstate.get("changed", [])
    # 기획이 바뀌었으면 옛 기획으로 짠 아크 설계는 버리고(옮겨 두고) 다시 짠다.
    old = work / "피드백_반영됨" / f"{stamp}_이전설계"
    if changed and "arcs" in state:
        old.mkdir(parents=True, exist_ok=True)
        for f in list((work / "설계").glob("아크*.md")):
            f.replace(old / f.name)
        state.pop("arcs", None)
        state.pop("arcs_done", None)
    state.pop("feedback", None)
    save_state(work, state)
    done = work / "피드백_반영됨" / f"{stamp}.md"
    done.parent.mkdir(parents=True, exist_ok=True)
    (work / "피드백.md").replace(done)
    report(work, "피드백 반영", "고친 파일: " + (", ".join(changed) or "없음")
           + ("\n옛 아크 설계는 피드백_반영됨\\" + old.name + " 로 옮겼고, 다음 실행에서 다시 짠다." if old.exists() else ""))
    print("피드백 반영:", changed)


# ----------------------------------------------------------------- 2. 아크 설계
ARC_SCHEMA = {
    "type": "object",
    "properties": {"arcs": {"type": "array", "items": {
        "type": "object",
        "properties": {"번호": {"type": "integer"}, "이름": {"type": "string"},
                       "시작화": {"type": "integer"}, "끝화": {"type": "integer"},
                       "요약": {"type": "string"}},
        "required": ["번호", "이름", "시작화", "끝화", "요약"], "additionalProperties": False}}},
    "required": ["arcs"], "additionalProperties": False}


def cmd_arcs(c, work, episodes, upto=None):
    state = load_state(work)
    system = [(AUTHOR_PRINCIPLE + "\n\n===== AI교육용_프롬프트_완성본 =====\n" + guide_text(), True),
              ("===== 이 작품의 기획 =====\n" + plan_files(work), True)]
    if "arcs" not in state:
        res = c.call("아크목록", system,
                     f"기획의 줄기·장치·연대기를 따라 전체를 약 {episodes}화로 나눈 아크 목록을 만들어라. "
                     "아크는 1화부터 빈틈없이 이어지고, 마지막 아크의 끝화가 결말이다. "
                     "아크 교대표(긴장의 종류)를 지킨다.", effort="high", max_tokens=16000, schema=ARC_SCHEMA)
        arcs = sorted(res["arcs"], key=lambda a: a["시작화"])
        state["arcs"] = arcs
        state["arcs_done"] = []
        save_state(work, state)
        write(work / "설계" / "아크목록.md", "| 아크 | 이름 | 회차 | 요약 |\n|---|---|---|---|\n" + "\n".join(
            f"| {a['번호']} | {a['이름']} | {a['시작화']}~{a['끝화']} | {a['요약']} |" for a in arcs))
    issues = []
    for a in state["arcs"]:
        if a["번호"] in state["arcs_done"]:
            continue
        if upto and a["시작화"] > upto:          # 시범: --to 화까지 덮는 아크만 설계
            break
        print(f"아크 {a['번호']} {a['이름']} ({a['시작화']}~{a['끝화']}화)")
        prev_tables = ""
        prev = [x for x in state["arcs"] if x["번호"] in state["arcs_done"]]
        if prev:
            last = prev[-1]
            prev_tables = read(work / "설계" / f"아크{last['번호']:02d}_회차표.md")
        fname = f"아크{a['번호']:02d}_회차표.md"
        ask = (f"아크 목록:\n{read(work / '설계' / '아크목록.md')}\n\n직전 아크 회차표:\n{prev_tables or '(첫 아크)'}\n\n"
               f"아크 {a['번호']} '{a['이름']}' ({a['시작화']}~{a['끝화']}화)의 회차표를 써라.\n"
               "형식: 맨 위에 이 아크의 목표·긴장 종류·끝났을 때 달라진 것 3줄. 그다음 표\n"
               "| 화 | 일어나는 일(장면 2~4개) | 제목 장치 | 등장 인물 | 이 화에서 새로 정할 설정 | 다음 화 이유 |\n"
               "모든 회차를 빠짐없이 한 줄씩. 1화라면 교육용 완성본 2절 초반 배치표를 지킨다. "
               "성장 사다리의 '한계 체험 → 선택지 소거 → 획득 사건', 시그니처 재등장 표, 연대기의 공개 시점을 회차에 박는다. "
               "같은 패턴의 회차가 3화 넘게 이어지지 않게 한다. 마지막에 '자기 검사' 3줄. 파일 내용 외의 말은 쓰지 않는다.")
        table = c.call(f"아크{a['번호']}", system, ask, effort="high")
        crit = c.cross_critique(f"아크{a['번호']}-검사", system,
                      f"직전 아크 회차표:\n{prev_tables or '(첫 아크)'}\n\n검사할 회차표:\n{table}\n\n"
                      "문제만 찾아라: 기획·연대기와의 모순, 빠진 회차, 인과 구멍, 장치 없는 회차 3연속, 같은 패턴 반복, "
                      "핵심 카드를 너무 일찍 씀, 주인공 우위 상실이 길어짐, 독자 기대를 밀어냄(직전 화까지 읽은 독자가 "
                      "이 화에서 보고 싶은 것을 이 화가 채우거나 더 흥미롭게 비트는가: 예컨대 새 장비를 얻은 다음 화는 "
                      "전에 실패한 일을 그 장비로 처음 해내는 장면이 보상인데, 단기 악역 등장으로 그 장면이 밀리면 문제). "
                      "'- [화] 문제 → 고칠 방향' 한 줄씩. "
                      "없으면 정확히 '문제 없음'.", effort="medium")
        if crit.strip() != "문제 없음":
            table = c.call(f"아크{a['번호']}-수정", system,
                           f"회차표:\n{table}\n\n검사 결과:\n{crit}\n\n모두 반영해 회차표 전체를 다시 써라. "
                           "파일 내용 외의 말은 쓰지 않는다.", effort="high")
        write(work / "설계" / fname, table)
        if rows_missing(work, a):              # 모델이 회차 번호를 다르게 매기면 집필 때 회차표가 어긋난다
            table = c.call(f"아크{a['번호']}-번호", system,
                           f"회차표:\n{table}\n\n이 회차표의 회차 번호가 정해진 범위와 다르다. 내용은 그대로 두고 정확히 "
                           f"{a['시작화']}화부터 {a['끝화']}화까지 한 화에 한 줄이 되게 다시 써라(첫 칸은 숫자만). "
                           "줄이 더 많으면 사건을 합친다. 파일 내용 외의 말은 쓰지 않는다.", effort="medium")
            write(work / "설계" / fname, table)
            if rows_missing(work, a):
                raise Stopped(f"아크 {a['번호']} 회차표의 회차 번호가 {a['시작화']}~{a['끝화']}화와 맞지 않습니다.")
        state["arcs_done"].append(a["번호"])
        save_state(work, state)
    report(work, "아크 설계 끝", "아크 목록: 설계\\아크목록.md" + ("\n" + "\n".join(issues) if issues else ""))
    print("아크 설계 끝.")


# ----------------------------------------------------------------- 3. 집필
REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "must_fix": {"type": "array", "items": {
            "type": "object",
            "properties": {"인용": {"type": "string"}, "허용범위": {"type": "string"}, "범위이유": {"type": "string"},
                           "문제": {"type": "string"}, "방향": {"type": "string"}},
            "required": ["인용", "허용범위", "범위이유", "문제", "방향"], "additionalProperties": False}},
        "author_needed": {"type": "array", "items": {"type": "string"}}},
    "required": ["must_fix", "author_needed"], "additionalProperties": False}

# 수정은 원고 전체가 아니라 지적마다 처리 결과로 받는다. 적용이면 '원문 → 교체'를 앱이 끼워 넣고, 지적 범위 밖은 손댈 수 없다.
REVISE_SCHEMA = {
    "type": "object",
    "properties": {"처리": {"type": "array", "items": {
        "type": "object",
        "properties": {"지적": {"type": "integer"}, "결과": {"type": "string", "enum": ["적용", "중복", "불필요"]},
                       "중복대상": {"type": "integer"}, "이유": {"type": "string"},
                       "원문": {"type": "string"}, "교체": {"type": "string"}},
        "required": ["지적", "결과", "중복대상", "이유", "원문", "교체"], "additionalProperties": False}}},
    "required": ["처리"], "additionalProperties": False}


def resolve_fixes(text, fixes, entries, allowed, status):
    """수정 모델의 '처리' 응답을 지적 번호별로 대조한다.
    allowed: 이번 호출에서 처리해야 하는 번호. 그 밖의 번호에 대한 응답(이미 처리한 지적을 다시 바꾸려는 것 등)은 거절.
    status: {번호: (결과, 설명)} 처리가 끝난 것. 이 함수가 채운다.
    돌려주는 것: (새 작업본, {번호: 남은 이유}, [허용되지 않은 응답 설명])"""
    problems, extra, seen = {}, [], set()
    for e in entries:
        k = e.get("지적")
        if k not in allowed:
            extra.append(f"지적 {k}: 이번에 처리할 번호가 아니어서 거절(이미 처리됐거나 없는 번호)")
            continue
        if k in seen:
            extra.append(f"지적 {k}: 같은 지적에 응답이 둘 이상이라 뒤의 것은 거절")
            continue
        seen.add(k)
        kind = e.get("결과")
        if kind == "적용":
            text, applied, rej = apply_edits(text, fixes, [e])
            if applied:
                status[k] = ("적용", "")
            else:
                problems[k] = rej[0][1]
        elif kind == "중복":
            t = e.get("중복대상")
            if isinstance(t, int) and t != k and 1 <= t <= len(fixes):
                status[k] = ("중복", f"{t}번과 같은 지적")
            else:
                problems[k] = f"중복 대상 번호 {t}가 잘못됐다"
        elif kind == "불필요":
            why = (e.get("이유") or "").strip()
            if why:
                status[k] = ("불필요", why)
            else:
                problems[k] = "수정 불필요라면서 원문을 살린 이유가 없다"
        else:
            problems[k] = f"알 수 없는 결과 '{kind}'"
    for k in allowed:
        if k not in status and k not in problems:
            problems[k] = "미처리(응답에 없음)"
    # 중복으로 넘긴 지적은 그 대상이 실제로 적용됐을 때만 끝난 것으로 본다
    for k, (kind, note) in list(status.items()):
        if kind == "중복":
            t = int(re.match(r"\d+", note).group())
            if status.get(t, ("",))[0] != "적용":
                del status[k]
                problems[k] = f"중복 대상 {t}번이 적용되지 않았다"
    return text, problems, extra

# 장부와 요약은 같은 채택본에서 한 번에 만든다
LEDGER_SCHEMA = {
    "type": "object",
    "properties": {"사실": {"type": "array", "items": {
        "type": "object",
        "properties": {"대상": {"type": "string"}, "내용": {"type": "string"}, "근거": {"type": "string"},
                       "아는인물": {"type": "string"}, "상태": {"type": "string", "enum": ["확정", "짐작", "작가미결"]}},
        "required": ["대상", "내용", "근거", "아는인물", "상태"], "additionalProperties": False}},
        "요약": {"type": "string"}},
    "required": ["사실", "요약"], "additionalProperties": False}


def _hits(text, needle):
    out, p = [], text.find(needle) if needle else -1
    while p != -1:
        out.append((p, p + len(needle)))
        p = text.find(needle, p + 1)
    return out


def apply_edits(text, fixes, edits):
    """edits를 순서대로 작업본에 끼워 넣는다. 받아들이는 조건:
    - 지적 번호가 있는 지적을 가리킨다
    - 원문이 현재 작업본에서 정확히 한 곳과 일치한다
    - 원문과 교체를 비교해 **실제로 바뀌는 글자**가, 그 지적의 인용을 품은 허용범위 안에만 있다
      (허용범위는 검수자가 정한다: 오탈자는 그 어절, 어색한 서술은 그 문장, 호응 오류는 관련 발화까지)
    돌려주는 것: (새 작업본, 적용 목록, 거절 목록[(edit, 이유)])"""
    applied, rejected = [], []
    for e in edits:
        i, src, dst = e.get("지적"), e.get("원문", ""), e.get("교체", "")
        if not isinstance(i, int) or not (1 <= i <= len(fixes)):
            rejected.append((e, f"지적 번호 {i}가 없다"))
            continue
        if not src:
            rejected.append((e, "원문이 비었다"))
            continue
        cnt = text.count(src)
        if cnt != 1:
            rejected.append((e, f"원문이 작업본 {cnt}곳과 일치한다(정확히 1곳이어야 한다)"))
            continue
        s = text.find(src)
        fx = fixes[i - 1]
        quote = fx["인용"].strip()
        rng = (fx.get("허용범위") or "").strip() or quote
        qhits = _hits(text, quote)
        if not qhits:
            rejected.append((e, "지적의 인용을 현재 작업본에서 찾을 수 없다"))
            continue
        # 허용범위 중 인용을 품은 것만 유효하다
        rhits = [(a, b) for a, b in _hits(text, rng) if any(a <= qa and qb <= b for qa, qb in qhits)]
        if not rhits:
            rejected.append((e, "허용범위가 작업본에 없거나 인용을 품지 않는다"))
            continue
        # 실제로 바뀌는 글자 구간: 원문과 교체의 공통 앞뒤를 뺀 나머지
        pre = 0
        while pre < min(len(src), len(dst)) and src[pre] == dst[pre]:
            pre += 1
        suf = 0
        while suf < min(len(src), len(dst)) - pre and src[-1 - suf] == dst[-1 - suf]:
            suf += 1
        cs, ce = s + pre, s + len(src) - suf
        if not any(a <= cs and ce <= b for a, b in rhits):
            rejected.append((e, f"바뀌는 글자 «{src[pre:len(src) - suf][:80]}»가 허용범위 «{rng[:80]}» 밖에 있다"))
            continue
        text = text[:s] + dst + text[s + len(src):]
        applied.append(e)
    return text, applied, rejected


def fixes_text(fixes, only=None):
    return "\n".join(f"{k}. [{f.get('출처', '?')}] 인용: «{f['인용']}»\n   허용범위(이 안의 글자만 바꿀 수 있다): "
                     f"«{f.get('허용범위') or f['인용']}»\n   문제: {f['문제']}\n   방향: {f['방향']}"
                     for k, f in enumerate(fixes, 1) if only is None or k in only)


# 장부: 근거가 채택본에 실제로 있는지 대조하고, 추정 표현이면 '확정'으로 두지 않는다
HEDGE = re.compile(r"아마|것 같|거 같|듯(?:하|싶|한|이)|겠지|모양이|지도 몰|않을까|ㄹ걸|을걸|일걸|일 거|있을 거|없을 거|살아 있을 거")


def _norm(s):
    return re.sub(r"\s+", " ", s or "").strip()


def check_facts(final, items):
    """(통과 항목, 근거를 못 찾은 항목). 통과 항목 중 근거가 추정 표현이면 상태를 '짐작'으로 내린다."""
    body, ok, bad = _norm(final), [], []
    for x in items:
        q = _norm(x.get("근거"))
        if not q or q not in body:
            bad.append(x)
            continue
        if x.get("상태") == "확정" and HEDGE.search(q):
            x = dict(x, 상태="짐작", 내용="(화자의 추정) " + x["내용"])
        ok.append(x)
    return ok, bad


def ledger_line(x):
    return f"- [{x['대상']}] {x['내용']} (아는 인물: {x['아는인물']} / {x['상태']} / 근거: «{x['근거'][:80]}»)"


def knowers(work, target, upto):
    """장부.jsonl에서 upto화까지 target(대상)을 아는 인물 집합. '알게 됨' 기록도 합친다."""
    p = work / "설정" / "장부.jsonl"
    who = set()
    if not p.exists():
        return who
    for line in read(p).splitlines():
        r = json.loads(line)
        if r["화"] <= upto and r["대상"] == target:
            who |= {w.strip() for w in re.split(r"[,·/]|와 |과 |및 ", r["아는인물"]) if w.strip()}
    return who


def table_rows(table):
    """회차표에 실제로 줄이 있는 회차 번호들. '9 (참조)'처럼 참고로 옮겨 적은 줄은 뺀다."""
    out = set()
    for ln in table.splitlines():
        m = re.match(r"\|\s*\**(\d{1,3})\**\s*(\||<br>|\()", ln)
        if m and "참조" not in ln.split("|")[1]:
            out.add(int(m.group(1)))
    return out


def rows_missing(work, arc):
    """아크 범위의 회차 가운데 그 아크 회차표에 줄이 없는 것."""
    rows = table_rows(read(work / "설계" / f"아크{arc['번호']:02d}_회차표.md"))
    return [n for n in range(arc["시작화"], arc["끝화"] + 1) if n not in rows]


def arc_of(state, n):
    for a in state["arcs"]:
        if a["시작화"] <= n <= a["끝화"]:
            return a
    return None


def episode_path(work, n):
    d = work / "원고"
    if not d.exists():
        return None
    for p in sorted(d.glob("*.txt")):
        if re.match(rf"0*{n}화", p.name):
            return p
    return None


def lint_stats(detail):
    """lint 출력에서 숫자만 뽑는다: 수치 미달 항목, E·W 개수, 분류별 개수."""
    st = {"수치미달": [], "E": 0, "W": 0, "분류": {}}
    m = re.search(r"반드시 고침\(E\) (\d+) \| 읽고 판단\(W\) (\d+)", detail)
    if m:
        st["E"], st["W"] = int(m.group(1)), int(m.group(2))
    st["수치미달"] = [f"{a}={b}" for a, b in re.findall(r"X([^=\s]+)=(\d+)", detail)]
    for ln in detail.splitlines():
        m = re.match(r"\s*\[(E|W)\] L\d+ ([^:]+):", ln)
        if m:
            k = m.group(2).strip()
            st["분류"][k] = st["분류"].get(k, 0) + 1
    return st


def run_lint(path):
    """(모델에 넘길 요약, 숫자 통계)를 돌려준다."""
    lint = SYS_DIR / "도구" / "lint.ps1"
    def go(extra):
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(lint),
                            "-Path", str(path)] + extra, capture_output=True, timeout=180)
        raw = (r.stdout or b"") + (r.stderr or b"")
        try:                                   # 한글 윈도우의 PowerShell은 cp949로 내보내는 일이 많다
            return raw.decode("utf-8").strip()
        except UnicodeDecodeError:
            return raw.decode("cp949", errors="replace").strip()
    try:
        brief = go(["-Brief"])
        detail = go([])
        # 같은 종류 지적이 수백 줄 반복될 수 있어 종류별 3줄까지만 넘긴다
        seen, lines = {}, []
        for ln in detail.splitlines():
            k = re.sub(r"\sL\d+.*", "", ln.strip())
            seen[k] = seen.get(k, 0) + 1
            if seen[k] <= 3:
                lines.append(ln[:300])
        return brief + "\n\n[세부(종류별 3줄까지)]\n" + "\n".join(lines)[:5000], lint_stats(detail)
    except Exception as e:  # 검사 도구가 없어도 집필은 계속한다
        return f"(검사 실패: {e})", None


def log_draft_check(work, n, stage, stats):
    """초고와 수정 뒤의 자동 검사 숫자를 남긴다. 프롬프트를 바꿨을 때 초고가 나아졌는지 숫자로 본다."""
    rec = {"t": datetime.datetime.now().isoformat(timespec="seconds"), "화": n, "단계": stage,
           "프롬프트판": PROMPT_VERSION}
    if stats is None:                          # 검사 미실행은 통과와 구별해 남긴다
        rec["검사"] = "미실행"
        report(work, f"{n}화 자동 검사 미실행", f"{stage} 원고의 lint가 돌지 않았습니다. 통과로 보지 않습니다.")
    else:
        rec.update(stats)
        rec["검사"] = "통과" if not stats["수치미달"] and stats["E"] == 0 else "고칠 것 있음"
    p = draft_log_path(work)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def cmd_write(c, work, start, end):
    state = load_state(work)
    if "arcs" not in state:
        sys.exit("아크 설계가 먼저입니다(arcs).")
    last_ep = state["arcs"][-1]["끝화"]
    start = start or (state.get("written", 0) + 1)
    end = min(end or last_ep, last_ep)
    ledger_p = work / "설정" / "장부.md"
    summ_p = work / "설정" / "회차요약.md"
    # 견본은 시스템 맨 끝(대화 바로 앞)에 따로 둔다: 캐시되면서도 규칙 더미 속에 묻히지 않게
    sys_write = [(AUTHOR_PRINCIPLE + "\n\n" + writing_rules() + "\n\n===== AI교육용_프롬프트_완성본 =====\n" + guide_text(), True),
                 ("===== 이 작품의 기획 =====\n" + plan_files(work), True),
                 (exemplar_text(), True)]
    sys_review = [("너는 냉정한 검수자다. 아래 검수 기준으로 회차를 읽고 고칠 것만 낸다.\n\n" + reviewer_text()
                   + "\n\n" + writing_rules(), True),
                  ("===== 이 작품의 기획 =====\n" + plan_files(work), True)]
    author_items = []
    compact_failed = False
    for n in range(start, end + 1):
        arc = arc_of(state, n)
        if arc["번호"] not in state.get("arcs_done", []):
            raise Stopped(f"{n}화가 속한 아크 {arc['번호']}의 회차표가 아직 없습니다. arcs를 먼저 돌리세요.")
        if n in rows_missing(work, arc):       # 엉뚱한 회차표로 쓰지 않게, 그 화의 줄이 없으면 멈춘다
            raise Stopped(f"아크 {arc['번호']}의 회차표에 {n}화 줄이 없습니다. 아크 범위와 회차표 번호가 어긋났습니다.")
        table = read(work / "설계" / f"아크{arc['번호']:02d}_회차표.md")
        if not compact_failed:                 # 오래된 회차의 장부를 줄인다. 실패해도 집필은 줄이지 않은 장부로 이어 간다
            try:
                장부압축.compact_due(c, work, n - 1)
            except Stopped as e:
                compact_failed = True
                report(work, "장부 압축 실패", f"{n}화 앞에서 장부를 줄이지 못했습니다. 다음 실행 때 다시 합니다.\n{str(e)[:300]}")
        ledger = 장부압축.view(work) or read(ledger_p) or "(비어 있음)"
        prev_p = episode_path(work, n - 1)
        prev_text = read(prev_p) if prev_p else "(첫 회차)"
        ctx = (f"===== 장부(확정 사실) =====\n{ledger}\n\n"
               f"===== 지난 회차 요약 =====\n{read(summ_p) or '(없음)'}\n\n"
               f"===== 이번 아크 회차표 =====\n{table}\n\n===== 직전 회차 전문 =====\n{prev_text}")
        print(f"{n}화")
        draft = c.call(f"draft{n}화", sys_write, (ctx,
                       f"{n}화를 써라. 회차표의 {n}화 줄이 정한 사건을 쓰고, 장부와 모순되지 않게 한다. "
                       "이미 쓴 회차(장부·직전 회차)와 회차표의 세부가 다르면 이미 쓴 쪽을 지키면서 그 줄이 맡은 사건의 "
                       "결과를 이룬다. 기획의 회차 번호가 회차표와 다르면 회차표를 따른다. "
                       "장부의 '아는 인물'(그 사실 항목과 뒤 회차의 '알게 됨' 항목을 합친 것)에 없는 인물은 그 사실을 "
                       "아는 듯 말하지 않고, '짐작'은 사실처럼 서술하지 않으며, "
                       "'작가미결'은 이 화에서 확정하지 않는다. "
                       "공백·부호 제외 3,000자를 넘긴 뒤 자연스러운 지점에서 끊는다. 회차 끝 규칙을 지킨다. "
                       f"첫 줄은 '{n}화. 제목', 둘째 줄은 빈 줄, 그다음 본문. 원고 외의 말은 쓰지 않는다."
                       + tail_rules(work)),
                       effort=WRITE_EFFORT, model=WRITE_MODEL)
        title = draft.strip().splitlines()[0].strip()
        name = re.sub(r"^\d+화\.?\s*", "", title)
        safe = re.sub(r'[\\/:*?"<>|]', "", name)[:50] or "제목 없음"
        old = episode_path(work, n)
        if old:                                # 같은 화를 다시 쓰는 경우: 지우지 않고 옮겨 둔다
            keep = work / "_자동" / "이전원고" / (datetime.datetime.now().strftime("%Y%m%d_%H%M%S_") + old.name)
            keep.parent.mkdir(parents=True, exist_ok=True)
            old.replace(keep)
        path = work / "원고" / f"{n:03d}화. {safe}.txt"
        write(path, draft)
        lint_out, lint_st = run_lint(path)
        log_draft_check(work, n, "초고", lint_st)
        review_focus = "\n\n[특히 볼 것 — 집필자에게 준 문체 핵심과 같다]\n" + "\n".join(f"- {x}" for x in TAIL_CORE)
        review_ask = (f"{ctx}\n\n===== 검수할 {n}화 =====\n{draft}\n\n===== 자동 검사 결과 =====\n{lint_out}\n\n"
                      "must_fix: 반드시 고칠 것. 자동 검사 E 항목 포함. 항목마다\n"
                      "- 인용: 검수할 원고에서 문제가 있는 부분을 글자 그대로 복사한다. 원고에 없는 글을 쓰지 않는다.\n"
                      "- 허용범위: 수정자가 바꿔도 되는 구간을 원고에서 글자 그대로 복사한다. 인용을 품어야 하고, 앱은 이 "
                      "구간 밖의 글자가 바뀌면 그 수정을 거절한다. 가장 좁게 잡는다: 오탈자는 그 어절, 어색한 서술은 그 "
                      "문장, 호응 오류는 관련된 두 발화까지, 사건 오류는 바꿔야 할 단락까지.\n"
                      "- 범위이유: 허용범위를 문장보다 넓게 잡았으면 그 이유. 아니면 빈 문자열.\n"
                      "- 문제: 왜 고쳐야 하는지(어긴 규칙·장부 사실).\n"
                      "- 방향: 무엇을 어떻게 바꾸고 무엇은 그대로 둘지.\n"
                      "author_needed: 규칙·기획으로 정할 수 없어 작가만 정할 수 있는 것(대개 비어 있다). "
                      "규칙으로 정할 수 있는 것은 must_fix에 넣는다." + review_focus)
        # 상한을 넘으면 Claude Code가 답을 나눠 이어 쓰고 마지막 조각만 돌려준다(앞쪽 지적이 사라진다). 페이블은 생각까지 2~3만을 쓴다
        rev = c.call(f"review{n}화", sys_review, review_ask, effort="medium", max_tokens=64000, schema=REVIEW_SCHEMA,
                     model=REVIEW_MODEL)
        fixes = [dict(f, 출처="Claude") for f in rev["must_fix"]]
        author_needed = list(rev["author_needed"])
        gptrev = c.gpt_call(f"review{n}화", "\n\n".join(t for t, _ in sys_review), review_ask, schema=REVIEW_SCHEMA)
        if gptrev:
            fixes += [dict(f, 출처="GPT") for f in gptrev.get("must_fix", [])]
            author_needed += [f"[GPT] {x}" for x in gptrev.get("author_needed", [])]
        final = draft
        if fixes:
            final, status, pending, extra_all = draft, {}, {k: "" for k in range(1, len(fixes) + 1)}, []
            for rnd in (1, 2):           # 2회차는 남은 번호만, 1회차 반영본을 기준으로 다시 받는다
                allowed = set(pending)
                todo = fixes_text(fixes, allowed)
                if rnd == 2:
                    todo += "\n\n===== 앞 처리에서 남은 이유 =====\n" + "\n".join(
                        f"- 지적 {k}: {why}" for k, why in sorted(pending.items()))
                out = c.call(f"revise{n}화" + ("" if rnd == 1 else "-재"), sys_write, (ctx,
                             f"===== 현재 작업본 =====\n{final}\n\n===== 처리할 지적 (번호) =====\n{todo}\n\n"
                             "위 번호마다 빠짐없이 '처리' 항목을 하나씩 낸다(위에 없는 번호는 내지 않는다). 원고 전체를 다시 쓰지 않는다.\n"
                             "- 결과 '적용': 원문과 교체를 채운다. 원문은 현재 작업본에서 글자·띄어쓰기·줄바꿈까지 그대로 복사한 "
                             "연속 구간이고 작업본에서 정확히 한 곳과만 일치해야 한다. 원문과 교체를 비교해 실제로 바뀌는 글자는 "
                             "그 지적의 허용범위 안에만 있어야 한다(앱이 글자 단위로 대조해 밖이면 거절한다). 지적과 상관없는 말·대사·"
                             "사건은 원문 그대로 남긴다.\n"
                             "- 결과 '중복': 다른 지적과 같은 것을 가리킬 때. 중복대상에 실제로 적용한 번호를 적는다.\n"
                             "- 결과 '불필요': 비결함 목록·작가 승인 견본·규칙에 비추어 원문을 살려야 할 때. 이유에 그 근거를 적는다.\n"
                             "- 쓰지 않는 칸은 빈 문자열, 중복대상은 0.\n"
                             "두 검수자의 지적이 서로 어긋나면 규칙과 장부에 맞는 쪽을 적용하고 다른 쪽은 '불필요'로 이유를 적는다."
                             + tail_rules(work)), effort=WRITE_EFFORT, max_tokens=32000, schema=REVISE_SCHEMA,
                             model=WRITE_MODEL)
                final, pending, extra = resolve_fixes(final, fixes, out.get("처리", []), allowed, status)
                extra_all += extra
                print(f"  수정 {rnd}회차: 처리 {len(allowed) - len(pending)} / 남음 {len(pending)}"
                      + (f" / 허용 안 된 응답 {len(extra)}" if extra else ""), flush=True)
                if not pending:
                    break
            with (work / "_자동" / "수정기록.jsonl").open("a", encoding="utf-8") as f:
                f.write(json.dumps({"화": n, "지적수": len(fixes),
                                    "처리": {str(k): v[0] for k, v in sorted(status.items())},
                                    "남음": {str(k): v for k, v in sorted(pending.items())}}, ensure_ascii=False) + "\n")
            if pending or extra_all:
                report(work, f"{n}화 수정 미완", "\n".join(
                    [f"- 지적 {k} [{fixes[k - 1].get('출처')}] «{fixes[k - 1]['인용'][:80]}» → {why}"
                     for k, why in sorted(pending.items())] + [f"- {x}" for x in extra_all]))
            if final != draft:
                write(path, final)
            log_draft_check(work, n, "수정후", run_lint(path)[1])
        led_sys = [("너는 연재 장부 관리자다. 원고에 드러난 사실만 짧게 기록한다.", False)]
        led_rules = ("- 대상: 인물·물건·장소·세력 이름. 이미 장부에 있는 사실의 전달이면 그 사실의 대상 이름을 그대로 쓴다.\n"
                     "- 내용: 바뀐 것은 '이전 값 → 새 값'으로(이전 상태가 이 화까지 유효했다는 뜻이 된다).\n"
                     "- 근거: 이 화 원고에서 그 사실이 드러난 구절을 글자 그대로 복사한다(앱이 원고와 대조해 없으면 버린다).\n"
                     "- 아는인물: 작중에서 이 사실을 직접 보거나 들은 인물(독자만 아는 서술이면 '독자만').\n"
                     "- 상태: 확정 / 짐작(인물의 추정·거짓말·소문. '아마 ~일 거야' 같은 말은 확정이 아니다) / "
                     "작가미결(원고가 정하지 않고 넘긴 것).\n")
        led = c.call(f"ledger{n}화", led_sys,
                     f"===== 현재 장부 =====\n{ledger}\n\n===== {n}화 (채택본) =====\n{final}\n\n"
                     "사실: 이 화에서 새로 확정되거나 바뀐 것만(인물 이름·관계·소속·부상·말투, 능력 수치, 물건·잔량, "
                     "장소, 돈, 날짜, 떡밥의 생김·회수). 장부에 이미 있는 것은 다시 쓰지 않는다. 한 항목에 하나.\n"
                     "단, 이미 장부에 있는 사실이라도 이 화에서 새 인물이 직접 보거나 전해 들었으면 그것도 이 화의 변화로 "
                     "적는다: 내용='○○가 알게 됨(직접 봄 / △△에게 들음): 사실', 아는인물=새로 안 인물.\n"
                     + led_rules + "요약: 이 화에서 일어난 일 한 줄.",
                     effort="low", max_tokens=8000, schema=LEDGER_SCHEMA)
        ok_facts, bad = check_facts(final, led["사실"])
        if bad:                                # 근거를 원고에서 못 찾은 항목만 다시 뽑는다
            again = c.call(f"ledger{n}화-재", led_sys,
                           f"===== {n}화 (채택본) =====\n{final}\n\n===== 근거를 원고에서 찾지 못한 항목 =====\n"
                           + "\n".join(ledger_line(x) for x in bad)
                           + "\n\n이 항목들만 다시 낸다. 근거는 위 원고에서 글자 그대로 복사한다. 원고에서 근거를 찾을 수 "
                             "없는 항목은 내지 않는다.\n" + led_rules + "요약: 빈 문자열.",
                           effort="low", max_tokens=8000, schema=LEDGER_SCHEMA)
            ok2, bad = check_facts(final, again["사실"])
            ok_facts += ok2
        if bad:                                # 그래도 못 찾으면 확정 장부에 넣지 않고 보류
            hold = work / "설정" / "장부_보류.md"
            write(hold, (read(hold) or "# 장부 보류 (근거를 원고에서 확인하지 못함, 집필 입력에 안 들어감)\n")
                  + f"\n## {n}화\n" + "\n".join(ledger_line(x) for x in bad) + "\n")
            report(work, f"{n}화 장부 보류", f"근거를 원고에서 찾지 못한 {len(bad)}항목을 설정\\장부_보류.md로 뺐습니다.")
        facts = "\n".join(ledger_line(x) for x in ok_facts) or "- 없음"
        write(ledger_p, (read(ledger_p) or "# 장부 (회차별 확정 사실)\n") + f"\n## {n}화\n{facts}\n")
        with (work / "설정" / "장부.jsonl").open("a", encoding="utf-8") as f:
            for x in ok_facts:
                f.write(json.dumps({"화": n, **x}, ensure_ascii=False) + "\n")
        write(summ_p, (read(summ_p) + "\n" if read(summ_p) else "") + f"- {n}화: {led['요약']}")
        if author_needed:
            author_items += [f"- {n}화: {x}" for x in author_needed]
        state["written"] = n
        save_state(work, state)
        if n == arc["끝화"]:
            report(work, f"아크 {arc['번호']} 집필 끝 ({arc['시작화']}~{n}화)",
                   "\n".join(author_items) or "작가가 정할 것 없음.")
            author_items = []
    if author_items:
        report(work, f"집필 {start}~{end}화", "\n".join(author_items))
    print(f"집필 끝: {start}~{end}화")


# ----------------------------------------------------------------- 상태
def load_state(work):
    p = work / "_자동" / "상태.json"
    return json.loads(read(p)) if p.exists() else {}


def save_state(work, state):
    write(work / "_자동" / "상태.json", json.dumps(state, ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["plan", "feedback", "arcs", "write", "all", "cost", "gpt-models"])
    ap.add_argument("--work", default="_", help="작품 폴더 이름(집필시스템\\작품\\<이름>)")
    ap.add_argument("--theme")
    ap.add_argument("--episodes", type=int, default=220)
    ap.add_argument("--from", dest="start", type=int)
    ap.add_argument("--to", dest="end", type=int)
    ap.add_argument("--budget", type=float, help="이번 실행 포함 누적 달러 상한")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--engine", choices=["api", "claude-code"],
                    help="api: API 크레딧 / claude-code: 구독 사용량(Claude Code 명령줄). 없으면 .env의 ENGINE, 그것도 없으면 api")
    a = ap.parse_args()
    work = Path(a.work) if Path(a.work).is_absolute() else SYS_DIR / "작품" / a.work
    work.mkdir(parents=True, exist_ok=True)
    if a.cmd == "gpt-models":
        import openai
        ids = sorted(m.id for m in openai.OpenAI(api_key=load_env("OPENAI_API_KEY")).models.list())
        print("\n".join(i for i in ids if i.startswith(("gpt", "o"))))
        return
    if a.cmd == "cost":
        print(f"누적 비용: {Caller(work, None, dry_run=True).spent:.2f}달러")
        lp = work / "_자동" / "비용.jsonl"
        if lp.exists():
            sub = [json.loads(x) for x in read(lp).splitlines() if '"claude-code"' in x]
            if sub:
                print(f"구독 호출 {len(sub)}번 (청구 없음, API였다면 약 {sum(x['환산usd'] for x in sub):.2f}달러)")
        p = draft_log_path(work)
        if p.exists():                         # 프롬프트판별 초고 품질(자동 검사에 걸린 평균 개수)
            agg = {}
            for line in read(p).splitlines():
                r = json.loads(line)
                if r.get("검사") == "미실행":
                    continue
                k = (r.get("프롬프트판", "?"), r["단계"])
                a_ = agg.setdefault(k, [0, 0, 0, 0])
                a_[0] += 1; a_[1] += len(r["수치미달"]); a_[2] += r["E"]; a_[3] += r["W"]
            print("\n초고 품질 (화당 평균) | 프롬프트판 | 단계 | 화수 | 수치 미달 | E | W")
            for (ver, st), (k_, f_, e_, w_) in agg.items():
                print(f"  {ver} | {st} | {k_} | {f_/k_:.1f} | {e_/k_:.1f} | {w_/k_:.1f}")
        return
    engine = a.engine or load_env("ENGINE") or "api"
    print(f"엔진: {'구독(Claude Code)' if engine == 'claude-code' else 'API 크레딧'}", flush=True)
    c = Caller(work, a.budget, dry_run=a.dry_run, engine=engine)
    try:
        if a.cmd in ("plan", "all"):
            cmd_plan(c, work, a.theme)
        if a.cmd == "feedback" or (a.cmd == "all" and read(work / "피드백.md").strip()):
            cmd_feedback(c, work)
        if a.cmd in ("arcs", "all"):
            cmd_arcs(c, work, a.episodes, a.end)
        if a.cmd in ("write", "all"):
            cmd_write(c, work, a.start, a.end)
    except (BudgetExceeded, Stopped) as e:
        report(work, "중단", str(e))
        print("중단:", e)
        sys.exit(2)
    print(f"누적 비용: {c.spent:.2f}달러")


if __name__ == "__main__":
    main()
