"""Measure read-only course observation latency with Illustrator idle and visible."""
import argparse
from pathlib import Path
from statistics import median
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dydact.course.activity import probe_document
from dydact.course.probe_client import ProbeClient


def accessibility(args):
    import json
    import subprocess
    from dydact.paths import ROOT
    from dydact.vision.capture import ScreenCapture
    from dydact.vision.layout import LayoutDetector
    cap = ScreenCapture()
    detector = LayoutDetector('illustrator', cap.monitor)
    cap._sct.close()
    selector = ({'control_type': 'MenuItemControl', 'name': 'File'} if args.target == 'file' else
                {'control_type': 'TabItemControl|ButtonControl|TextControl', 'name': 'Properties'})
    payload = dict(processes=detector.profile['processes'], monitor=detector.monitor, selector=selector)
    try:
        if args.compare_one_shot:
            old = []
            for _ in range(args.samples):
                started = perf_counter()
                result = subprocess.run([sys.executable, '-m', 'dydact.vision.layout_uia'],
                    input=json.dumps(payload), text=True, capture_output=True, timeout=4,
                    cwd=str(ROOT), creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), check=True)
                json.loads(result.stdout)
                old.append((perf_counter()-started)*1000)
            print(f'One-shot accessibility median: {median(old):.1f} ms')
        elapsed = []
        for index in range(args.samples+1):
            started = perf_counter()
            nodes = detector._probe(selector=selector, timeout=4)
            elapsed.append((perf_counter()-started)*1000)
            print(f'{"Cold" if index == 0 else "Warm"} accessibility lookup: {elapsed[-1]:.1f} ms; matches={len(nodes)}')
        print(f'Warm accessibility median: {median(elapsed[1:]):.1f} ms; worker starts: {detector._client.process_starts}')
    finally:
        detector.close()


def scheduler(args):
    """Compare the old polling path with event scheduling using a simulated 20ms probe."""
    from contextlib import nullcontext
    from types import SimpleNamespace
    from unittest.mock import patch
    from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
    from dydact.course.activity import ActivityMonitor
    app = QCoreApplication.instance() or QCoreApplication([])
    timings = {}
    for events in (False, True):
        elapsed = []
        for _ in range(args.samples):
            monitor = ActivityMonitor('illustrator')
            monitor.input = SimpleNamespace(mouse_down=False, serial=0, last_activity=0,
                start=lambda: None, arm=lambda *args: None, close=lambda: None, suspend=lambda: None)
            before = dict(document='timing', document_count=1, paths=[])
            after = dict(before, artboard=[0,500,500,0], paths=[dict(id='tile', rectangle=True,
                bounds=[20,100,100,20], selected=True, fill='rgb:0,0,0')])
            monitor._latest, monitor._latest_at = before, perf_counter()
            with patch.object(monitor, '_poll'):
                monitor.arm({'kind':'rectangle_created'}, 1)
            loop, deadline = QEventLoop(), QTimer()
            deadline.setSingleShot(True)
            deadline.timeout.connect(loop.quit)
            monitor.completed.connect(loop.quit)
            def submit(function, token, inspect, warm):
                QTimer.singleShot(20, lambda: monitor._received(token, after, ''))
            monitor.input.serial += 1
            monitor.input.last_activity = perf_counter()
            started = perf_counter()
            try:
                with patch('dydact.course.activity.foreground_matches', return_value=True), \
                        patch.object(monitor._pool, 'submit', side_effect=submit), \
                        (nullcontext() if events else patch.object(monitor._confirmation, 'start')):
                    if events:
                        monitor._input_changed()
                    deadline.start(1500)
                    loop.exec()
                if monitor._rule:
                    raise RuntimeError('Scheduler did not verify the simulated action')
                elapsed.append((perf_counter()-started)*1000)
            finally:
                deadline.stop()
                monitor.close()
        timings[events] = median(elapsed)
    print(f'Simulated 20ms probe, polling-only confirmation: {timings[False]:.1f} ms')
    print(f'Simulated 20ms probe, input-driven confirmation: {timings[True]:.1f} ms')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=5)
    parser.add_argument("--screen-context", action="store_true")
    parser.add_argument("--compare-one-shot", action="store_true")
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--accessibility', action='store_true')
    group.add_argument('--scheduler', action='store_true')
    parser.add_argument('--target', choices=('properties', 'file'), default='properties',
                        help='Control used by the accessibility benchmark')
    args = parser.parse_args()
    if not 2 <= args.samples <= 30:
        parser.error("--samples must be between 2 and 30")
    if args.accessibility:
        return accessibility(args)
    if args.scheduler:
        return scheduler(args)
    client = ProbeClient()
    elapsed = []
    try:
        if args.compare_one_shot:
            started = perf_counter()
            probe_document(screen_context=args.screen_context)
            print(f"Original one-shot observation: {(perf_counter()-started)*1000:.1f} ms")
        for i in range(args.samples):
            started = perf_counter()
            state = client.request(screen_context=args.screen_context)
            duration = (perf_counter()-started)*1000
            elapsed.append(duration)
            print(f"{'Cold' if i == 0 else 'Warm'} observation {i+1}: {duration:.1f} ms; UI known={bool(state.get('ui', {}).get('known'))}")
        print(f"Warm median: {median(elapsed[1:]):.1f} ms; worker starts: {client.process_starts}")
    except Exception as error:
        raise SystemExit(f"Latency measurement unavailable: {error}")
    finally:
        client.close()


if __name__ == "__main__":
    main()
