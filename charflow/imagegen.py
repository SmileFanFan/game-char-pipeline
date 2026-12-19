"""演示和兼容图片接口共用同一个重试预算。"""
import base64
import io
import mimetypes
import os
import random
import re
import time

import requests
from PIL import Image

if __package__:
    from . import envfile, mockart
else:
    import envfile
    import mockart

SIZES = {"1:1": "1024x1024", "3:4": "1024x1536", "2:3": "1024x1536", "9:16": "1024x1536",
         "4:3": "1536x1024", "3:2": "1536x1024", "16:9": "1536x1024"}


def dimensions(ratio):
    if not re.fullmatch(r"[1-9]\d{0,4}:[1-9]\d{0,4}", ratio):
        raise ValueError("画幅请填写宽高比，如 3:4")
    return tuple(map(int, ratio.split(":")))


def sent_prompt(prompt, ratio):
    w, h = dimensions(ratio)
    if os.getenv("IMAGE_RATIO_HINT", "1") != "1":
        return prompt
    hint = "正方形构图" if w == h else "竖版构图（高大于宽）" if w < h else "横版构图（宽大于高）"
    return prompt.rstrip() + f"\n画面比例 {ratio}，{hint}。"


class Retryable(RuntimeError):
    def __init__(self, message, limited=False):
        super().__init__(message)
        self.limited = limited


def check_response(response):
    # 不回显请求头、网址、接口返回的原始正文，避免在报错里泄露凭据。
    status = response.status_code
    if status == 429:
        raise Retryable("图片接口限流，请稍后重试", True)
    if status >= 500:
        raise Retryable(f"图片服务异常（{status}）")
    if not 200 <= status < 300:
        raise ValueError(f"图片请求被拒绝（{status}），请检查密钥、模型和请求参数")


def openai(job, sent, refs):
    cfg = job["_model"]
    key = os.getenv(cfg.get("api_key_env") or "IMAGE_API_KEY", "").strip()
    if not key:
        raise ValueError("没有配置 IMAGE_API_KEY，请复制 .env.example 为 .env 并填写，或用 mock 模型")
    base = os.getenv(cfg.get("base_url_env") or "IMAGE_API_BASE", "https://api.openai.com/v1").rstrip("/")
    timeout = envfile.number("IMAGE_TIMEOUT", 300.0, 0.01)
    ratio = job["ratio"]
    size = cfg.get("sizes", {}).get(ratio) or SIZES.get(ratio)
    if not size:
        raise ValueError("请在模型的尺寸映射中配置此画幅")
    body = dict(model=job["model"], prompt=sent, size=size, n=1)
    if cfg.get("quality"):
        body["quality"] = cfg["quality"]
    body.update(cfg.get("extra", {}))
    if job["_transparent"] and cfg.get("transparent_param"):
        body["background"] = "transparent"
    args = dict(headers={"Authorization": "Bearer " + key}, timeout=timeout)
    if refs:
        field = "image" if len(refs) == 1 else "image[]"
        files = [(field, (p.name, p.read_bytes(), mimetypes.guess_type(p.name)[0] or "image/png")) for p in refs]
        response = requests.post(base + "/images/edits", data=body, files=files, **args)
    else:
        response = requests.post(base + "/images/generations", json=body, **args)
    check_response(response)
    try:
        item = response.json()["data"][0]
        if item.get("b64_json"):
            raw = base64.b64decode(item["b64_json"])
        else:
            url = item["url"]
            if not url.startswith(("https://", "http://")):
                raise ValueError
            download = requests.get(url, timeout=timeout)
            check_response(download)
            raw = download.content
        with Image.open(io.BytesIO(raw)) as im:
            return im.convert("RGBA")
    except requests.RequestException:
        raise
    except (ValueError, OSError, KeyError, AttributeError, IndexError, TypeError):
        raise ValueError("接口未返回有效图片，请检查模型响应格式") from None


def max_attempts():
    return 1 + envfile.number("IMAGE_RETRIES", 3)


def generate(job, version, refs, on_attempt=None):
    sent = sent_prompt(job["prompt"], job["ratio"])
    maximum = max_attempts()
    for attempt in range(1, maximum + 1):
        if on_attempt:
            on_attempt(attempt)
        try:
            if job["mock"]:
                time.sleep(envfile.number("MOCK_DELAY", 2.5) * random.uniform(.7, 1.3))
                if random.random() < envfile.number("MOCK_FAIL_RATE", 0.0, 0, 1):
                    raise Retryable("演示任务模拟失败，可以重试")
                result = mockart.draw(job, version, refs)
            else:
                result = openai(job, sent, refs)
            return result, sent, attempt
        except (Retryable, requests.RequestException) as exc:
            if attempt == maximum:
                if isinstance(exc, Retryable):
                    raise
                raise ValueError("图片请求超时或网络异常，已用尽重试次数") from None
            if not job["mock"]:
                time.sleep(30 * attempt if getattr(exc, "limited", False) else min(20, 5 * 2 ** (attempt - 1)))
