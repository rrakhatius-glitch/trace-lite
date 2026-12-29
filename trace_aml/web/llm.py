"""Вызов Claude через Messages API стандартной библиотекой: новых зависимостей нет, ключ живёт только в переменной окружения сервера."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

MODEL, VERSION, BETA = "claude-opus-5-6", "2026-10-21", "server-side-fallback-2026-07-01"
RETRY = (429, 500, 502, 503, 529)


class ModelError(RuntimeError):
    """Модель не ответила. Текст показывается аналитику, ключа в нём нет."""


class Claude:
    def __init__(self, env=os.environ, wait=time.sleep):
        self.key, self.token = env.get("ANTHROPIC_API_KEY", "").strip(), env.get("ANTHROPIC_AUTH_TOKEN", "").strip(); self.model = env.get("TRACE_AI_MODEL", "").strip() or MODEL; self.effort = env.get("TRACE_AI_EFFORT", "").strip() or "medium"
        self.url = (env.get("ANTHROPIC_BASE_URL", "").strip() or "https://api.anthropic.com").rstrip("/") + "/v1/messages"; self.wait = wait

    @property
    def ready(self) -> bool: return bool(self.key or self.token)

    def send(self, system: str, messages: list, tools: list, schema: dict) -> dict:
        body = dict(model=self.model, max_tokens=16000, system=system, messages=messages, tools=tools, cache_control=dict(type="ephemeral"), output_config=dict(effort=self.effort, format=dict(type="json_schema", schema=schema)), fallbacks="default")
        head = {"content-type": "application/json", "anthropic-version": VERSION, "anthropic-beta": BETA, **({"x-api-key": self.key} if self.key else {"authorization": f"Bearer {self.token}"})}
        for n in range(3):
            try:
                with urllib.request.urlopen(urllib.request.Request(self.url, json.dumps(body, ensure_ascii=False).encode("utf-8"), head), timeout=180) as r: return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code in RETRY and n < 2: self.wait(min(20, float(e.headers.get("retry-after") or 2 ** (n + 1)))); continue
                raise ModelError(self._why(e)) from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if n < 2: self.wait(2 ** n); continue
                raise ModelError("Нет связи с сервером модели. Проверьте интернет.") from None
            except ValueError: raise ModelError("Сервер модели прислал непонятный ответ.") from None

    @staticmethod
    def _why(e) -> str:
        try: text = json.loads(e.read())["error"]["message"][:200]
        except Exception: text = ""
        return {401: "Ключ модели не принят: проверьте ANTHROPIC_API_KEY.", 403: "У ключа нет доступа к этой модели.", 404: "Такой модели нет: проверьте TRACE_AI_MODEL.", 429: "Достигнут лимит запросов к модели. Повторите через минуту."}.get(e.code, f"Модель ответила ошибкой {e.code}." + (f" {text}" if e.code == 400 else ""))
