import gzip
from datetime import UTC, datetime

import httpx
import pytest
from helpers import trip_updates

from transit_delays import collect
from transit_delays.config import Agency

AGENCY = Agency("t", "Test", "America/Toronto", 0, 0, feeds={"a": "http://x/a", "b": "http://x/b"})


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_snapshot_keeps_the_exact_bytes(tmp_path):
    body = trip_updates(1000, {"T1": [(1, 1100)]})
    at = datetime(2026, 12, 27, 19, 0, 5, tzinfo=UTC)
    path = collect.save_snapshot(tmp_path, "grt", "tu", body, at)
    assert path.relative_to(tmp_path).as_posix() == "grt/tu/2026-12-27/190005.pb.gz"
    assert gzip.decompress(path.read_bytes()) == body
    assert not list(tmp_path.rglob("*.tmp"))


def test_one_failing_feed_does_not_stop_the_other(tmp_path):
    body = trip_updates(int(datetime.now(UTC).timestamp()), {})
    result = collect.poll_once(
        client(lambda r: httpx.Response(500 if r.url.path == "/a" else 200, content=body)),
        AGENCY,
        tmp_path,
    )
    assert result["a"]["ok"] is False
    assert result["b"]["ok"] is True


def test_stale_feed_is_reported(tmp_path, caplog):
    body = trip_updates(1_771_304_100, {})
    collect.poll_once(client(lambda r: httpx.Response(200, content=body)), AGENCY, tmp_path)
    assert "stale" in caplog.text


@pytest.mark.parametrize("body", [b"<html>down for maintenance</html>", b""])
def test_garbage_is_an_error_not_a_crash(tmp_path, body):
    result = collect.poll_once(
        client(lambda r: httpx.Response(200, content=body)), AGENCY, tmp_path
    )
    assert result["a"]["ok"] is False


def test_second_collector_is_refused(tmp_path):
    lock = tmp_path / "collector.lock"
    second = collect.SingleInstance(lock)
    with collect.SingleInstance(lock), pytest.raises(collect.AlreadyRunning):
        second.__enter__()
    with second:  # free again once the first one is done
        pass
