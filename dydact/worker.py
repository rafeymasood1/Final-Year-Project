"""Reusable JSON-line worker transport with bounded requests and restart after failure."""
import json
import logging
from queue import Empty, Queue
import subprocess
from threading import Lock, Thread
import time

from .paths import ROOT

log = logging.getLogger(__name__)


class JsonWorker:
    def __init__(self, command, *, label="Background worker", default_timeout=3):
        self.command = command
        self.label = label
        self.default_timeout = default_timeout
        self._process = None
        self._responses = None
        self._lock = Lock()
        self._closed = False
        self._request = 0
        self.process_starts = 0

    @staticmethod
    def _dispose(process):
        if process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
        for stream in (process.stdin, process.stdout):
            if stream:
                stream.close()

    def _discard(self, process):
        if self._process is process:
            self._process = None
        self._dispose(process)

    def _start(self):
        if self._closed:
            raise RuntimeError(f"{self.label} is closed")
        if self._process is not None and self._process.poll() is None:
            return
        if self._process is not None:
            self._discard(self._process)
        process = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, text=True, encoding="utf-8", bufsize=1,
                                   cwd=str(ROOT), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        responses = Queue()
        self._process, self._responses = process, responses
        if self._closed:
            self._discard(process)
            raise RuntimeError(f"{self.label} is closed")
        self.process_starts += 1

        def read():
            try:
                for line in process.stdout:
                    responses.put(line)
            except (OSError, ValueError):
                pass
            finally:
                responses.put(None)
        Thread(target=read, name="course-probe-output", daemon=True).start()

    def request(self, payload=None, *, timeout=None):
        with self._lock:
            if self._closed:
                raise RuntimeError(f"{self.label} is closed")
            started = time.perf_counter()
            self._start()
            process, responses = self._process, self._responses
            if self._closed or process is None:
                raise RuntimeError(f"{self.label} is closed")
            self._request += 1
            request = self._request
            deadline = self.default_timeout if timeout is None else timeout
            try:
                process.stdin.write(json.dumps({**(payload or {}), "request": request})+"\n")
                process.stdin.flush()
                line = responses.get(timeout=deadline)
                if line is None:
                    raise RuntimeError(f"{self.label} exited")
                response = json.loads(line)
                if not isinstance(response, dict) or response.get("request") != request:
                    raise RuntimeError(f"{self.label} returned a stale response")
                if 'state' not in response and not response.get('error'):
                    raise RuntimeError(f'{self.label} returned an invalid response')
            except (Empty, OSError, ValueError, RuntimeError) as error:
                self._discard(process)
                if isinstance(error, Empty):
                    raise TimeoutError(f"{self.label} exceeded {deadline:g}s; restarting") from error
                raise
            log.debug("%s request %.1f ms worker_starts=%s", self.label,
                      (time.perf_counter()-started)*1000, self.process_starts)
            if response.get("error"):
                raise RuntimeError(response["error"])
            return response["state"]

    def close(self):
        # Do not wait for a stalled COM call while the GUI is closing.
        self._closed = True
        process = self._process
        self._process = None
        if process is not None:
            if process.poll() is None:
                try:
                    process.kill()
                except OSError:
                    pass
            Thread(target=self._dispose, args=(process,), name="course-probe-cleanup", daemon=True).start()
