"""Render the real tutor picker without playing audio or contacting the speech provider."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QObject, QRect, Signal
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication
from dydact.ui.tutor_picker import TutorPicker


class SilentPreview(QObject):
    status_changed = Signal(str)
    session_finished = Signal(int, bool)
    def stop(self): pass
    def set_voice(self, voice): pass
    def prepare(self, *args, **kwargs): pass
    def register_clip(self, *args, **kwargs): return True
    def say(self, *args, **kwargs): pass


if __name__ == "__main__":
    app = QApplication([])
    for name in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf"):
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/"+name)
    screen = SimpleNamespace(availableGeometry=lambda: QRect(0, 0, 1400, 900))
    picker = TutorPicker(screen, preview=SilentPreview())
    picker.open_picker()
    picker.select("nova")
    picker.status.setText("Nova is selected. Tap another tutor to compare voices.")
    app.processEvents()
    destination = Path(sys.argv[1] if len(sys.argv) > 1 else "data/shots/tutor-picker-preview.png").resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    picker.grab().save(str(destination))
    print(f"{picker.width()}x{picker.height()} {destination}")
    picker.close()
