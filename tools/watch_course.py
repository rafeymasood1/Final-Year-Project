"""Exercise a completion rule against real input/document changes without running a lesson."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QCoreApplication, QTimer
from dydact.course.activity import ActivityMonitor
from dydact.course.checks import rule_problems


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rule", default='{"kind":"pan"}', help="JSON completion rule")
    parser.add_argument("--seconds", type=int, default=30)
    args = parser.parse_args()
    rule = json.loads(args.rule)
    if rule_problems(rule):
        parser.error("; ".join(rule_problems(rule)))
    app = QCoreApplication([])
    observer = ActivityMonitor("illustrator")
    finished, last_status = [], []

    def complete(token):
        finished.append(token)
        print("DETECTED: " + rule["kind"], flush=True)
        app.quit()

    def status(token, message):
        if not last_status or last_status[-1] != message:
            print(message, flush=True)
            last_status[:] = [message]

    observer.completed.connect(complete)
    observer.status_changed.connect(status)
    app.aboutToQuit.connect(observer.close)
    observer.arm(rule, 1)
    QTimer.singleShot(args.seconds * 1000, app.quit)
    app.exec()
    if not finished:
        print("No matching action observed.", flush=True)
    return 0 if finished else 1


if __name__ == "__main__":
    raise SystemExit(main())
