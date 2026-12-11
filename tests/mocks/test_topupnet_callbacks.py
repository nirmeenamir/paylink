import asyncio

import pytest

from mocks.topupnet.callbacks import CallbackJob, CallbackSender


def _job(*, delay: float = 0, copies: int = 1) -> CallbackJob:
    return CallbackJob(
        url="http://app:8000/callbacks/topupnet",
        payload={
            "reference": "callback-reference",
            "topupnet_id": "TN-000001",
            "status": "SUCCESS",
            "timestamp": "2026-12-10T09:30:03Z",
        },
        delay_seconds=delay,
        copies=copies,
    )


def test_run_waits_once_for_positive_delay() -> None:
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    async def fake_post(url: str, payload: dict[str, str]) -> int:
        return 200

    result = asyncio.run(
        CallbackSender(sleep=fake_sleep, post=fake_post).run(_job(delay=4))
    )
    assert sleeps == [4]
    assert result == [200]


def test_run_does_not_sleep_for_zero_delay() -> None:
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    async def fake_post(url: str, payload: dict[str, str]) -> int:
        return 204

    result = asyncio.run(
        CallbackSender(sleep=fake_sleep, post=fake_post).run(_job())
    )
    assert sleeps == []
    assert result == [204]


@pytest.mark.parametrize(("copies", "expected_calls"), [(1, 1), (2, 2)])
def test_run_posts_identical_payload_once_per_copy(
    copies: int,
    expected_calls: int,
) -> None:
    sent: list[tuple[str, dict[str, str]]] = []

    async def fake_sleep(seconds: float) -> None:
        return None

    async def fake_post(url: str, payload: dict[str, str]) -> int:
        sent.append((url, payload))
        return 200

    result = asyncio.run(
        CallbackSender(sleep=fake_sleep, post=fake_post).run(_job(copies=copies))
    )
    assert len(sent) == expected_calls
    assert all(call == sent[0] for call in sent)
    assert result == [200] * expected_calls


@pytest.mark.parametrize("result", [503, None])
def test_run_logs_non_success_results_and_returns_them(
    caplog: pytest.LogCaptureFixture,
    result: int | None,
) -> None:
    async def fake_sleep(seconds: float) -> None:
        return None

    async def fake_post(url: str, payload: dict[str, str]) -> int | None:
        return result

    results = asyncio.run(
        CallbackSender(sleep=fake_sleep, post=fake_post).run(_job())
    )
    assert results == [result]
    assert "callback-reference" in caplog.text
    assert str(result) in caplog.text


def test_run_converts_post_exception_to_none(caplog: pytest.LogCaptureFixture) -> None:
    async def fake_sleep(seconds: float) -> None:
        return None

    async def fake_post(url: str, payload: dict[str, str]) -> int:
        raise RuntimeError("post failed")

    result = asyncio.run(
        CallbackSender(sleep=fake_sleep, post=fake_post).run(_job())
    )
    assert result == [None]
    assert "callback-reference" in caplog.text
    assert "None" in caplog.text


def test_schedule_runs_job_on_running_loop() -> None:
    sent: list[tuple[str, dict[str, str]]] = []

    async def fake_sleep(seconds: float) -> None:
        return None

    async def fake_post(url: str, payload: dict[str, str]) -> int:
        sent.append((url, payload))
        return 200

    async def run_test() -> None:
        sender = CallbackSender(sleep=fake_sleep, post=fake_post)
        sender.schedule(_job())
        for _ in range(100):
            if sent:
                break
            await asyncio.sleep(0)
        assert sent == [(_job().url, _job().payload)]

    asyncio.run(run_test())
