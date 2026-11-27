#!/usr/bin/env python3
"""Gera o feed JSON (docs/data/coupons.json) consumido pelo Web App (PWA)."""

from __future__ import annotations

import asyncio
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from ml_cupom.sources import fetch_aggregator_coupons, load_manual_coupons  # noqa: E402
from ml_cupom.utils import deduplicate_coupons  # noqa: E402

OUTPUT_PATH = ROOT_DIR / "docs" / "data" / "coupons.json"


async def build_feed() -> dict:
    manual = load_manual_coupons(ROOT_DIR / "cupons.txt")
    aggregator = await fetch_aggregator_coupons()
    coupons = deduplicate_coupons(manual + aggregator)

    by_origin = Counter(c.origin_detail or c.source.value for c in coupons)

    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "total": len(coupons),
        "sources": dict(by_origin),
        "coupons": [c.to_dict() for c in coupons],
    }
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return payload


if __name__ == "__main__":
    data = asyncio.run(build_feed())
    print(f"Feed gerado com {data['total']} cupom(ns) em {OUTPUT_PATH}")
