#!/usr/bin/env python
"""DeepSeekClient — 让 DeepSeek 顶替 Jev 回答 Tree B 的三个预测问题。

## 为什么这样接

`JevEditorialEngine` 只要求 client 实现**一个方法**：

    system_one(payload, questions, model=...) -> 响应

引擎自己负责：从 ``state`` 投影 Tree A、生成候选、拼题面、解析答案、合成 KEEP/SWITCH、
过守卫。**换脑子这件事不碰引擎一行。**

因此 ``rule`` / ``jev`` / ``deepseek`` 三条臂里，
**后两条用的是同一个引擎类**，唯一差别是注入的 client —— 实验变量干净。

## 防作弊（本模块的责任）

引擎交给我们的 ``payload`` 已经只含 ≤T 的信息（``_build_ask`` 里显式过滤
``ev.tick <= state.tick``）。本模块**只做两件事**保护这一点：

1. **不添加任何信息**：prompt = payload + questions，一个字不多
2. **把 prompt 正文哈希出来**（``sha256``）并随响应返回 → 写进决策日志 →
   事后可机械复核「两臂在同一 tick 收到的题面是否同源」以及「题面是否只含 ≤T」

## 与 Jev 的公平性边界（必须写在报告里）

- **相同**：同一份 ``payload``、同一组 ``questions``、同一套守卫与权重、同一条时序
- **不同**：Jev 走 TypeSafe 的结构化问答接口；DeepSeek 走自然语言 prompt + JSON 输出。
  这是**接口形态的差异**，无法消除 —— 报告里必须写明，不能把差异全归给"模型能力"。

用法::

    from deepseek_client import DeepSeekClient
    client = DeepSeekClient(model="deepseek-chat")
    resp = client.system_one(payload, questions, model="deepseek-chat")
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Mapping

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"
TIMEOUT_S = 120

SYSTEM_PROMPT = (
    "You are a professional CS2 broadcast observer (OB). You answer questions about "
    "which player's POV the camera should follow.\n"
    "\n"
    "You are given the world state as of tick T. Everything you receive is information "
    "available AT OR BEFORE T. You must not assume, invent, or reason from anything that "
    "happens AFTER T. You are making a PREDICTION about what is worth watching next, "
    "not recalling an outcome.\n"
    "\n"
    "Answer in strict JSON. No prose, no markdown fences. Keys must be exactly the "
    "question ids given to you."
)


def _load_env_key() -> str | None:
    """从 ~/.hermes/.env 读 DEEPSEEK_API_KEY（不打印、不外传）。"""
    if os.environ.get("DEEPSEEK_API_KEY"):
        return os.environ["DEEPSEEK_API_KEY"]
    p = Path.home() / ".hermes/.env"
    if not p.exists():
        return None
    m = re.search(r'^\s*(?:export\s+)?DEEPSEEK_API_KEY\s*=\s*(.+)$',
                  p.read_text(encoding="utf-8", errors="replace"), re.M)
    if not m:
        return None
    return m.group(1).strip().strip('"').strip("'") or None


def _render_questions(questions: Mapping[str, Mapping[str, Any]]) -> str:
    """把题面摊平成人类可读的一段（Jev 走结构化接口，这里是等价的自然语言形式）。"""
    lines: list[str] = []
    for qid, spec in questions.items():
        t = spec.get("type")
        lines.append(f"\n### Question id: {qid}   (type: {t})")
        instr = spec.get("instructions")
        if instr:
            lines.append(str(instr))
        crit = spec.get("criteria")
        if crit:
            lines.append("Criteria / levels:")
            for c in crit:
                lines.append(f"  - {json.dumps(c, ensure_ascii=False) if not isinstance(c, str) else c}")
        if t == "choice":
            lines.append('Answer shape: {"choice": "<player name>", "confidence": 0.0-1.0, '
                         '"probabilities": {"<player name>": 0.0-1.0, ...}}')
        elif t == "score":
            lines.append('Answer shape: {"score": 0.0-1.0, "confidence": 0.0-1.0}')
        elif t == "noul":
            lines.append('Answer shape: {"noul": 0.0-1.0}')
    return "\n".join(lines)


def build_prompt(payload: Mapping[str, Any], questions: Mapping[str, Mapping[str, Any]]) -> str:
    """prompt 正文 = payload + questions，不加任何其它信息。"""
    return (
        "## World state at tick T (everything here is at or before T)\n"
        + json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
        + "\n\n## Questions\n"
        + _render_questions(questions)
        + "\n\n## Output\nReturn ONE JSON object keyed by question id. "
          "Example: {\"<qid>\": {...}, ...}. Nothing else."
    )


def prompt_sha256(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


def _extract_json(text: str) -> dict:
    """容忍 ```json 围栏与前后废话。"""
    s = text.strip()
    s = re.sub(r"^```(?:json)?\s*", "", s)
    s = re.sub(r"\s*```$", "", s)
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        pass
    i, j = s.find("{"), s.rfind("}")
    if i >= 0 and j > i:
        return json.loads(s[i:j + 1])
    raise ValueError(f"模型没返回可解析的 JSON：{text[:200]!r}")


class DeepSeekError(RuntimeError):
    pass


class DeepSeekClient:
    """实现引擎需要的 ``system_one``；复用 Jev 的引擎主干。"""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str = DEFAULT_BASE_URL,
        model: str = DEFAULT_MODEL,
        temperature: float = 0.0,
        timeout_s: int = TIMEOUT_S,
        max_tokens: int = 2048,
    ) -> None:
        key = api_key or _load_env_key()
        if not key:
            raise DeepSeekError("找不到 DEEPSEEK_API_KEY（环境变量或 ~/.hermes/.env）")
        self._key = key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.temperature = temperature
        self.timeout_s = timeout_s
        self.max_tokens = max_tokens
        # 审计用：最近一次调用的 prompt 哈希
        self.last_prompt_sha256: str | None = None
        self.last_usage: dict | None = None

    # --- 引擎唯一需要的方法 -------------------------------------------------
    def system_one(
        self,
        payload: Mapping[str, Any],
        questions: Mapping[str, Mapping[str, Any]],
        model: str | None = None,
    ) -> dict:
        prompt = build_prompt(payload, questions)
        self.last_prompt_sha256 = prompt_sha256(prompt)

        body = {
            "model": model or self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "response_format": {"type": "json_object"},
        }
        req = urllib.request.Request(
            f"{self.base_url}/v1/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + self._key},
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as r:
                data = json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise DeepSeekError(f"HTTP {e.code}: {e.read()[:300]!r}") from None
        except Exception as e:  # noqa: BLE001
            raise DeepSeekError(f"{type(e).__name__}: {e}") from None

        self.last_usage = data.get("usage")
        content = data["choices"][0]["message"]["content"]
        answers = _extract_json(content)

        # 归一到引擎期望的三个桶（_lookup_answer / _parse_judgment 读的就是这些）
        out: dict[str, Any] = {"choices": {}, "scores": {}, "nouls": {},
                               "model": data.get("model") or (model or self.model),
                               "prompt_sha256": self.last_prompt_sha256,
                               "usage": self.last_usage}
        bucket_of = {"choice": "choices", "score": "scores", "noul": "nouls"}
        for qid, spec in questions.items():
            t = str(spec.get("type"))
            bucket = bucket_of.get(t)
            if bucket is None:
                continue
            ans = answers.get(qid)
            if ans is None:
                raise DeepSeekError(f"模型漏答 {qid!r}（type={t}）")
            if not isinstance(ans, Mapping):
                raise DeepSeekError(f"{qid!r} 的答案不是对象：{ans!r}")
            out[bucket][qid] = dict(ans)
        return out

    def close(self) -> None:
        self._key = ""


if __name__ == "__main__":  # 冒烟：用最小题面测通
    q = {
        "B1_pov_choice": {"type": "choice",
                          "instructions": "Which POV best expresses the primary event?",
                          "criteria": ["A", "B"]},
        "B2_score_A": {"type": "score", "instructions": "Score(A): value of following A.",
                       "criteria": ["0=low", "1=high"]},
        "B3_noul_B": {"type": "noul", "instructions": "Noul(A→B): worth leaving A for B?"},
    }
    p = {"tick": 17416, "current_pov": "A", "candidates": ["A", "B"],
         "recent_events": [{"tick": 17400, "type": "weapon_fire", "player_id": "B"}]}
    c = DeepSeekClient()
    r = c.system_one(p, q)
    print("prompt sha256:", r["prompt_sha256"])
    print("usage:", r["usage"])
    print(json.dumps({k: r[k] for k in ("choices", "scores", "nouls")},
                     ensure_ascii=False, indent=1)[:900])
