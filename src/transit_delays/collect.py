"""Poll a GTFS-Realtime feed and keep every response exactly as it arrived.

Nothing is parsed into tables here. The raw bytes go to disk first, so a bug in a later
step can always be fixed by reprocessing.
"""

import gzip
import json
import logging
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from google.protobuf.message import DecodeError
from google.transit import gtfs_realtime_pb2

from .config import RAW_DIR, USER_AGENT, Agency

log = logging.getLogger(__name__)
STALE_AFTER_S = 300


class AlreadyRunning(RuntimeError):
    pass


class SingleInstance:
    """Hold an OS-level lock so two collectors never write the same data."""

    def __init__(self, path: Path):
        self.path = path
        self._file = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._file = open(self.path, "a+b")
        try:
            if os.name == "nt":
                import msvcrt

                self._file.seek(0)
                msvcrt.locking(self._file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self._file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self._file.close()
            raise AlreadyRunning(f"another collector holds {self.path}") from exc
        return self

    def __exit__(self, *_):
        # Closing the file releases the lock, also when the process is killed.
        self._file.close()


def snapshot_path(root: Path, agency: str, feed: str, fetched_at: datetime) -> Path:
    stamp = fetched_at.astimezone(UTC)
    return root / agency / feed / f"{stamp:%Y-%m-%d}" / f"{stamp:%H%M%S}.pb.gz"


def save_snapshot(root: Path, agency: str, feed: str, body: bytes, fetched_at: datetime) -> Path:
    """Write one response. The rename means a reader never sees a half-written file."""
    path = snapshot_path(root, agency, feed, fetched_at)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(gzip.compress(body, mtime=0))
    os.replace(tmp, path)
    return path


def feed_timestamp(body: bytes) -> int:
    """Return the feed's own clock. Raises ValueError when the body is not a usable feed."""
    message = gtfs_realtime_pb2.FeedMessage()
    try:
        message.ParseFromString(body)
    except DecodeError as exc:
        raise ValueError(f"not a GTFS-Realtime message: {exc}") from exc
    if not message.header.timestamp:
        raise ValueError("feed has no header timestamp")
    return message.header.timestamp


def poll_once(client: httpx.Client, agency: Agency, root: Path = RAW_DIR) -> dict:
    """Fetch each feed once. One feed failing never stops the others."""
    result = {}
    for feed, url in agency.feeds.items():
        fetched_at = datetime.now(UTC)
        try:
            response = client.get(url)
            response.raise_for_status()
            save_snapshot(root, agency.id, feed, response.content, fetched_at)
            age = int(fetched_at.timestamp()) - feed_timestamp(response.content)
        except (httpx.HTTPError, ValueError, OSError) as exc:
            log.warning("%s %s failed: %s", agency.id, feed, exc)
            result[feed] = {"ok": False, "error": str(exc)}
            continue
        if age > STALE_AFTER_S:
            log.warning("%s %s is stale: the data is %d s old", agency.id, feed, age)
        result[feed] = {"ok": True, "age_s": age, "bytes": len(response.content)}
    return result


def run(
    agency: Agency,
    every_s: int = 30,
    duration_s: float | None = None,
    root: Path = RAW_DIR,
) -> int:
    """Poll until stopped, or for duration_s seconds. Returns the number of polls."""
    polls = 0
    started = time.monotonic()
    with (
        SingleInstance(root / agency.id / "collector.lock"),
        httpx.Client(
            headers={"User-Agent": USER_AGENT}, timeout=15, follow_redirects=True
        ) as client,
    ):
        while duration_s is None or time.monotonic() - started < duration_s:
            status = poll_once(client, agency, root)
            polls += 1
            heartbeat = {"at": datetime.now(UTC).isoformat(), "polls": polls, "feeds": status}
            (root / agency.id / "heartbeat.json").write_text(json.dumps(heartbeat, indent=2))
            # Sleep to the next multiple of every_s, so slow requests don't cause drift.
            elapsed = time.monotonic() - started
            time.sleep(every_s - elapsed % every_s)
    return polls
