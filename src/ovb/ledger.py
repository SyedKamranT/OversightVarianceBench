import json
import os
from contextlib import contextmanager
from pathlib import Path

from filelock import FileLock


def sync(file):
    file.flush()
    os.fsync(file.fileno())


class Ledger:
    def __init__(self, file):
        self.file = file
        self.rows = []
        self.latest = {}
        file.seek(0)
        while line := file.readline():
            try:
                row = json.loads(line)
            except (ValueError, UnicodeError):
                if line.endswith(b"\n"):
                    raise
                file.truncate(file.tell() - len(line))
                sync(file)
                break
            self.index(row)
            if not line.endswith(b"\n"):
                file.write(b"\n")
                sync(file)

    def index(self, row):
        self.rows.append(row)
        self.latest[row["key"]] = row

    def append(self, row):
        self.file.write(json.dumps(row, allow_nan=False, separators=(",", ":")).encode() + b"\n")
        sync(self.file)
        self.index(row)
        return row


@contextmanager
def ledger(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with FileLock(str(path) + ".lock", timeout=0), path.open("a+b") as file:
        yield Ledger(file)
