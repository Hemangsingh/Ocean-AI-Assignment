import json
import os
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class ForgeError(Exception):
    pass


class Model:
    def __init__(self, max_requests=220):
        settings = {}
        if Path(".env").is_file():
            for line in Path(".env").read_text(encoding="utf-8-sig").splitlines():
                name, sep, value = line.partition("=")
                if sep and not name.lstrip().startswith("#"):
                    settings[name.strip()] = value.strip().strip('"\'')
        settings.update(os.environ)
        self.base = settings.get("FORGE_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")
        credentials = "GROQ_API_KEY" if self.base == "https://api.groq.com/openai/v1" else "FORGE_API_KEY"
        self.key = settings.get("FORGE_API_KEY") or settings.get(credentials)
        self.name = settings.get("FORGE_MODEL", "openai/gpt-oss-20b")
        self.judge_name = settings.get("FORGE_JUDGE_MODEL") or self.name
        if not self.key and not self.base.startswith(("http://localhost:", "http://127.0.0.1:")):
            raise ForgeError(f"Set {credentials} in the local .env file before running a hosted model.")
        self.limit = max_requests
        self.requests = 0
        self.tokens = 0

    @property
    def batch_size(self):
        if self.base == "https://api.groq.com/openai/v1" and "qwen/qwen3.8-27b" in (self.name, self.judge_name):
            return 3
        return 5

    def ask(self, instructions, data, max_tokens=2400, judge=False):
        model = self.judge_name if judge else self.name
        body = {
            "model": model,
            "messages": [
                {"role": "system", "content": instructions + "\nReturn one JSON object only."},
                {"role": "user", "content": json.dumps(data, ensure_ascii=False)},
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.1,
            "max_completion_tokens": max_tokens,
        }
        if self.base == "https://api.groq.com/openai/v1" and "gpt-oss" in model:
            body.update(reasoning_effort="low")
        elif self.base == "https://api.groq.com/openai/v1" and model == "qwen/qwen3.8-27b":
            body.update(reasoning_effort="none", max_completion_tokens=min(900, max_tokens))
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "ForgeAI/1.0",
        }
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        request = Request(self.base + "/chat/completions", json.dumps(body).encode(), headers)
        for attempt in range(4):
            if self.requests >= self.limit:
                raise ForgeError("Model request budget exhausted.")
            self.requests += 1
            try:
                with urlopen(request, timeout=70) as response:
                    result = json.load(response)
                self.tokens += (result.get("usage") or {}).get("total_tokens", 0)
                content = result["choices"][0]["message"]["content"]
                value = json.loads(content)
                if isinstance(value, dict):
                    return value
            except HTTPError as error:
                if error.code == 400:
                    try:
                        code = json.load(error).get("error", {}).get("code")
                    except (ValueError, AttributeError):
                        code = None
                    if code == "json_validate_failed" and attempt < 3:
                        continue
                if error.code not in {429, 500, 502, 503, 504} or attempt == 3:
                    raise ForgeError(f"Model API returned HTTP {error.code}. Check model access, quota and configuration.") from None
                retry_after = error.headers.get("Retry-After", "")
                delay = float(retry_after) if retry_after.replace(".", "", 1).isdigit() else 2 ** attempt
                if error.code == 429 and delay > 60:
                    raise ForgeError(f"Provider quota unavailable. Retry in about {int(delay + 59) // 60} minutes.") from None
                time.sleep(delay)
                continue
            except (URLError, TimeoutError) as error:
                if attempt == 3:
                    raise ForgeError(f"Model endpoint is unreachable ({error.reason if isinstance(error, URLError) else error}).") from None
                time.sleep(2 ** attempt)
                continue
            except (KeyError, IndexError, TypeError, ValueError):
                pass
        raise ForgeError("The model did not return a valid JSON object after retries.")
