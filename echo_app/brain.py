"""Grok (xAI) client + tool-calling agent loop. API key sirf yahan se Authorization header me jaati hai."""
from __future__ import annotations

import json
import logging
import time
from typing import Callable

import requests

log = logging.getLogger("echo.brain")


class LLMError(RuntimeError):
    pass


def _provider_msg(r: requests.Response) -> str:
    try:
        j = r.json()
        e = j.get("error", j)
        return f"{r.status_code}: {e.get('message', e) if isinstance(e, dict) else e}"
    except Exception:
        return f"{r.status_code}: {r.text[:200]}"


class Grok:
    def __init__(self, cfg):
        self.cfg = cfg
        self._effort = cfg.xai_reasoning     # model support na kare to apne aap hat jata hai
        self.last_ms = 0
        self._session = requests.Session()   # connection reuse = har call par handshake nahi

    @property
    def ready(self) -> bool:
        return self.cfg.grok_ready

    def _post(self, path: str, body: dict) -> dict:
        if not self.ready:
            raise LLMError("Grok key set nahi hai. .env me XAI_API_KEY daalo.")
        last, code = None, None
        hints = {401: "API key galat ya expire hai", 402: "credits khatam hain",
                 403: "credits/billing khatam hain ya key ko permission nahi", 429: "limit ya credits khatam hain"}
        for attempt in range(3):
            try:
                t0 = time.time()
                r = self._session.post(f"{self.cfg.xai_base}{path}",
                                  headers={"Authorization": f"Bearer {self.cfg.xai_key}", "Content-Type": "application/json"},
                                  json=body, timeout=90)
            except requests.RequestException as e:
                last = f"network: {e.__class__.__name__}"
                time.sleep(1.2 * (attempt + 1))
                continue
            if r.status_code == 200:
                self.last_ms = int((time.time() - t0) * 1000)
                return r.json()
            last = _provider_msg(r)
            code = r.status_code
            if r.status_code == 400 and "reasoning" in last.lower() and self._effort:
                self._effort = ""
                body.pop("reasoning_effort", None)
                continue
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(1.5 * (attempt + 1))
                continue
            break
        hint = hints.get(code)
        raise LLMError(f"Grok request fail{' - ' + hint if hint else ''} ({last}). .env me nayi XAI_API_KEY daalke Echo restart karo.")

    # ---- chat/completions ----
    def _chat(self, messages, tools, temperature):
        body = {"model": self.cfg.xai_model, "messages": messages, "temperature": temperature}
        if self._effort:
            body["reasoning_effort"] = self._effort
        if tools:
            body["tools"] = [{"type": "function", "function": t} for t in tools]
            body["tool_choice"] = "auto"
        j = self._post("/chat/completions", body)
        try:
            m = j["choices"][0]["message"]
        except (KeyError, IndexError):
            raise LLMError("Grok ka jawab samajh nahi aaya")
        return {"content": m.get("content") or "", "tool_calls": m.get("tool_calls") or []}

    # ---- responses ----
    @staticmethod
    def _to_responses_input(messages):
        items = []
        for m in messages:
            role = m["role"]
            if role == "tool":
                items.append({"type": "function_call_output", "call_id": m["tool_call_id"], "output": m["content"]})
            elif role == "assistant" and m.get("tool_calls"):
                if m.get("content"):
                    items.append({"role": "assistant", "content": m["content"]})
                for tc in m["tool_calls"]:
                    items.append({"type": "function_call", "call_id": tc["id"],
                                  "name": tc["function"]["name"], "arguments": tc["function"]["arguments"]})
            else:
                items.append({"role": role, "content": m["content"]})
        return items

    def _responses(self, messages, tools, temperature):
        body = {"model": self.cfg.xai_model, "input": self._to_responses_input(messages), "store": False,
                "temperature": temperature}
        if self._effort:
            body["reasoning"] = {"effort": self._effort}
        if tools:
            body["tools"] = [{"type": "function", **t} for t in tools]
        j = self._post("/responses", body)
        text, calls = "", []
        for item in j.get("output", []):
            if item.get("type") == "message":
                for part in item.get("content", []):
                    if part.get("type") in ("output_text", "text"):
                        text += part.get("text", "")
            elif item.get("type") == "function_call":
                calls.append({"id": item.get("call_id") or item.get("id"), "type": "function",
                              "function": {"name": item["name"], "arguments": item.get("arguments") or "{}"}})
        if not text and isinstance(j.get("output_text"), str):
            text = j["output_text"]
        return {"content": text, "tool_calls": calls}

    def complete(self, messages, tools=None, temperature=0.4) -> dict:
        if self.cfg.xai_style == "responses":
            return self._responses(messages, tools, temperature)
        return self._chat(messages, tools, temperature)


class Agent:
    """Model tool maange -> hum chalayein -> result wapas -> jab tak final text na aaye."""

    def __init__(self, grok: Grok):
        self.grok = grok

    def run(self, messages: list[dict], tool_schemas: list[dict], call_tool: Callable[[str, dict], str],
            max_steps: int = 8, should_stop: Callable[[], bool] | None = None,
            on_tool: Callable[[str, dict, str], None] | None = None,
            is_info: Callable[[str], bool] | None = None, on_say: Callable[[str], None] | None = None) -> str:
        msgs = list(messages)
        for _ in range(max_steps):
            if should_stop and should_stop():
                return "(roka gaya)"
            out = self.grok.complete(msgs, tool_schemas)
            calls = out["tool_calls"]
            if not calls:
                return out["content"].strip() or "Ho gaya."
            msgs.append({"role": "assistant", "content": out["content"] or None, "tool_calls": calls})
            content = (out["content"] or "").strip()
            # Action tools (info nahi): model ka chhota vaakya turant bolo aur doosra LLM round-trip bacha lo
            quick = bool(content) and is_info is not None and not any(is_info(tc["function"]["name"]) for tc in calls)
            if quick and on_say:
                on_say(content)
            results = []
            for tc in calls:
                name = tc["function"]["name"]
                try:
                    args = json.loads(tc["function"].get("arguments") or "{}")
                    if not isinstance(args, dict):
                        raise ValueError("args object hona chahiye")
                except ValueError as e:
                    result = f"Error: arguments valid JSON nahi: {e}"
                    args = {}
                else:
                    result = call_tool(name, args)
                result = str(result)[:4000]
                results.append(result)
                if on_tool:
                    on_tool(name, args, result)
                msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": result})
            if quick and not any(r.startswith(("CONFIRMATION_REQUIRED", "Error", "fail")) for r in results):
                return content
        return "Kaam bahut lamba ho gaya, beech me ruk gaya. Thoda chhota karke bolo."


def one_shot(grok: Grok, system: str, user: str) -> str:
    return grok.complete([{"role": "system", "content": system}, {"role": "user", "content": user}], None, 0.2)["content"]
