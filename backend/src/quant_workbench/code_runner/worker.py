"""One-shot preview worker. Launched by absolute path with Python isolated mode."""

import json
import sys
from pathlib import Path

MAX_INPUT_BYTES = 256 * 1024
MEMORY_BYTES = 128 * 1024 * 1024


def windows_job():
    import ctypes as c
    from ctypes import wintypes as w

    class BasicLimits(c.Structure):
        _fields_ = [
            ('PerProcessUserTimeLimit', c.c_longlong), ('PerJobUserTimeLimit', c.c_longlong),
            ('LimitFlags', w.DWORD), ('MinimumWorkingSetSize', c.c_size_t),
            ('MaximumWorkingSetSize', c.c_size_t), ('ActiveProcessLimit', w.DWORD),
            ('Affinity', c.c_size_t), ('PriorityClass', w.DWORD), ('SchedulingClass', w.DWORD),
        ]

    class IoCounters(c.Structure):
        _fields_ = [(name, c.c_ulonglong) for name in (
            'ReadOperationCount', 'WriteOperationCount', 'OtherOperationCount',
            'ReadTransferCount', 'WriteTransferCount', 'OtherTransferCount',
        )]

    class ExtendedLimits(c.Structure):
        _fields_ = [
            ('BasicLimitInformation', BasicLimits), ('IoInfo', IoCounters),
            ('ProcessMemoryLimit', c.c_size_t), ('JobMemoryLimit', c.c_size_t),
            ('PeakProcessMemoryUsed', c.c_size_t), ('PeakJobMemoryUsed', c.c_size_t),
        ]

    kernel = c.WinDLL('kernel32', use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [c.c_void_p, w.LPCWSTR]
    kernel.CreateJobObjectW.restype = w.HANDLE
    kernel.GetCurrentProcess.argtypes = []
    kernel.GetCurrentProcess.restype = w.HANDLE
    kernel.SetInformationJobObject.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD]
    kernel.SetInformationJobObject.restype = w.BOOL
    kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    kernel.AssignProcessToJobObject.restype = w.BOOL
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise OSError('could not create preview job')
    limits = ExtendedLimits()
    process_time_limit = 0x00000002
    active_process_limit = 0x00000008
    process_memory_limit = 0x00000100
    limits.BasicLimitInformation.LimitFlags = process_time_limit | active_process_limit | process_memory_limit
    limits.BasicLimitInformation.PerProcessUserTimeLimit = 20_000_000  # two seconds in 100 ns units
    limits.BasicLimitInformation.ActiveProcessLimit = 1
    limits.ProcessMemoryLimit = MEMORY_BYTES
    if not kernel.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits)):
        raise OSError('could not set preview quotas')
    if not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
        raise OSError('could not assign preview worker to job')
    # The process owns the job handle and releases it on exit.


def set_limits():
    if sys.platform == 'win32':
        windows_job()
    elif sys.platform.startswith('linux'):
        import resource

        for kind, cap in ((resource.RLIMIT_AS, MEMORY_BYTES), (resource.RLIMIT_CPU, 2),
                          (resource.RLIMIT_CORE, 0), (resource.RLIMIT_FSIZE, 0)):
            _, hard = resource.getrlimit(kind)
            limit = cap if hard == resource.RLIM_INFINITY else min(cap, hard)
            resource.setrlimit(kind, (limit, limit))
    else:
        raise OSError('preview quotas unavailable on this platform')


def send(message):
    sys.stdout.buffer.write(json.dumps(message, ensure_ascii=False, allow_nan=False).encode('utf-8'))


def main():
    try:
        set_limits()
    except (OSError, ValueError):
        send({'status': 'unavailable'})
        return
    # Isolated mode skips the working directory, site packages and user Python paths.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from interpreter import Program, RunnerError

    content = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
    if len(content) > MAX_INPUT_BYTES:
        send({'status': 'error', 'message': 'Python 预览输入超出大小限制'})
        return
    try:
        payload = json.loads(content)
        result = Program(payload['code'], payload['kind']).execute(payload['closes'], payload['parameters'])
    except RunnerError as error:
        send({'status': 'error', 'message': str(error)})
    except (KeyError, MemoryError, RecursionError, TypeError, ValueError):
        send({'status': 'error', 'message': 'Python 预览输入格式错误或资源用量超出限制'})
    else:
        send({'status': 'ok', 'value': result})


if __name__ == '__main__':
    main()
