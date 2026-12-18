from __future__ import annotations

import csv
import json
import math
import os
import random
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen
from uuid import uuid4

from locust import HttpUser, User, constant_throughput, events, task

SCENARIO = os.getenv("SCENARIO", "mocks")
RUN_LABEL = os.getenv("RUN_LABEL", SCENARIO)
TARGET_RATE = int(os.getenv("TARGET_RATE", "100"))
USER_COUNT = int(os.getenv("USER_COUNT", str(TARGET_RATE)))
if TARGET_RATE < 100:
    raise ValueError("TARGET_RATE must be at least 100")
if USER_COUNT < 100:
    raise ValueError("USER_COUNT must be at least 100")
USER_THROUGHPUT = TARGET_RATE / USER_COUNT
DURATION_SECONDS = int(os.getenv("DURATION_SECONDS", "60"))
RAMP_SECONDS = 10
EVENT_PUBLISHER_PORT = int(os.getenv("EVENT_PUBLISHER_PORT", "8765"))
EVIDENCE_DIR = Path(os.getenv("EVIDENCE_DIR", "docs/nfr/evidence"))
_STARTED_AT: float | None = None
_WINDOW_REQUESTS = 0
_WINDOW_FAILURES = 0
_WINDOW_LATENCIES: list[float] = []
_EVENT_PUBLISHER_PROCESS: subprocess.Popen[bytes] | None = None


def _reference() -> str:
    return f"PL-LOAD-{uuid4().hex}"


def _post_behavior(base_url: str, behavior: dict[str, object]) -> None:
    request = Request(
        f"{base_url}/_control/behavior",
        data=json.dumps(behavior).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=5) as response:
        if response.status != 200:
            raise RuntimeError(f"Mock control request failed: HTTP {response.status}")


class MockBillerUser(HttpUser):
    abstract = True
    host = "http://localhost"
    wait_time = constant_throughput(USER_THROUGHPUT)

    @task
    def pay_mock_biller(self) -> None:
        choice = random.random()
        if choice < 0.8:
            self._electroco()
        elif choice < 0.9:
            self._aquaco()
        else:
            self._topupnet()

    def _request_successfully(
        self,
        url: str,
        *,
        name: str,
        json_body: dict[str, str] | None = None,
        content: str | None = None,
        headers: dict[str, str] | None = None,
        success_codes: tuple[int, ...] = (200,),
        success_marker: str | None = None,
    ) -> None:
        with self.client.post(
            url,
            name=name,
            json=json_body,
            data=content,
            headers=headers,
            catch_response=True,
        ) as response:
            if response.status_code not in success_codes:
                response.failure(f"HTTP {response.status_code}")
            elif success_marker is not None and success_marker not in response.text:
                response.failure("Unexpected mock payment result")

    def _electroco(self) -> None:
        self._request_successfully(
            "http://electroco-mock:9001/api/v1/payments",
            name="ElectroCo payment",
            json_body={
                "reference": _reference(),
                "meter_number": "10000001",
                "amount": "350.00",
            },
            success_marker='"status":"PAID"',
        )

    def _aquaco(self) -> None:
        body = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
            'xmlns:aqua="http://aquaco.example/water"><soapenv:Body>'
            "<aqua:PayBillRequest>"
            "<aqua:SubscriberCode>20000001</aqua:SubscriberCode>"
            "<aqua:BillNumber>AQ-BILL-0001</aqua:BillNumber>"
            "<aqua:PaidAmount>120.50</aqua:PaidAmount>"
            f"<aqua:TransactionRef>{_reference()}</aqua:TransactionRef>"
            "</aqua:PayBillRequest></soapenv:Body></soapenv:Envelope>"
        )
        self._request_successfully(
            "http://aquaco-mock:9002/soap/water",
            name="AquaCo payment",
            content=body,
            headers={"Content-Type": "text/xml; charset=utf-8"},
            success_marker="<aqua:ResultCode>0000</aqua:ResultCode>",
        )

    def _topupnet(self) -> None:
        self._request_successfully(
            "http://topupnet-mock:9003/api/topup",
            name="TopUpNet payment",
            json_body={
                "reference": _reference(),
                "phone_number": "01000000000",
                "amount": "50.00",
                "callback_url": "http://app:8000/callbacks/topupnet",
            },
            success_codes=(200, 202),
            success_marker='"status":"ACCEPTED"',
        )


class EventsUser(HttpUser):
    abstract = True
    host = f"http://127.0.0.1:{EVENT_PUBLISHER_PORT}"
    wait_time = constant_throughput(USER_THROUGHPUT)

    @task
    def publish_payment_completed(self) -> None:
        self.client.post("/publish", name="publish PaymentCompleted")


class PaymentsUser(HttpUser):
    abstract = True
    host = "http://app:8000"
    wait_time = constant_throughput(USER_THROUGHPUT)

    @task
    def pay(self) -> None:
        raise RuntimeError("PAYMENT_FLOW_READY is not yes; payment load is unavailable")


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, math.ceil(percentile * len(ordered)) - 1)]


def _start_event_publisher() -> None:
    global _EVENT_PUBLISHER_PROCESS
    helper = Path(__file__).with_name("event_publisher.py")
    environment = os.environ.copy()
    environment["EVENT_PUBLISHER_PORT"] = str(EVENT_PUBLISHER_PORT)
    _EVENT_PUBLISHER_PROCESS = subprocess.Popen(
        [sys.executable, str(helper)],
        env=environment,
    )
    health_url = f"http://127.0.0.1:{EVENT_PUBLISHER_PORT}/health"
    for _ in range(60):
        if _EVENT_PUBLISHER_PROCESS.poll() is not None:
            exit_code = _EVENT_PUBLISHER_PROCESS.returncode
            _EVENT_PUBLISHER_PROCESS = None
            raise RuntimeError(
                f"Event publisher helper exited before becoming ready: {exit_code}"
            )
        try:
            with urlopen(health_url, timeout=1) as response:
                if response.status == 200:
                    return
        except URLError:
            time.sleep(0.5)
    _stop_event_publisher()
    raise TimeoutError("Event publisher helper did not become ready within 30 seconds")


def _stop_event_publisher() -> None:
    global _EVENT_PUBLISHER_PROCESS
    if _EVENT_PUBLISHER_PROCESS is None:
        return
    if _EVENT_PUBLISHER_PROCESS.poll() is None:
        _EVENT_PUBLISHER_PROCESS.terminate()
        try:
            _EVENT_PUBLISHER_PROCESS.wait(timeout=10)
        except subprocess.TimeoutExpired:
            _EVENT_PUBLISHER_PROCESS.kill()
            _EVENT_PUBLISHER_PROCESS.wait(timeout=10)
    _EVENT_PUBLISHER_PROCESS = None


def _record_request(
    request_type: str,
    name: str,
    response_time: float,
    response_length: int,
    response: Any,
    context: dict[str, Any],
    exception: Exception | None,
    **_: Any,
) -> None:
    del request_type, name, response_length, response, context
    if _STARTED_AT is None:
        return
    elapsed = time.perf_counter() - _STARTED_AT
    if not RAMP_SECONDS <= elapsed < RAMP_SECONDS + DURATION_SECONDS:
        return
    global _WINDOW_REQUESTS, _WINDOW_FAILURES
    _WINDOW_REQUESTS += 1
    _WINDOW_FAILURES += int(exception is not None)
    _WINDOW_LATENCIES.append(response_time)


def _start_test(environment: Any, **_: Any) -> None:
    del environment
    global _STARTED_AT
    _STARTED_AT = time.perf_counter()
    if SCENARIO == "mocks":
        _post_behavior(
            "http://electroco-mock:9001",
            {"mode": "normal"},
        )
        _post_behavior(
            "http://aquaco-mock:9002",
            (
                {"mode": "normal", "normal_delay_seconds": 0}
                if os.getenv("AQUACO_FAST", "").lower() == "true"
                else {"mode": "normal"}
            ),
        )
        _post_behavior(
            "http://topupnet-mock:9003",
            {
                "mode": "normal",
                "callback_result": "none",
                "callback_delay_seconds": 0,
            },
        )
    elif SCENARIO == "events":
        _start_event_publisher()


def _stop_test(environment: Any, **_: Any) -> None:
    del environment
    _stop_event_publisher()

    request_count = _WINDOW_REQUESTS
    failure_rate = (
        100 * _WINDOW_FAILURES / request_count if request_count else 0.0
    )
    achieved_rate = request_count / DURATION_SECONDS
    p50 = _percentile(_WINDOW_LATENCIES, 0.50)
    p95 = _percentile(_WINDOW_LATENCIES, 0.95)
    p99 = _percentile(_WINDOW_LATENCIES, 0.99)

    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    summary_path = EVIDENCE_DIR / f"{RUN_LABEL}-{DURATION_SECONDS}s-summary.csv"
    with summary_path.open("w", newline="", encoding="utf-8") as summary_file:
        writer = csv.DictWriter(
            summary_file,
            fieldnames=(
                "scenario",
                "target_rate",
                "user_count",
                "user_throughput_per_second",
                "window_seconds",
                "requests",
                "achieved_requests_per_second",
                "failures",
                "failure_rate_percent",
                "p50_ms",
                "p95_ms",
                "p99_ms",
            ),
        )
        writer.writeheader()
        writer.writerow(
            {
                "scenario": SCENARIO,
                "target_rate": TARGET_RATE,
                "user_count": USER_COUNT,
                "user_throughput_per_second": f"{USER_THROUGHPUT:.2f}",
                "window_seconds": DURATION_SECONDS,
                "requests": request_count,
                "achieved_requests_per_second": f"{achieved_rate:.2f}",
                "failures": _WINDOW_FAILURES,
                "failure_rate_percent": f"{failure_rate:.2f}",
                "p50_ms": f"{p50:.2f}",
                "p95_ms": f"{p95:.2f}",
                "p99_ms": f"{p99:.2f}",
            }
        )
    print(
        f"Measured window: {DURATION_SECONDS}s after {RAMP_SECONDS}s ramp; "
        f"users={USER_COUNT}; target_rps={TARGET_RATE}; "
        f"per_user_rps={USER_THROUGHPUT:.2f}; "
        f"requests={request_count}; achieved_rps={achieved_rate:.2f}; "
        f"failures={_WINDOW_FAILURES}; failure_rate={failure_rate:.2f}%; "
        f"p50={p50:.2f}ms; p95={p95:.2f}ms; p99={p99:.2f}ms"
    )
    print(f"Summary CSV: {summary_path}")


if DURATION_SECONDS < 1:
    raise ValueError("DURATION_SECONDS must be positive")
if SCENARIO not in {"mocks", "events", "payments"}:
    raise ValueError(f"Unsupported SCENARIO: {SCENARIO}")
if SCENARIO == "payments" and os.getenv("PAYMENT_FLOW_READY") != "yes":
    raise RuntimeError("PAYMENT_FLOW_READY=no; use mocks or events")

events.request.add_listener(_record_request)
events.test_start.add_listener(_start_test)
events.test_stop.add_listener(_stop_test)

_SCENARIO_USERS: dict[str, type[User]] = {
    "mocks": MockBillerUser,
    "events": EventsUser,
    "payments": PaymentsUser,
}
SelectedScenarioUser = type(
    "SelectedScenarioUser",
    (_SCENARIO_USERS[SCENARIO],),
    {"abstract": False},
)
