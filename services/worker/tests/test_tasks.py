from statpulse_worker.app import EXAMPLE_BEAT_SCHEDULE, app
from statpulse_worker.tasks import ping


def test_ping() -> None:
    assert ping() == "pong"


def test_beat_schedule_disabled_by_default() -> None:
    assert app.conf.beat_schedule == {}
    assert EXAMPLE_BEAT_SCHEDULE["ping-every-minute"]["task"] == "statpulse.ping"
