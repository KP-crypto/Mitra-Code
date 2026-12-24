import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import httpx

HOME = Path.home() / ".mitracode"
URLS = {
    "OpenAI": "https://api.openai.com/v1",
    "Anthropic": "https://api.anthropic.com/v1",
    "Gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "DeepSeek": "https://api.deepseek.com/v1",
    "Mistral": "https://api.mistral.ai/v1",
    "Ollama": "http://localhost:11434/v1",
    "Enterprise": "",
}


def timeout_seconds():
    """HTTP timeout from MITRACODE_TIMEOUT (seconds), default 90."""
    raw = os.getenv("MITRACODE_TIMEOUT", "").strip()
    if not raw:
        return 90.0
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(
            "MITRACODE_TIMEOUT must be a positive number of seconds") from None
    if not 0 < value <= 3600:
        raise ValueError(
            "MITRACODE_TIMEOUT must be a positive number of seconds (max 3600)")
    return value


def session_api_key():
    """Ephemeral session-only API key from the environment, never persisted.

    For headless Linux/SSH/DevContainer use without an OS keyring. The key
    is read in memory only and is never written to disk or settings.
    """
    return os.getenv("MITRACODE_API_KEY", "").strip()


def validate(provider, url):
    parsed = urlsplit(url)
    if (not parsed.hostname or parsed.username is not None or parsed.query or parsed.fragment
            or (parsed.scheme != "https" and not (parsed.scheme == "http"
                and parsed.hostname in {"localhost", "127.0.0.1", "::1"}))
            or (provider not in {"Ollama", "Enterprise"} and URLS[provider] != url)):
        raise ValueError("Invalid endpoint")
    policy = os.getenv("MITRACODE_ENDPOINTS")
    if policy and url not in policy.split(","):
        raise PermissionError("Endpoint outside configured policy")


class Gateway:
    def __init__(self, provider, url, model="", key="", transport=None):
        validate(provider, url)
        self.provider, self.url, self.model = provider, url, model
        headers = {}
        if provider == "Anthropic":
            headers = {"anthropic-version": "2023-06-01", "x-api-key": key}
        elif key:
            headers["Authorization"] = "Bearer " + key
        self.client = httpx.Client(headers=headers, timeout=timeout_seconds(), trust_env=False, transport=transport)
        self.tokens = 0

    def request(self, route, payload=None):
        try:
            response = self.client.request("POST" if payload else "GET",
                                           self.url + route, json=payload)
        except httpx.HTTPError:
            raise RuntimeError("Connection failed. Check endpoint and local service.") from None
        if response.status_code in (401, 403):
            raise RuntimeError("Authentication or model access denied")
        if response.status_code == 429:
            raise RuntimeError("Rate limit or quota exceeded")
        if not response.is_success:
            raise RuntimeError(f"Provider HTTP {response.status_code}")
        return response.json()

    def models(self):
        return sorted(item["id"] for item in self.request("/models")["data"]
                      if not re.search("embed|audio|image|whisper|moderation|tts", item["id"], re.I))

    def chat(self, prompt, limit=4096):
        if not re.fullmatch(r"[\w./:@+-]{1,180}", self.model):
            raise ValueError("Invalid model ID")
        anthropic = self.provider == "Anthropic"
        payload = {"model": self.model, "messages": [{"role": "user", "content": prompt}]}
        payload["max_completion_tokens" if self.provider == "OpenAI" else "max_tokens"] = limit
        data = self.request("/messages" if anthropic else "/chat/completions", payload)
        usage = data.get("usage") or {}
        self.tokens += usage.get("total_tokens") or sum(usage.get(k, 0) for k in ("input_tokens", "output_tokens"))
        if anthropic:
            return "".join(b["text"] for b in data["content"] if b["type"] == "text")
        return data["choices"][0]["message"]["content"]


def vault():
    import keyring
    backend = keyring.get_keyring()
    if not type(backend).__module__.startswith(("keyring.backends.SecretService",
            "keyring.backends.macOS", "keyring.backends.Windows", "keyring.backends.kwallet")):
        raise RuntimeError("No supported OS keyring. Configure a secure backend, " 
                           "set MITRACODE_API_KEY for a session-only key, or use Ollama.")
    return backend


def configure(reset=False):
    from prompt_toolkit import prompt
    from prompt_toolkit.shortcuts import radiolist_dialog

    path = HOME / "settings.json"
    if path.exists() and not reset:
        cfg = json.loads(path.read_text())
        identity = cfg.pop("identity")
        key = session_api_key()
        if not key and identity:
            key = vault().get_password("mitracode", identity)
        if not key and cfg.get("provider") not in ("Enterprise", "Ollama"):
            raise RuntimeError(
                "Missing credential. Set MITRACODE_API_KEY for a "
                "session-only key or run mitracode setup")
        return Gateway(**cfg, key=key)

    def choose(title, values):
        choice = radiolist_dialog(title=title, text="Select with Space, then Tab and Enter",
                                  values=[(v, v) for v in values]).run()
        if not choice:
            raise KeyboardInterrupt
        return choice

    provider = choose("Provider", URLS)
    url = URLS[provider]
    if provider in ("Enterprise", "Ollama"):
        url = prompt("Base URL including /v1: ", default=url).rstrip("/")
    validate(provider, url)
    key = session_api_key()
    ephemeral = bool(key)
    if not key:
        key = prompt("API key (blank for local service): ", is_password=True)
    if not key and provider not in ("Enterprise", "Ollama"):
        raise ValueError("API key required")
    gateway = Gateway(provider, url, key=key)
    try:
        models = gateway.models()
    except RuntimeError as error:
        print(error)
        models = []
    model = choose("Chat model", models + ["Manual entry"])
    gateway.model = prompt("Model ID: ") if model == "Manual entry" else model
    gateway.chat("Reply OK", 32)
    identity = provider + "|" + url if key and not ephemeral else ""
    if key and not ephemeral:
        try:
            vault().set_password("mitracode", identity, key)
        except RuntimeError:
            # Headless/no keyring: keep the key session-only, persist nothing.
            identity = ""
            print("No supported OS keyring: API key kept for this session "
                  "only and not saved. Set MITRACODE_API_KEY next time.")
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(provider=provider, url=url, model=gateway.model, identity=identity)))
    tmp.replace(path)
    return gateway
