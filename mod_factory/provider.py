import json
import os
import re
import time
import uuid
from datetime import timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPException, HTTPResponse, IncompleteRead
from socket import gaierror
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


class ProviderError(Exception):
    def __init__(self, message, kind="response", retry_after=None, *, allow_retry=True):
        super().__init__(message)
        self.kind = kind
        self.retry_after = retry_after
        self.allow_retry = allow_retry

    def failure(self):
        result = {"kind": self.kind, "message": str(self)}
        if self.kind == "temporary":
            result["retry_at"] = time.time() + retry_delay(self.retry_after)
        return result


def retry_delay(value):
    if value:
        try:
            seconds = int(value)
            if seconds > 253402300799:
                # 无法表示为公历时间的等待值不应造成溢出或立即重发。
                return 60
            return max(0, seconds)
        except (TypeError, ValueError):
            try:
                date = parsedate_to_datetime(value)
                return max(0, date.replace(tzinfo=date.tzinfo or timezone.utc).timestamp() - time.time())
            except (TypeError, ValueError, OverflowError, AttributeError):
                pass
    return 1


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


def supports_fast_retry(endpoint, model):
    return model == "deepseek-flash" and endpoint in {
        "https://api.deepseek.com/chat/completions", "https://api.deepseek.com/v1/chat/completions",
    }


def read_response(response, deadline):
    """在每次读取后检查总等待时间，避免服务持续发空格让连接一直不超时。"""
    limit = 2_000_001
    if not isinstance(response, HTTPResponse):
        return response.read(limit)
    data = bytearray()
    while len(data) < limit:
        if time.monotonic() >= deadline:
            raise TimeoutError
        block = response.read1(min(limit - len(data), 65536))
        if not block:
            break
        data.extend(block)
        if response.length == 0:
            break
    return bytes(data)


def saved_keys(config):
    keys = dict(config.get("api_keys", {}))
    if config.get("apikey") and config.get("url"):
        try:
            endpoint = endpoint_url(config["url"])
        except ValueError:
            return keys
        keys[endpoint] = config["apikey"].strip()
    return keys


def credentials(url, config, *, explicit_url=None):
    endpoint = endpoint_url(url)
    override = os.environ.get("MOD_FACTORY_API_KEY")
    # A URL saved by the workbench is mutable. Only an explicit binding can authorize an environment key.
    bound = os.getenv("MOD_FACTORY_BASE_URL") or explicit_url
    if override is not None and bound and endpoint_url(bound) == endpoint:
        key = override.strip() or None
        return key, "environment" if key else "none"
    key = saved_keys(config).get(endpoint) or None
    return key, "saved" if key else "none"


def endpoint_key(url, config, *, explicit_url=None):
    return credentials(url, config, explicit_url=explicit_url)[0]


def probe_model(provider):
    if model_json(provider.complete('只返回 JSON 对象 {"ok":true}。', {})) != {"ok": True}:
        raise ProviderError("模型已响应，但返回结果不符合探测格式。")


class ChatProvider:
    retry_network = False

    def __init__(self, base_url, model, api_key, timeout, *, usage_root=None, fast_retry=False, disable_thinking=False):
        self.usage_root = usage_root
        self.url = endpoint_url(base_url)
        self.model = model.strip()
        if fast_retry and not supports_fast_retry(self.url, self.model):
            raise ValueError("当前模型不支持关闭思考后重试。请使用普通恢复。")
        self.fast_retry = fast_retry
        self.disable_thinking = disable_thinking and supports_fast_retry(self.url, self.model)
        self.api_key = api_key
        self.timeout = timeout
        self.events = []
        proxy = ProxyHandler({}) if urlsplit(self.url).hostname in LOOPBACK_HOSTS else ProxyHandler()
        self.opener = build_opener(NoRedirect(), proxy)

    def complete(self, system, context):
        try:
            return self._attempt(system, context, 1)
        except ProviderError as error:
            if (error.kind != "temporary" or not error.allow_retry
                    or not (self.retry_network or self.usage_root)):
                raise
            delay = retry_delay(error.retry_after)
            if delay > 5:
                raise
            time.sleep(delay)
        return self._attempt(system, context, 2)

    def before_request(self):
        if check := getattr(self, "pause_check", None):
            check()

    def _attempt(self, system, context, number):
        self.before_request()
        if self.usage_root:
            from pathlib import Path
            from .workbench_limits import account, reserve
            reserve(Path(self.usage_root))
        # 只记录服务来源。不记录路径、请求头、密钥和原始响应。
        url = urlsplit(self.url)
        event = {"request_id": uuid.uuid4().hex, "model": self.model, "network_attempt": number,
                 "origin": f"{url.scheme}://{url.netloc}", "started": time.time()}
        if self.disable_thinking:
            event["thinking_disabled"] = True
        elif self.fast_retry and (not self.events or number == 2 and self.events[-1].get("fast_retry")):
            event["fast_retry"] = True
        self.events.append(event)
        start = time.monotonic()
        try:
            result = self._send(system, context, event)
            event["status"] = "received"
            return result
        except ProviderError as error:
            event["status"] = error.kind
            raise
        finally:
            event["elapsed_ms"] = round(1000 * (time.monotonic() - start))
            if self.usage_root:
                account(Path(self.usage_root), event)

    def _send(self, system, context, event):
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
            ],
        }
        if event.get("fast_retry") or event.get("thinking_disabled"):
            body["thinking"] = {"type": "disabled"}
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = Request(self.url, json.dumps(body).encode("utf-8"), headers)
        reading = False
        deadline = time.monotonic() + self.timeout
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                reading = True
                raw = read_response(response, deadline)
                # read(n) 对 Content-Length 声明的长度不足可能只返回短数据。
                if len(raw) <= 2_000_000 and isinstance(getattr(response, "length", None), int) and response.length > 0:
                    raise IncompleteRead(raw)
        except HTTPError as error:
            event["http_status"] = error.code
            kind = "temporary" if error.code in (408, 429, 500, 502, 503, 504) else "configuration"
            hint = ("请等待模型服务恢复。" if kind == "temporary" else "请检查地址、模型、凭据或额度。")
            raise ProviderError(f"模型服务返回 HTTP {error.code}。{hint}", kind,
                                (error.headers or {}).get("Retry-After")) from None
        except (HTTPException, URLError, TimeoutError, OSError) as error:
            reason = error.reason if isinstance(error, URLError) else error
            if reading or not isinstance(reason, (gaierror, ConnectionRefusedError)):
                # 等待响应头时 POST 也可能已送达。仅明确未连通时才自动重发。
                event["incomplete"] = True
                raise ProviderError("未完整收到模型回复，费用未知。已停止自动重试。继续会重新请求本步骤，可能再次计费。",
                                    "temporary", "0", allow_retry=False) from None
            raise ProviderError("模型服务连接失败。请检查地址、网络和超时设置。", "temporary") from None
        if len(raw) > 2_000_000:
            raise ProviderError("模型服务响应超过 2 MB。")
        try:
            payload = strict_json(raw)
            choice = payload["choices"][0]
            usage = payload.get("usage")
            if isinstance(usage, dict):
                for field in ("prompt_tokens", "completion_tokens", "total_tokens"):
                    if type(usage.get(field)) is int and usage[field] >= 0:
                        event[field] = usage[field]
            if choice.get("finish_reason") in ("stop", "length", "content_filter", "tool_calls", "function_call"):
                event["finish_reason"] = choice["finish_reason"]
            text = choice["message"]["content"]
            if not isinstance(text, str) or not text.strip():
                raise ValueError
        except (AttributeError, TypeError, KeyError, IndexError, ValueError, RecursionError) as error:
            if (supports_fast_retry(self.url, self.model) and "finish_reason" not in event
                    and (not raw.strip() or isinstance(error, (json.JSONDecodeError, UnicodeDecodeError)))):
                event["incomplete"] = True
                raise ProviderError("DeepSeek 返回的内容为空或不完整。已停止自动重试。重新请求可能再次计费。",
                                    "temporary", "0", allow_retry=False) from None
            raise ProviderError("模型服务没有返回 Chat Completions 文本。") from error
        if choice.get("finish_reason") == "length":
            raise ProviderError("模型响应被截断。请检查模型的输出长度设置。")
        return text
