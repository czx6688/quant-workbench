"""Text-only provider for an operator-configured Chat Completions endpoint."""
import hmac
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from threading import BoundedSemaphore
from typing import Protocol
from urllib.parse import urlsplit

from quant_workbench.config import Settings
from quant_workbench.infrastructure.ai_transport import DEADLINE_SECONDS, TIMEOUT_EXIT

SYSTEM_MESSAGE = (
    '你是本地量化研究助手。解释概念、研究假设和验证方法。'
    '基于用户提供的文本回答，不声称已读取工作台数据、执行操作或访问实时行情。'
)
_APPROVAL_KEY = secrets.token_bytes(32)
_TRANSPORT = Path(__file__).resolve().with_name('ai_transport.py')
_CAPACITY = BoundedSemaphore(2)


class AIProvider(Protocol):
    endpoint: str
    model: str
    revision: str

    def generate(self, message: str) -> str: ...


class ProviderError(RuntimeError):
    pass


def run_transport(endpoint, key, body, *, timeout=None, retries=0, check_active=None):
    args = [endpoint, key, body] if timeout is None else [endpoint, body, timeout, retries]
    encoded = json.dumps(args).encode('utf-8')
    if len(encoded) >= 64 * 1024:
        raise ProviderError('模型请求内容超出大小限制')
    if not _CAPACITY.acquire(blocking=False):
        raise ProviderError('模型请求正在处理中，请稍后重新确认')
    try:
        duration = (timeout or DEADLINE_SECONDS) * (retries + 1) + 3
        deadline = time.monotonic() + duration
        if check_active:
            check_active()
        with subprocess.Popen(
            [sys.executable, '-I', '-S', '-B', str(_TRANSPORT)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, cwd=_TRANSPORT.parent,
            env={k: os.environ[k] for k in ('SystemRoot', 'SSL_CERT_FILE', 'SSL_CERT_DIR') if k in os.environ},
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0,
        ) as process:
            try:
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(process.args, duration)
                    try:
                        stdout, _ = process.communicate(encoded, timeout=min(.4, remaining) if check_active else remaining)
                        break
                    except subprocess.TimeoutExpired:
                        if not check_active:
                            raise
                        encoded = None
                        check_active()
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
            if process.returncode == TIMEOUT_EXIT:
                raise subprocess.TimeoutExpired(process.args, duration)
            if process.returncode:
                raise ValueError('Model transport failed')
            return json.loads(stdout)
    except subprocess.TimeoutExpired:
        raise ProviderError('模型调用超时，已结束等待') from None
    except InterruptedError:
        raise
    except (OSError, ValueError):
        raise ProviderError('模型调用失败，请检查端点、凭据和模型设置') from None
    finally:
        _CAPACITY.release()


class ModelProvider:
    def __init__(self, settings: Settings):
        endpoint = settings.ai_endpoint.strip()
        model = settings.ai_model.strip()
        try:
            url = urlsplit(endpoint)
            port = url.port
        except ValueError:
            raise ProviderError('模型端点配置格式有误') from None
        if (not url.hostname or url.username is not None or url.query or url.fragment
                or not url.path.startswith('/') or len(endpoint) > 300
                or any(ord(char) <= 32 or char == '\\' for char in endpoint)
                or (url.scheme != 'https' and not (
                    url.scheme == 'http' and url.hostname in ('127.0.0.1', '::1') and port is not None
                ))):
            raise ProviderError('请配置 HTTPS 模型端点，或使用带端口的回环地址')
        if not model or len(model) > 120 or any(ord(char) < 32 for char in model):
            raise ProviderError('请配置模型名称')
        self.endpoint = endpoint
        self.model = model
        self.key = settings.ai_api_key.get_secret_value()
        approval_scope = json.dumps([endpoint, model, SYSTEM_MESSAGE, self.key], ensure_ascii=False).encode()
        # A configuration or process change requires a new confirmation.
        self.revision = hmac.digest(_APPROVAL_KEY, approval_scope, 'sha256').hex()

    def generate(self, message: str) -> str:
        body = {
            'model': self.model,
            'messages': [{'role': 'system', 'content': SYSTEM_MESSAGE}, {'role': 'user', 'content': message}],
            'max_tokens': 1000,
            'stream': False,
        }
        answer=run_transport(self.endpoint, self.key, body)
        if self.key and self.key in answer:
            raise ProviderError('响应包含凭据，已丢弃')
        return answer
