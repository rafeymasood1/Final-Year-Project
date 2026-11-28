"""Nonblocking lesson narration with a consistent neural voice and cached audio."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

from ..paths import DATA

log = logging.getLogger(__name__)
VOICE = "en-US-AndrewMultilingualNeural" # en-US-AriaNeural en-US-EmmaMultilingualNeural en-US-AvaMultilingualNeural en-US-BrianMultilingualNeural en-US-AndrewMultilingualNeural
RATE = "-5%"
CACHE = DATA / "speech"


def spoken_text(text: str) -> str:
    """Read keyboard shortcuts as words instead of punctuation."""
    text = re.sub(r"\bCtrl\+", "Control plus ", text)
    return re.sub(r"\bAlt\+", "Alt plus ", text)


def synthesize(text: str, cache: Path = CACHE) -> Path:
    """Runs off the UI thread; publish only complete MP3 files."""
    import edge_tts

    key = hashlib.sha256(f"{VOICE}|{RATE}|{text}".encode()).hexdigest()
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / f"{key}.mp3"
    if path.is_file() and path.stat().st_size:
        return path
    temporary = cache / f"{key}.{uuid.uuid4().hex}.tmp"

    async def generate():
        for attempt in range(3):
            try:
                voice = edge_tts.Communicate(spoken_text(text), VOICE, rate=RATE,
                                             connect_timeout=5, receive_timeout=12)
                await asyncio.wait_for(voice.save(str(temporary)), timeout=20)
                if not temporary.stat().st_size:
                    raise RuntimeError("Speech service returned empty audio")
                return
            except Exception:
                temporary.unlink(missing_ok=True)
                if attempt == 2:
                    raise
                await asyncio.sleep(0.5 * (attempt + 1))

    try:
        asyncio.run(generate())
        # Another Dydact instance may have cached and started playing this prompt
        # while this request was running. Windows locks files during playback.
        if not (path.is_file() and path.stat().st_size):
            try:
                temporary.replace(path)
            except PermissionError:
                if not (path.is_file() and path.stat().st_size):
                    raise
    finally:
        temporary.unlink(missing_ok=True)
    return path


class CourseSpeech(QObject):
    status_changed = Signal(str)
    finished = Signal(bool)  # True only when the full prompt was played
    position_changed = Signal(int, int)
    _generated = Signal(int, str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.enabled = True
        self.busy = False
        self._token = 0
        self._text = ""
        self._closed = False
        self._future = None
        self._pending = {}
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="narration")
        self.output = QAudioOutput(self)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.output)
        self.player.mediaStatusChanged.connect(self._media_status)
        self.player.errorOccurred.connect(self._media_error)
        self.player.positionChanged.connect(self._position_changed)
        self._generated.connect(self._ready)

    def say(self, text: str):
        self.stop()
        self._text = text
        if not self.enabled or not text or self._closed:
            return
        self.busy = True
        token = self._token
        self.status_changed.emit("Preparing voice...")
        self._future = self._request(text)

        def ready(future):
            if future.cancelled() or self._closed:
                return
            try:
                path, error = str(future.result()), ""
            except Exception as exc:  # noqa: BLE001 - provider errors must not break the lesson
                path, error = "", str(exc)
            if not self._closed:
                self._generated.emit(token, path, error)

        self._future.add_done_callback(ready)

    def _request(self, text: str):
        future = self._pending.get(text)
        if future is None or future.cancelled() or (future.done() and future.exception()):
            future = self._pool.submit(synthesize, text)
            self._pending[text] = future
        return future

    def prepare(self, text: str):
        """Warm the next prompt while the learner hears or practices this one."""
        if text and self.enabled and not self._closed:
            self._request(text)

    def stop(self):
        self._token += 1
        self.busy = False
        if self._future:
            self._future.cancel()
        self.player.stop()
        self.player.setSource(QUrl())

    def set_enabled(self, enabled: bool):
        self.enabled = enabled
        if not enabled:
            self.stop()
            self.status_changed.emit("Voice muted")

    def _ready(self, token: int, path: str, error: str):
        if token != self._token or not self.enabled or self._closed:
            return
        if error:
            log.warning("Neural narration unavailable: %s", error)
            self._failed()
            return
        self.player.setSource(QUrl.fromLocalFile(path))
        name = VOICE.removeprefix("en-US-").removesuffix("Neural").removesuffix("Multilingual")
        self.status_changed.emit(f"{name} · neural voice")
        self.player.play()

    def _failed(self):
        if not self.busy:
            return
        self.busy = False
        self.player.stop()
        self.status_changed.emit("Voice unavailable")
        self.finished.emit(False)

    def _media_status(self, status):
        if status == QMediaPlayer.MediaStatus.EndOfMedia and self.busy:
            self.busy = False
            self.finished.emit(True)

    def _position_changed(self, position: int):
        if self.busy:
            self.position_changed.emit(position, self.player.duration())

    def _media_error(self, *_):
        if self.player.source().isEmpty():
            return  # clearing a previous prompt is not a failure of the next one
        log.warning("Narration playback failed: %s", self.player.errorString())
        self._failed()

    def close(self):
        self._closed = True
        self.stop()
        self._pool.shutdown(wait=False, cancel_futures=True)
