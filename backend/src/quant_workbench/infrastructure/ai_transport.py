"""One approved text request from an independently bounded transport process."""

from http.client import HTTPException
import json
import os
import sys
from threading import Timer
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

DEADLINE_SECONDS = 8
TIMEOUT_EXIT = 124
MAX_RESPONSE_BYTES = 128 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def send(endpoint, key, body):
    headers = {'Content-Type': 'application/json', 'Accept': 'application/json'}
    if key:
        headers['Authorization'] = 'Bearer ' + key
    request = Request(endpoint, data=json.dumps(body, ensure_ascii=False).encode(), headers=headers, method='POST')
    with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=DEADLINE_SECONDS) as response:
        payload = response.read(MAX_RESPONSE_BYTES + 1)
    if len(payload) > MAX_RESPONSE_BYTES:
        raise ValueError('Provider response exceeded size limit')
    content = json.loads(payload)['choices'][0]['message']['content']
    if not isinstance(content, str) or not content.strip() or len(content) > 12000:
        raise ValueError('Provider response was not bounded text')
    return content


def exchange(endpoint, payload, timeout, retries):
    from urllib.error import HTTPError, URLError
    import time
    data = json.dumps(payload["body"]).encode() if payload["method"]=="POST" else None
    request=Request(endpoint,data=data,headers={"Content-Type":"application/json",**payload["headers"]},method=payload["method"])
    for attempt in range(retries+1):
        try:
            with build_opener(ProxyHandler({}),NoRedirect()).open(request,timeout=timeout) as response:
                raw=response.read(MAX_RESPONSE_BYTES+1)
            if len(raw)>MAX_RESPONSE_BYTES:
                raise ValueError("response too large")
            return json.loads(raw)
        except HTTPError as error:
            if error.code not in (429,500,502,503,504) or attempt==retries:
                raise
        except (TimeoutError,URLError):
            if attempt==retries:
                raise
        time.sleep(.2*(attempt+1))


def main():
    # This deadline also applies if the API process exits during an approved request.
    args = json.loads(sys.stdin.buffer.read(64 * 1024))
    deadline = DEADLINE_SECONDS if len(args)==3 else args[2]*(args[3]+1)+1
    timer = Timer(deadline, lambda: os._exit(TIMEOUT_EXIT))
    timer.daemon = True
    timer.start()
    try:
        content = send(*args) if len(args)==3 else exchange(*args)
        sys.stdout.buffer.write(json.dumps(content).encode('utf-8'))
    except (HTTPException, OSError, KeyError, IndexError, TypeError, ValueError, RecursionError):
        return 1
    finally:
        timer.cancel()
    return 0


if __name__ == '__main__':
    sys.exit(main())
