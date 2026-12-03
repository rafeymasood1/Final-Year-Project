"""Generate bundled tutor previews with the same voice and rate used by lessons."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dydact.course.speech import synthesize
from dydact.course.tutors import TUTORS, SAMPLES


def prepare(tutor):
    generated = synthesize(tutor.sample, voice=tutor.voice)
    SAMPLES.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(generated, tutor.sample_path)
    return f"{tutor.name}: {tutor.sample_path.stat().st_size} bytes"


if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=2) as pool:
        for result in pool.map(prepare, TUTORS):
            print(result, flush=True)
