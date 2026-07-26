#!/usr/bin/env python3
import argparse
import asyncio
import json
import random
import statistics
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import aiohttp


@dataclass
class Endpoint:
    name: str
    path: str
    weight: int
    url: str


@dataclass
class Scenario:
    name: str
    duration: int
    request_delay: float
    concurrent_users: int


@dataclass
class Metrics:
    total_requests: int = 0
    successful_requests: int = 0
    failed_requests: int = 0
    response_times: List[float] = None

    def __post_init__(self):
        if self.response_times is None:
            self.response_times = []

    def add(self, latency: Optional[float], success: bool) -> None:
        self.total_requests += 1
        if success:
            self.successful_requests += 1
            if latency is not None:
                self.response_times.append(latency)
        else:
            self.failed_requests += 1

    def avg_latency(self) -> float:
        if not self.response_times:
            return 0.0
        return statistics.mean(self.response_times)


def load_config(config_path: Path) -> Dict[str, Any]:
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    with config_path.open("r", encoding="utf-8") as config_file:
        return json.load(config_file)


def build_endpoints(config: Dict[str, Any], base_url: str) -> List[Endpoint]:
    endpoints = []
    for endpoint_config in config.get("endpoints", []):
        name = endpoint_config["name"]
        path = endpoint_config["path"]
        weight = int(endpoint_config.get("weight", 1))
        custom_url = endpoint_config.get("url")
        url = custom_url or f"{base_url.rstrip('/')}/{path.lstrip('/')}"
        endpoints.append(Endpoint(name=name, path=path, weight=weight, url=url))
    if not endpoints:
        raise ValueError("No endpoints defined in configuration.")
    return endpoints


def build_scenarios(config: Dict[str, Any]) -> List[Scenario]:
    scenario_configs = config.get("scenarios", {})
    phases = []
    for name in ["normal", "peak", "cooldown"]:
        scenario_data = scenario_configs.get(name)
        if scenario_data:
            duration = int(scenario_data["duration"])
            request_delay = float(scenario_data.get("request_delay", 1.0))
            concurrent_users = int(scenario_data.get("concurrent_users", 1))
            phases.append(Scenario(name=name, duration=duration, request_delay=request_delay, concurrent_users=concurrent_users))
        elif name == "cooldown" and "normal" in scenario_configs:
            # fallback to normal if no explicit cooldown phase exists
            normal_data = scenario_configs["normal"]
            phases.append(
                Scenario(
                    name="cooldown",
                    duration=int(normal_data["duration"]),
                    request_delay=float(normal_data.get("request_delay", 1.0)),
                    concurrent_users=int(normal_data.get("concurrent_users", 1)),
                )
            )
    if len(phases) < 2:
        raise ValueError("Configuration must define at least normal and peak scenarios.")
    return phases


def weighted_endpoint_picker(endpoints: List[Endpoint]) -> Endpoint:
    weights = [endpoint.weight for endpoint in endpoints]
    return random.choices(endpoints, weights=weights, k=1)[0]


def timestamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


async def send_request(session: aiohttp.ClientSession, endpoint: Endpoint, metrics: Metrics) -> None:
    start_time = time.perf_counter()
    try:
        async with session.get(endpoint.url, timeout=aiohttp.ClientTimeout(total=30)) as response:
            latency = time.perf_counter() - start_time
            success = 200 <= response.status < 300
            metrics.add(latency, success)
    except (aiohttp.ClientError, asyncio.TimeoutError) as error:
        metrics.add(None, False)
        print(f"[{timestamp()}] Request failed: {endpoint.name} {endpoint.url} -> {error}")
    except Exception as error:
        metrics.add(None, False)
        print(f"[{timestamp()}] Unexpected error: {error}")


async def run_phase(phase: Scenario, endpoints: List[Endpoint], metrics: Metrics) -> None:
    print(f"[{timestamp()}] Starting phase '{phase.name}' for {phase.duration}s with {phase.concurrent_users} users and {phase.request_delay}s delay")
    stop_time = time.monotonic() + phase.duration
    semaphore = asyncio.Semaphore(phase.concurrent_users)
    active_tasks: List[asyncio.Task] = []

    async with aiohttp.ClientSession() as session:
        async def worker(worker_id: int) -> None:
            while time.monotonic() < stop_time:
                endpoint = weighted_endpoint_picker(endpoints)
                async with semaphore:
                    await send_request(session, endpoint, metrics)
                await asyncio.sleep(phase.request_delay)

        for user_id in range(phase.concurrent_users):
            active_tasks.append(asyncio.create_task(worker(user_id)))

        if active_tasks:
            await asyncio.gather(*active_tasks, return_exceptions=True)

    print(f"[{timestamp()}] Completed phase '{phase.name}'. Sent {metrics.total_requests} requests so far.")


def print_summary(metrics: Metrics) -> None:
    avg_latency = metrics.avg_latency()
    print("\n=== Workload Summary ===")
    print(f"Total Requests:   {metrics.total_requests}")
    print(f"Succeeded:        {metrics.successful_requests}")
    print(f"Failed:           {metrics.failed_requests}")
    print(f"Average Latency:  {avg_latency:.3f}s")
    print("========================\n")


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Spring PetClinic workload generator")
    parser.add_argument(
        "--config",
        type=str,
        default="workload-config.json",
        help="Path to the workload configuration JSON file",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_arguments()
    config_path = Path(args.config)
    if not config_path.is_absolute():
        config_path = Path(__file__).resolve().parent / config_path

    try:
        config = load_config(config_path)
        base_url = config.get("base_url", "http://localhost:8080")
        endpoints = build_endpoints(config, base_url)
        scenarios = build_scenarios(config)

        metrics = Metrics()
        print(f"[{timestamp()}] Loaded config from {config_path}")
        print(f"[{timestamp()}] Using base URL: {base_url}")

        for scenario in scenarios:
            phase_metrics = Metrics()
            awaitable = run_phase(scenario, endpoints, phase_metrics)
            asyncio.run(awaitable)
            metrics.total_requests += phase_metrics.total_requests
            metrics.successful_requests += phase_metrics.successful_requests
            metrics.failed_requests += phase_metrics.failed_requests
            metrics.response_times.extend(phase_metrics.response_times)

        print_summary(metrics)
        return 0
    except Exception as error:
        print(f"[{timestamp()}] Error: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
