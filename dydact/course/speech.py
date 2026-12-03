"""Nonblocking lesson narration with a consistent neural voice and cached audio."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer

from ..paths import DATA
from .hero import text_phrases

log = logging.getLogger(__name__)
VOICE = "en-US-AndrewMultilingualNeural" # en-US-AriaNeural en-US-EmmaMultilingualNeural en-US-AvaMultilingualNeural en-US-BrianMultilingualNeural en-US-AndrewMultilingualNeural
RATE = "-5%"
CACHE = DATA / "speech"


def audio_path(text, cache=None, *, voice=VOICE):
    key = hashlib.sha256(f"{voice}|{RATE}|{text}".encode()).hexdigest()
    return (cache if cache is not None else CACHE) / f"{key}.mp3"


def spoken_text(text: str) -> str:
    """Read keyboard shortcuts as words instead of punctuation."""
    text = re.sub(r"\bCtrl\+", "Control plus ", text)
    return re.sub(r"\bAlt\+", "Alt plus ", text)


def synthesize(text: str, cache: Path = CACHE, *, voice=VOICE) -> Path:
    """Runs off the UI thread; publish only complete MP3 files."""
    import edge_tts

    path = audio_path(text, cache, voice=voice)
    key = path.stem
    cache.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.stat().st_size:
        return path
    temporary = cache / f"{key}.{uuid.uuid4().hex}.tmp"

    async def generate():
        for attempt in range(3):
            try:
                communicator = edge_tts.Communicate(spoken_text(text), voice, rate=RATE,
                                             connect_timeout=5, receive_timeout=12)
                await asyncio.wait_for(communicator.save(str(temporary)), timeout=20)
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
    session_finished = Signal(int, bool)
    session_sentence = Signal(int, int)
    session_position = Signal(int, int, int)
    position_changed = Signal(int, int)
    sentence_started = Signal(int)
    _generated = Signal(int, str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.enabled = True
        self.voice = VOICE
        self.busy = False
        self._token = 0
        self._request_id = 0
        self._text = ""
        self._closed = False
        self._future = None
        self._pending = {}
        self._background = set()
        self._chunks = ()
        self._chunk_index = 0
        self._synchronized = False
        self._clip_playing = False
        self._announced_index = -1
        self.paused = False
        self._end_pending = False
        self._deferred_error = ""
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="narration")
        self._prefetch_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="narration-prefetch")
        self.output = QAudioOutput(self)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.output)
        self.player.mediaStatusChanged.connect(self._media_status)
        self.player.errorOccurred.connect(self._media_error)
        self.player.positionChanged.connect(self._position_changed)
        self.player.playbackStateChanged.connect(self._playback_state)
        self._generated.connect(self._ready)

    def say(self, text: str, *, synchronized=False, request_id=0):
        self.stop()
        self._request_id = request_id
        self._text = text
        if not self.enabled or not text.strip() or self._closed:
            return
        self.busy = True
        self._synchronized = synchronized
        self._chunks = text_phrases(text) if synchronized else (text,)
        self._chunk_index = 0
        self._load_chunk()
        # Cache later sentences while the first one is preparing/playing.
        for sentence in self._chunks[1:]:
            self._request(sentence, background=True)

    def _load_chunk(self):
        token = self._token
        self._load_started = time.perf_counter()
        self._clip_playing = False
        self.status_changed.emit("Preparing voice...")
        self._future = self._request(self._chunks[self._chunk_index])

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

    def set_voice(self, voice):
        if voice != self.voice:
            self.stop()
            self.voice = voice

    def register_clip(self, text, path, *, voice=None):
        path = Path(path)
        if not path.is_file() or not path.stat().st_size:
            return False
        future = Future()
        future.set_result(path)
        self._pending[(voice or self.voice, text)] = future
        return True

    def _request(self, text: str, *, background=False, voice=None):
        voice = voice or self.voice
        key = (voice, text)
        future = self._pending.get(key)
        if future is None:
            path = audio_path(text, voice=voice)
            if path.is_file() and path.stat().st_size:
                future = Future()
                future.set_result(path)
                self._pending[key] = future
                return future
        if (not background and key in self._background and future is not None
                and not future.running() and future.cancel()):
            future = None  # Promote queued prefetch work ahead of other optional clips.
        if future is None or future.cancelled() or (future.done() and future.exception()):
            pool = self._prefetch_pool if background else self._pool
            future = pool.submit(synthesize, text, voice=voice)
            self._pending[key] = future
            if background:
                self._background.add(key)
            else:
                self._background.discard(key)
        return future

    def prepare(self, text: str, *, synchronized=False, voice=None):
        """Warm the next prompt while the learner hears or practices this one."""
        if text and self.enabled and not self._closed:
            for chunk in text_phrases(text) if synchronized else (text,):
                self._request(chunk, background=True, voice=voice)

    def stop(self):
        self._token += 1
        self.busy = False
        self._chunks = ()
        self._chunk_index = 0
        self._clip_playing = False
        self._announced_index = -1
        self.paused = False
        self._end_pending = False
        self._deferred_error = ""
        if self._future:
            self._future.cancel()
        self.player.stop()
        self.player.setSource(QUrl())

    def pause(self):
        """Hold the exact current clip and playback offset, including preparation."""
        self.paused = True
        self.player.pause()

    def resume(self):
        if not self.paused:
            return
        self.paused = False
        if self._deferred_error:
            self._deferred_error = ""
            self._failed()
        elif self._end_pending:
            self._end_pending = False
            self._media_status(QMediaPlayer.MediaStatus.EndOfMedia)
        elif self.busy and self.enabled and not self.player.source().isEmpty():
            self.player.play()

    def set_enabled(self, enabled: bool):
        self.enabled = enabled
        if not enabled:
            self.stop()
            self.status_changed.emit("Voice muted")

    @property
    def can_skip_sentence(self):
        return (self.busy and self.enabled and not self.paused and not self._closed
                and self._chunk_index + 1 < len(self._chunks))

    def skip_sentence(self):
        """Development control: discard this clip, including an in-flight load."""
        if not self.can_skip_sentence:
            return False
        self._next_chunk()
        return True

    def _next_chunk(self):
        self._token += 1
        self._clip_playing = False
        self.player.stop()
        self.player.setSource(QUrl())
        self._chunk_index += 1
        self._load_chunk()

    def _ready(self, token: int, path: str, error: str):
        if token != self._token or not self.enabled or self._closed:
            return
        if error:
            if self.paused:
                self._deferred_error = error
                return
            log.warning("Neural narration unavailable: %s", error)
            self._failed()
            return
        self.player.setSource(QUrl.fromLocalFile(path))
        name = self.voice.removeprefix("en-US-").removesuffix("Neural").removesuffix("Multilingual")
        self.status_changed.emit(f"{name} · neural voice")
        if not self.paused:
            self.player.play()

    def _failed(self):
        if not self.busy:
            return
        self.busy = False
        self.player.stop()
        self.status_changed.emit("Voice unavailable")
        self.session_finished.emit(self._request_id, False)
        self.finished.emit(False)

    def _media_status(self, status):
        if status == QMediaPlayer.MediaStatus.EndOfMedia and self.busy:
            if self.paused:
                self._end_pending = True
                return
            if self._chunks and not self._clip_playing:
                return  # duplicate/stale completion while the next clip loads
            if self._chunk_index + 1 < len(self._chunks):
                self._next_chunk()
                return
            self.busy = False
            self.session_finished.emit(self._request_id, True)
            self.finished.emit(True)

    def _playback_state(self, state):
        if state == QMediaPlayer.PlaybackState.PlayingState and self.busy:
            if self.paused:
                self.player.pause()
                return
            if not self._clip_playing:
                log.info("Course audio started request=%s sentence=%s wait_ms=%.1f", self._request_id,
                         self._chunk_index, (time.perf_counter()-getattr(self, "_load_started", time.perf_counter()))*1000)
            self._clip_playing = True
            if self._synchronized and self._announced_index != self._chunk_index:
                self._announced_index = self._chunk_index
                self.session_sentence.emit(self._request_id, self._chunk_index)
                self.sentence_started.emit(self._chunk_index)

    def _position_changed(self, position: int):
        if self.busy and not self.paused:
            self.session_position.emit(self._request_id, position, self.player.duration())
            self.position_changed.emit(position, self.player.duration())

    def _media_error(self, *_):
        if self.player.source().isEmpty():
            return  # clearing a previous prompt is not a failure of the next one
        log.warning("Narration playback failed: %s", self.player.errorString())
        if self.paused:
            self._deferred_error = self.player.errorString() or "Playback failed"
            return
        self._failed()

    def close(self):
        self._closed = True
        self.stop()
        self._pool.shutdown(wait=False, cancel_futures=True)
        self._prefetch_pool.shutdown(wait=False, cancel_futures=True)
