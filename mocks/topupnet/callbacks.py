import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

import httpx

logger = logging.getLogger("mocks.topupnet")


@dataclass(frozen=True)
class CallbackJob:
    url: str
    payload: dict[str, str]
    delay_seconds: float
    copies: int


class CallbackScheduler(Protocol):
    def schedule(self, job: CallbackJob) -> None: ...


Post = Callable[[str, dict[str, str]], Awaitable[int | None]]


async def httpx_post(url: str, payload: dict[str, str]) -> int | None:
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.post(url, json=payload)
        return response.status_code
    except (httpx.HTTPError, httpx.InvalidURL):
        return None


class CallbackSender:
    def __init__(
        self,
        *,
        sleep: Callable[[float], Awaitable[None]],
        post: Post = httpx_post,
    ) -> None:
        self._sleep = sleep
        self._post = post
        self._tasks: set[asyncio.Task[list[int | None]]] = set()

    def schedule(self, job: CallbackJob) -> None:
        task = asyncio.get_running_loop().create_task(self.run(job))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def run(self, job: CallbackJob) -> list[int | None]:
        results: list[int | None] = []
        if job.delay_seconds > 0:
            try:
                await self._sleep(job.delay_seconds)
            except Exception:
                self._log_failure(job, None)

        for _ in range(job.copies):
            try:
                result = await self._post(job.url, job.payload)
            except Exception:
                result = None
            results.append(result)
            if result is None or not 200 <= result <= 299:
                self._log_failure(job, result)
        return results

    @staticmethod
    def _log_failure(job: CallbackJob, result: int | None) -> None:
        logger.warning(
            "Callback failed for reference %s: result %s",
            job.payload.get("reference"),
            result,
        )
