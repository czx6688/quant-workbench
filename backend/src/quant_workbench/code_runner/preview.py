"""Launch a bounded preview process without inheriting application secrets."""

import json
import os
import subprocess
import sys
from pathlib import Path
from threading import BoundedSemaphore

from .interpreter import RUNNER_VERSION, RunnerError
from .worker import MAX_INPUT_BYTES

WALL_TIMEOUT_SECONDS = 4
_WORKER = Path(__file__).resolve().with_name('worker.py')
_CAPACITY = BoundedSemaphore(2)


class PreviewUnavailable(RuntimeError):
    pass


def run_preview(payload):
    try:
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf-8')
    except (TypeError, ValueError, RecursionError):
        raise RunnerError('Python 预览输入须为有效 JSON') from None
    if len(encoded) > MAX_INPUT_BYTES:
        raise RunnerError('Python 预览输入超出大小限制')
    if not _CAPACITY.acquire(blocking=False):
        raise PreviewUnavailable('Python 预览已满，请稍后重试')
    try:
        result = subprocess.run(
            [sys.executable, '-I', '-S', '-B', str(_WORKER)],
            input=encoded, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            cwd=_WORKER.parent, env={key: os.environ[key] for key in ('SystemRoot',) if key in os.environ},
            timeout=WALL_TIMEOUT_SECONDS, check=False,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0,
        )
        message = json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        raise RunnerError('Python 预览超时，已终止计算') from None
    except (OSError, ValueError, RecursionError):
        raise PreviewUnavailable('Python 预览进程不可用') from None
    finally:
        _CAPACITY.release()
    if result.returncode or message['status'] == 'unavailable':
        raise PreviewUnavailable('当前环境未能启用 Python 预览进程的资源限制')
    if message['status'] == 'error':
        raise RunnerError(message['message'])
    return {'runner': RUNNER_VERSION, 'value': message['value']}
