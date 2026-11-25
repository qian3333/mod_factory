import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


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


class ChatProvider:
    def __init__(self, base_url, model, api_key, timeout):
        base_url = base_url.strip().rstrip("/")
        url = urlsplit(base_url)
        if not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError("API Base URL 必须包含主机，且不能包含凭据、查询参数或片段。")
        if url.scheme != "https" and (
            url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1", "::1"}
        ):
            raise ValueError("远程模型服务使用 HTTPS。本机模型服务可使用 HTTP。")
        self.url = base_url if base_url.endswith("/chat/completions") else base_url + "/chat/completions"
        self.model = model.strip()
        self.api_key = api_key
        self.timeout = timeout
        self.opener = build_opener(NoRedirect())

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
