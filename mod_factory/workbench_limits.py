"""工作台的项目用量。父进程和任务进程在同一项目锁下依次更新。"""
from contextlib import contextmanager
from contextvars import ContextVar

from .provider import ProviderError
from .runner import read_json, write_json


DEFAULTS = {"calls": 60, "tokens": 500_000, "images": 8}
account_scope = ContextVar("hosted_account", default=None)
_pending_image = ContextVar("pending_image", default=None)
MAXIMUM = {"calls": 500, "tokens": 5_000_000, "images": 48}


def limits(values):
    if not isinstance(values, dict) or set(values) != set(DEFAULTS):
        raise ValueError("请设置调用、Token 和补图上限。")
    for key, cap in MAXIMUM.items():
        if type(values[key]) is not int or not (0 if key == "images" else 1) <= values[key] <= cap:
            raise ValueError(f"请检查 {key} 上限。最大值为 {cap}。")
    return dict(values)


def usage(root):
    path = root / "usage.json"
    if path.is_file():
        return read_json(path)
    return {"limits": DEFAULTS.copy(), "calls": 0, "tokens": 0, "images": 0, "unknown": 0,
            "prompt_tokens": 0, "completion_tokens": 0, "priced_calls": 0}


def set_limits(root, values, prices=None):
    record = usage(root)
    record["limits"] = limits(values)
    if prices is not None:
        if not isinstance(prices, dict) or (prices and (
                set(prices) != {"prompt_tokens", "completion_tokens"} or
                any(type(n) not in (float, int) or not 0 <= n <= 1_000_000 for n in prices.values()))):
            raise ValueError("请同时填写每百万输入和输出 Token 的价格，或同时留空。")
        record["prices"] = prices
    write_json(root / "usage.json", record)


def _checked_usage(root, *, image):
    record = usage(root)
    for key, label in (("calls", "模型调用"), ("tokens", "已报告的 Token"), ("images", "补图")):
        if key == "images" and not image:
            continue
        if record[key] >= record["limits"][key]:
            raise ProviderError(f"{label}已达项目上限。请调整用量上限后继续。", "budget")
    return record


@contextmanager
def drawing(root, pause_check):
    """先检查项目额度，直到首个模型请求通过暂停检查才扣补图次数。"""
    pause_check()
    _checked_usage(root, image=True)
    token = _pending_image.set(root)
    try:
        yield
        if _pending_image.get() == root:
            # 本地生成器可以不调用模型。成功返回时只计一次补图。
            pause_check()
            reserve(root, image=True)
    finally:
        _pending_image.reset(token)


def reserve(root, *, image=False):
    include_image = not image and _pending_image.get() == root
    record = _checked_usage(root, image=image or include_image)
    field = "images" if image else "calls"
    if account_scope.get():
        from .hosted_store import model_charge
        today = model_charge(account_scope.get(), field, include_image=include_image)
        if not image:
            record["last_call_day"] = today
    record[field] += 1
    if include_image:
        record["images"] += 1
    if not image:
        # 请求发出前记账。异常退出也不能退回可能已计费的请求。
        record["unknown"] += 1
    write_json(root / "usage.json", record)
    if include_image:
        # 后续的联网重试和内容修正仍须逐次检查并扣模型调用次数。
        _pending_image.set(None)


def account(root, event):
    total = event.get("total_tokens")
    if total is None and {"prompt_tokens", "completion_tokens"} <= event.keys():
        total = event["prompt_tokens"] + event["completion_tokens"]
    if total is not None:
        record = usage(root)
        if account_scope.get():
            from .hosted_store import model_charge
            model_charge(account_scope.get(), "tokens", total, today=record.get("last_call_day"))
        record["tokens"] += total
        record["unknown"] -= 1
        if {"prompt_tokens", "completion_tokens"} <= event.keys():
            for key in ("prompt_tokens", "completion_tokens"):
                record[key] = record.get(key, 0) + event[key]
            record["priced_calls"] = record.get("priced_calls", 0) + 1
        write_json(root / "usage.json", record)
