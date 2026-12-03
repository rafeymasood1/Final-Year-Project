"""Course observer transport using the shared bounded worker."""
import sys
import logging
from time import perf_counter
from ..worker import JsonWorker


class ProbeClient(JsonWorker):
    def __init__(self, command=None):
        super().__init__(command or [sys.executable, "-u", "-m", "dydact.course.document_probe", "--serve"],
                         label="Document observer")

    def request(self, *, screen_context=False, warm_screen=False, timeout=None):
        started = perf_counter()
        state = super().request(dict(screen_context=screen_context, warm_screen=warm_screen),
                                timeout=timeout if timeout is not None else (8 if screen_context or warm_screen else 3))
        logging.getLogger(__name__).info('Course observation %.1f ms screen=%s worker_starts=%s',
                                        (perf_counter()-started)*1000, screen_context, self.process_starts)
        return state
