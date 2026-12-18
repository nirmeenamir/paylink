"""Run the PayLink demo scenarios against a running stack.

Usage:
    python scripts/demo_flow.py
    python scripts/demo_flow.py --only pay
    python scripts/demo_flow.py --only fail
    python scripts/demo_flow.py --only unknown
"""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from uuid import uuid4

import httpx2 as httpx


class DemoError(Exception):
    """A demo step failed with a user-actionable message."""


def _check(response: httpx.Response, label: str) -> httpx.Response:
    if not 200 <= response.status_code < 300:
        raise DemoError(f"{label} failed (HTTP {response.status_code}).")
    return response


async def _request(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    label: str,
    **kwargs: object,
) -> httpx.Response:
    try:
        response = await client.request(method, url, **kwargs)
    except httpx.HTTPError as exc:
        raise DemoError(f"{label} could not reach the service.") from exc
    return _check(response, label)


async def _reset_mock(client: httpx.AsyncClient, mock_control: str) -> None:
    await _request(
        client,
        "POST",
        f"{mock_control}/_control/reset",
        label="ElectroCo reset",
    )


async def _set_mock_behavior(
    client: httpx.AsyncClient, mock_control: str, behavior: dict[str, object]
) -> None:
    await _request(
        client,
        "POST",
        f"{mock_control}/_control/behavior",
        label="ElectroCo behavior setup",
        json=behavior,
    )


async def _customer(
    client: httpx.AsyncClient, base_url: str
) -> tuple[dict[str, str], str]:
    unique = uuid4().hex
    phone = f"010{int(unique[:8], 16) % 100_000_000:08d}"
    password = f"Demo-{unique[:16]}!"
    params = {
        "name": "PayLink Demo",
        "phone": phone,
        "email": f"demo-{unique}@example.com",
        "password": password,
    }
    registration = await _request(
        client,
        "POST",
        f"{base_url}/api/auth/register",
        label="Customer registration",
        params=params,
    )
    if not isinstance(registration.json(), list):
        raise DemoError("Registration response did not contain the expected token.")

    login = await _request(
        client,
        "POST",
        f"{base_url}/api/auth/login",
        label="Customer login",
        json={"phone": phone, "password": password},
    )
    login_data = login.json()
    token_data = login_data[0] if isinstance(login_data, list) and login_data else {}
    token = token_data.get("access_token") if isinstance(token_data, dict) else None
    if not isinstance(token, str):
        raise DemoError("Login response did not contain an access token.")
    headers = {"Authorization": f"Bearer {token}"}

    services_response = await _request(
        client,
        "GET",
        f"{base_url}/billers/ELECTROCO/services",
        label="ElectroCo service lookup",
        headers=headers,
    )
    services = services_response.json()
    if not isinstance(services, list) or not services:
        raise DemoError(
            "The ELECTROCO catalog is empty. Seed it with "
            "`docker compose -p paylink exec -T app "
            "python -m src.biller_catalog.seed`, then seed fees with "
            "`docker compose -p paylink exec -T app python -m src.fees.seed`."
        )
    service_id = services[0].get("id")
    if not isinstance(service_id, str):
        raise DemoError("The ELECTROCO service response did not contain an id.")
    return headers, service_id


async def _wallet_balance(
    client: httpx.AsyncClient, base_url: str, headers: dict[str, str]
) -> Decimal:
    response = await _request(
        client,
        "GET",
        f"{base_url}/api/wallet/me",
        label="Wallet lookup",
        headers=headers,
    )
    wallet = response.json()
    if not isinstance(wallet, dict):
        raise DemoError("Wallet response did not contain a wallet object.")
    value = wallet.get("available_balance")
    try:
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise DemoError("Wallet response did not contain a valid balance.") from exc


async def _fund_wallet(
    client: httpx.AsyncClient, base_url: str, headers: dict[str, str]
) -> Decimal:
    await _request(
        client,
        "POST",
        f"{base_url}/api/wallet/topup",
        label="Wallet top-up",
        headers=headers,
        json={"amount": "1000.00", "description": "Demo wallet funding"},
    )
    return await _wallet_balance(client, base_url, headers)


async def _create_payment(
    client: httpx.AsyncClient,
    base_url: str,
    headers: dict[str, str],
    service_id: str,
    *,
    meter_number: str,
    amount: str,
) -> dict[str, object]:
    response = await _request(
        client,
        "POST",
        f"{base_url}/api/payments",
        label="Payment request",
        headers=headers,
        json={
            "idempotency_key": f"demo-{uuid4().hex}",
            "service_id": service_id,
            "bill_reference": "EC-BILL-0001",
            "fields": {"meter_number": meter_number},
            "amount": amount,
        },
    )
    payment = response.json()
    if not isinstance(payment, dict):
        raise DemoError("Payment response did not contain a payment object.")
    if not isinstance(payment.get("id"), str):
        raise DemoError("Payment response did not contain a payment id.")
    return payment


async def _run_pay(
    client: httpx.AsyncClient, base_url: str
) -> tuple[str, Decimal, Decimal]:
    headers, service_id = await _customer(client, base_url)
    before = await _fund_wallet(client, base_url, headers)
    payment = await _create_payment(
        client,
        base_url,
        headers,
        service_id,
        meter_number="10000001",
        amount="350.00",
    )
    after = await _wallet_balance(client, base_url, headers)
    state = payment.get("state")
    if state != "COMPLETED":
        raise DemoError(f"PAY expected COMPLETED but received {state!r}.")
    return payment["id"], before, after


async def _run_fail(
    client: httpx.AsyncClient, base_url: str
) -> tuple[str, Decimal, Decimal]:
    headers, service_id = await _customer(client, base_url)
    before = await _fund_wallet(client, base_url, headers)
    payment = await _create_payment(
        client,
        base_url,
        headers,
        service_id,
        meter_number="10000003",
        amount="200.00",
    )
    after = await _wallet_balance(client, base_url, headers)
    state = payment.get("state")
    if state != "REFUNDED":
        raise DemoError(f"FAIL expected REFUNDED but received {state!r}.")
    if before != after:
        raise DemoError(
            f"FAIL expected the wallet to be restored ({before:.2f}), "
            f"but it is {after:.2f}."
        )
    return payment["id"], before, after


async def _run_unknown(
    client: httpx.AsyncClient,
    base_url: str,
    mock_control: str,
    project: str,
) -> tuple[str, str, Decimal, Decimal]:
    await _set_mock_behavior(
        client,
        mock_control,
        {"mode": "drop_request", "hang_seconds": 30},
    )
    headers, service_id = await _customer(client, base_url)
    before = await _fund_wallet(client, base_url, headers)
    payment = await _create_payment(
        client,
        base_url,
        headers,
        service_id,
        meter_number="10000002",
        amount="80.00",
    )
    initial_state = payment.get("state")
    if initial_state != "UNKNOWN":
        raise DemoError(
            f"UNKNOWN scenario expected initial UNKNOWN but received "
            f"{initial_state!r}."
        )

    day = datetime.now(UTC).date().isoformat()
    command = [
        "docker",
        "compose",
        "-p",
        project,
        "exec",
        "-T",
        "reconciliation-worker",
        "python",
        "-m",
        "src.workers.reconciliation",
        "--run-now",
        "--day",
        day,
    ]
    try:
        reconciliation = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DemoError("The reconciliation worker command could not complete.") from exc
    if reconciliation.returncode != 0:
        raise DemoError(
            "The reconciliation worker command failed "
            f"(exit code {reconciliation.returncode})."
        )

    payment_id = payment.get("id")
    if not isinstance(payment_id, str):
        raise DemoError("Payment response did not contain a payment id.")
    final_payment: dict[str, object] | None = None
    deadline = asyncio.get_running_loop().time() + 30
    while asyncio.get_running_loop().time() < deadline:
        response = await _request(
            client,
            "GET",
            f"{base_url}/api/payments/{payment_id}",
            label="Final payment lookup",
            headers=headers,
        )
        current = response.json()
        if isinstance(current, dict):
            final_payment = current
            if current.get("state") != "UNKNOWN":
                break
        await asyncio.sleep(0.5)

    final_state = final_payment.get("state") if final_payment else None
    if final_state != "REFUNDED":
        raise DemoError(
            f"UNKNOWN reconciliation expected REFUNDED but received "
            f"{final_state!r}."
        )
    after = await _wallet_balance(client, base_url, headers)
    if before != after:
        raise DemoError(
            f"UNKNOWN reconciliation expected the wallet to be restored "
            f"({before:.2f}), but it is {after:.2f}."
        )
    return payment_id, str(final_state), before, after


async def run(args: argparse.Namespace) -> None:
    base_url = args.base_url.rstrip("/")
    mock_control = args.mock_control.rstrip("/")
    selected = args.only or ["pay", "fail", "unknown"]

    async with httpx.AsyncClient(timeout=30.0) as client:
        await _reset_mock(client, mock_control)
        try:
            for index, scenario in enumerate(selected, start=1):
                if index > 1:
                    await _reset_mock(client, mock_control)
                if scenario == "pay":
                    payment_id, before, after = await _run_pay(client, base_url)
                    print(
                        f"[{index}/{len(selected)}] PAY -> state=COMPLETED "
                        f"wallet {before:.2f} -> {after:.2f} "
                        f"payment_id={payment_id}"
                    )
                elif scenario == "fail":
                    payment_id, before, after = await _run_fail(client, base_url)
                    print(
                        f"[{index}/{len(selected)}] FAIL -> state=REFUNDED "
                        f"wallet {before:.2f} -> {after:.2f} "
                        f"payment_id={payment_id}"
                    )
                else:
                    payment_id, state, before, after = await _run_unknown(
                        client, base_url, mock_control, args.project
                    )
                    print(
                        f"[{index}/{len(selected)}] UNKNOWN -> "
                        f"initial=UNKNOWN final={state} "
                        f"wallet {before:.2f} -> {after:.2f} "
                        f"payment_id={payment_id}"
                    )
        finally:
            await _reset_mock(client, mock_control)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=("pay", "fail", "unknown"), action="append")
    parser.add_argument("--base-url", default="http://localhost:8000")
    parser.add_argument("--mock-control", default="http://localhost:9001")
    parser.add_argument("--project", default="paylink")
    args = parser.parse_args()
    try:
        asyncio.run(run(args))
    except DemoError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except httpx.HTTPError:
        print("ERROR: an HTTP request failed.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
