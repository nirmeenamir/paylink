#!/usr/bin/env python3
"""Estimate PayLink deployment costs from one Docker stats sample."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from decimal import Decimal

EC2_T3_MEDIUM_USD_PER_HOUR = Decimal("0.0416")
FARGATE_USD_PER_VCPU_HOUR = Decimal("0.04048")
FARGATE_USD_PER_GB_HOUR = Decimal("0.004445")
FARGATE_USD_PER_VCPU_SECOND = Decimal("0.000011244")
FARGATE_USD_PER_GB_SECOND = Decimal("0.000001235")
RDS_T3_MICRO_MONTHLY_FLOOR_USD = Decimal("13")

HOURS_PER_MONTH = Decimal("730")
SECONDS_PER_HOUR = Decimal("3600")
BUSY_DAY_HOURS = Decimal("24")
BUSY_REPLICA_COUNT = 4
COMPONENTS = ("app", "notifications-worker", "reconciliation-worker", "db", "rabbitmq")
FARGATE_TASK_COMPONENTS = (
    "app",
    "notifications-worker",
    "reconciliation-worker",
    "rabbitmq",
)
FARGATE_SIZES = (
    (Decimal("0.25"), Decimal("0.5")),
    (Decimal("0.25"), Decimal("1")),
    (Decimal("0.25"), Decimal("2")),
    (Decimal("0.5"), Decimal("1")),
    (Decimal("0.5"), Decimal("2")),
    (Decimal("0.5"), Decimal("3")),
    (Decimal("0.5"), Decimal("4")),
    *((Decimal("1"), Decimal(gb)) for gb in range(2, 9)),
    *((Decimal("2"), Decimal(gb)) for gb in range(4, 17)),
)


@dataclass(frozen=True)
class Sample:
    cpu_percent: Decimal
    memory_mib: Decimal


def parse_sample(raw: str) -> tuple[str, Sample]:
    try:
        name, cpu_percent, memory_mib = raw.split(",")
        sample = Sample(Decimal(cpu_percent), Decimal(memory_mib))
    except (ValueError, ArithmeticError) as exc:
        raise argparse.ArgumentTypeError(
            "expected component,cpu_percent,memory_mib"
        ) from exc
    if name not in COMPONENTS or sample.cpu_percent < 0 or sample.memory_mib <= 0:
        raise argparse.ArgumentTypeError("unknown component or invalid resource value")
    return name, sample


def fargate_size(sample: Sample) -> tuple[Decimal, Decimal]:
    measured_vcpu = sample.cpu_percent / Decimal("100")
    measured_gb = sample.memory_mib / Decimal("1024")
    candidates = [
        size
        for size in FARGATE_SIZES
        if size[0] >= measured_vcpu and size[1] >= measured_gb
    ]
    if not candidates:
        raise ValueError("Measured resources exceed the listed Fargate sizes")
    return min(
        candidates,
        key=lambda size: (
            size[0] * FARGATE_USD_PER_VCPU_HOUR
            + size[1] * FARGATE_USD_PER_GB_HOUR,
            size[0],
            size[1],
        ),
    )


def task_hourly_cost(size: tuple[Decimal, Decimal]) -> Decimal:
    vcpu, gb = size
    return vcpu * FARGATE_USD_PER_VCPU_HOUR + gb * FARGATE_USD_PER_GB_HOUR


def money(value: Decimal) -> str:
    return f"${value.quantize(Decimal('0.01'))}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sample",
        action="append",
        required=True,
        type=parse_sample,
        metavar="COMPONENT,CPU_PERCENT,MEMORY_MIB",
        help="one docker stats sample for each priced component",
    )
    args = parser.parse_args()
    samples = dict(args.sample)
    if set(samples) != set(COMPONENTS):
        parser.error(f"provide exactly one sample for each: {', '.join(COMPONENTS)}")

    sizes = {
        name: fargate_size(samples[name])
        for name in FARGATE_TASK_COMPONENTS
    }
    for name in FARGATE_TASK_COMPONENTS:
        sample = samples[name]
        vcpu, gb = sizes[name]
        print(
            f"{name}: CPU={sample.cpu_percent}% memory={sample.memory_mib}MiB "
            f"Fargate={vcpu}vCPU/{gb}GB"
        )
    db_sample = samples["db"]
    print(
        f"db: CPU={db_sample.cpu_percent}% memory={db_sample.memory_mib}MiB "
        "Fargate=excluded (Option C uses RDS)"
    )

    monthly_tasks = sum(
        (
            task_hourly_cost(sizes[name]) * HOURS_PER_MONTH
            for name in FARGATE_TASK_COMPONENTS
        ),
        Decimal("0"),
    )
    fargate_baseline = monthly_tasks + RDS_T3_MICRO_MONTHLY_FLOOR_USD

    extra_replicas = BUSY_REPLICA_COUNT - 1
    extra_seconds = BUSY_DAY_HOURS * SECONDS_PER_HOUR * extra_replicas
    app_and_notifications = (
        sizes["app"],
        sizes["notifications-worker"],
    )
    busy_extra = sum(
        (
            (size[0] * FARGATE_USD_PER_VCPU_SECOND
             + size[1] * FARGATE_USD_PER_GB_SECOND)
            * extra_seconds
            for size in app_and_notifications
        ),
        Decimal("0"),
    )

    ec2_monthly = EC2_T3_MEDIUM_USD_PER_HOUR * HOURS_PER_MONTH
    print("Option A local machine cost: NOT PRICED")
    print(f"Option B EC2 t3.medium monthly (baseline and same-host peak): {money(ec2_monthly)}")
    print(f"Option C Fargate tasks monthly (baseline): {money(monthly_tasks)}")
    print(f"Option C RDS db.t3.micro rough monthly floor: {money(RDS_T3_MICRO_MONTHLY_FLOOR_USD)}")
    print(f"Option C Fargate plus RDS monthly (baseline): {money(fargate_baseline)}")
    print(f"Option C busy-day extra Fargate cost (per-second, 24 hours): {money(busy_extra)}")
    print(
        "Option C Fargate plus RDS monthly (with busy day): "
        f"{money(fargate_baseline + busy_extra)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
