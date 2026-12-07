"""Bounded direct I/O shared by the macro and OpenAI-compatible adapters."""

import errno
import queue
import socket
import threading
import time
import urllib.error
import urllib.request


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# This is a standalone application. Both outbound adapters use the same
# no-proxy, no-redirect opener, including urllib.request.urlopen for robots.
urllib.request.install_opener(urllib.request.build_opener(
    urllib.request.ProxyHandler({}), NoRedirect(),
))


class Deadline(Exception):
    pass


class Capacity(Exception):
    pass


def is_timeout(error):
    if isinstance(error, urllib.error.URLError):
        error = error.reason
    return isinstance(error, (Deadline, TimeoutError, socket.timeout)) or (
        isinstance(error, OSError) and error.errno == errno.ETIMEDOUT
    )


class BoundedIO:
    def __init__(self, capacity=6):
        self.slots = threading.BoundedSemaphore(capacity)

    def run(self, operation, seconds):
        deadline = time.monotonic() + seconds
        if not self.slots.acquire(blocking=False):
            raise Capacity
        result = queue.Queue(maxsize=1)

        def worker():
            try:
                result.put((True, operation()))
            except Exception as error:
                result.put((False, error))
            finally:
                self.slots.release()

        threading.Thread(target=worker, daemon=True).start()
        try:
            ok, value = result.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty:
            raise Deadline from None
        if ok:
            return value
        raise value


def read_response(response, limit):
    body = response.read(limit + 1)
    if len(body) > limit:
        raise ValueError("response_limit")
    return body
