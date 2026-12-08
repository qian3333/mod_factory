import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


class ProviderError(Exception):
    def __init__(self, message, kind="response", retry_after=None):
        super().__init__(message)
        self.kind = kind
        self.retry_after = retry_after


def strict_json(text):
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"JSON 键重复 {key}")
            result[key] = value
        return result

    def invalid_number(value):
        raise ValueError(f"JSON 包含无效数字 {value}")

    return json.loads(text, object_pairs_hook=unique_pairs, parse_constant=invalid_number)


def model_json(text):
    text = text.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*\n(.*?)\n```", text, re.IGNORECASE | re.DOTALL)
    return strict_json(fenced[1] if fenced else text)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def endpoint_url(base_url):
    base_url = base_url.strip().rstrip("/")
    url = urlsplit(base_url)
    if not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError("模型地址须包含主机。请移除地址中的凭据、查询参数和片段。")
    if url.scheme != "https" and (url.scheme != "http" or url.hostname not in LOOPBACK_HOSTS):
        raise ValueError("远程模型服务使用 HTTPS。本机模型服务可使用 HTTP。")
    return base_url if base_url.endswith("/chat/completions") else base_url + "/chat/completions"


def saved_keys(config):
    keys = dict(config.get("api_keys", {}))
    if config.get("apikey") and config.get("url"):
        try:
            endpoint = endpoint_url(config["url"])
        except ValueError:
            return keys
        keys[endpoint] = config["apikey"].strip()
    return keys


def endpoint_key(url, config):
    endpoint = endpoint_url(url)
    override = os.environ.get("MOD_FACTORY_API_KEY")
    bound = os.getenv("MOD_FACTORY_BASE_URL") or config.get("url") or url
    if override is not None and endpoint_url(bound) == endpoint:
        return override.strip() or None
    return saved_keys(config).get(endpoint) or None


def probe_model(provider):
    if model_json(provider.complete('只返回 JSON 对象 {"ok":true}。', {})) != {"ok": True}:
        raise ProviderError("模型已响应，但返回结果不符合探测格式。")


class ChatProvider:
    def __init__(self, base_url, model, api_key, timeout):
        self.url = endpoint_url(base_url)
        self.model = model.strip()
        self.api_key = api_key
        self.timeout = timeout
        proxy = ProxyHandler({}) if urlsplit(self.url).hostname in LOOPBACK_HOSTS else ProxyHandler()
        self.opener = build_opener(NoRedirect(), proxy)

    def complete(self, system, context):
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
            ],
        }
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = Request(self.url, json.dumps(body).encode("utf-8"), headers)
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                raw = response.read(2_000_001)
        except HTTPError as error:
            kind = "temporary" if error.code in (408, 429, 500, 502, 503, 504) else "configuration"
            raise ProviderError(f"模型服务返回 HTTP {error.code}。请检查地址、模型、凭据或额度。",
                                kind, (error.headers or {}).get("Retry-After")) from None
        except (URLError, TimeoutError, OSError):
            raise ProviderError("模型服务连接失败。请检查地址、网络和超时设置。", "temporary") from None
        if len(raw) > 2_000_000:
            raise ProviderError("模型服务响应超过 2 MB。")
        try:
            choice = strict_json(raw)["choices"][0]
            text = choice["message"]["content"]
            if not isinstance(text, str) or not text.strip():
                raise ValueError
        except (TypeError, KeyError, IndexError, ValueError) as error:
            raise ProviderError("模型服务没有返回 Chat Completions 文本。") from error
        if choice.get("finish_reason") == "length":
            raise ProviderError("模型响应被截断。请检查模型的输出长度设置。")
        return text
