"""Synthetic frame generator used by the scalability benchmark and for extra scenarios.

The hand-authored demo day lives in data/demo_day.txt.  This module produces *arbitrarily
long* streams (hundreds of thousands of frames) with the same caption vocabulary, so we can
measure ingest throughput, query latency and memory growth.  Output is deterministic per seed.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Iterator

from .models import Frame, Telemetry

ZONES = ["Main Gate", "Garage", "Driveway", "Front Door", "Backyard", "Perimeter Fence", "Shed"]
VEHICLES = ["Blue Ford F150 truck", "Silver Honda Civic", "White Amazon van", "Red Toyota Camry",
            "Black Tesla Model3", "Green Jeep Wrangler", "Grey Nissan Altima"]
PEOPLE = ["Person in dark hoodie", "Man in grey jacket", "Delivery person in uniform",
          "Woman in blue jacket", "Person in black cap"]
ANIMALS = ["Fox", "Dog", "Raccoon", "Deer"]
ACTS_V = ["enters through {z}", "parked at {z}", "exits through {z}"]
ACTS_P = ["standing at {z}", "walking near {z}", "loitering at {z}", "carrying package to {z}"]


def random_stream(n_frames: int, seed: int = 0, interval_s: int = 30,
                  start: datetime = datetime(2026, 1, 1)) -> Iterator[Frame]:
    rng = random.Random(seed)
    ts = start
    for fid in range(1, n_frames + 1):
        zone = rng.choice(ZONES)
        r = rng.random()
        if r < 0.45:
            desc = f"No activity at {zone.lower()}"
        elif r < 0.65:
            desc = f"{rng.choice(VEHICLES)} {rng.choice(ACTS_V).format(z=zone.lower())}"
        elif r < 0.92:
            desc = f"{rng.choice(PEOPLE)} {rng.choice(ACTS_P).format(z=zone.lower())}"
        elif r < 0.98:
            desc = f"{rng.choice(ANIMALS)} crossing the {zone.lower()}"
        else:
            desc = f"{rng.choice(PEOPLE)} climbing over perimeter fence; {rng.choice(VEHICLES)} parked at driveway"
        tel = Telemetry(ts=ts, location=zone, alt_m=30 + rng.uniform(-3, 3),
                        battery_pct=max(5.0, 100 - (fid % 400) * 0.2), speed_mps=rng.uniform(0, 5),
                        x_m=rng.uniform(-100, 100), y_m=rng.uniform(-100, 100))
        yield Frame(frame_id=fid, ts=ts, telemetry=tel, description=desc)
        ts += timedelta(seconds=interval_s)
