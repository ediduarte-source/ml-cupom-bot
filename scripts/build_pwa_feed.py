#!/usr/bin/env python3
"""Gera o feed JSON multi-loja (docs/data/coupons.json) consumido pelo Web App (PWA)."""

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

from ml_cupom.models import CouponSource  # noqa: E402
from ml_cupom.sources.aggregators import fetch_aggregator_coupons  # noqa: E402
from ml_cupom.sources.manual import load_manual_coupons  # noqa: E402
from ml_cupom.sources.telegram import fetch_telegram_coupons_all_stores  # noqa: E402
from ml_cupom.stores import SUPPORTED_STORES, get_store_config  # noqa: E402
from ml_cupom.utils import (  # noqa: E402
    DEFAULT_MAX_COUPON_AGE_HOURS,
    deduplicate_coupons,
    is_coupon_active,
)

OUTPUT_PATH = ROOT_DIR / "docs" / "data" / "coupons.json"


def _load_previous_first_seen() -> dict[tuple[str, str], str]:
    """Carrega o timestamp de primeira detecção por (loja, código) do feed anterior."""
    if not OUTPUT_PATH.exists():
        return {}
    try:
        prev = json.loads(OUTPUT_PATH.read_text(encoding="utf-8"))
        mapping: dict[tuple[str, str], str] = {}
        stores_obj = prev.get("stores")
        if isinstance(stores_obj, dict):
            for store_id, store_data in stores_obj.items():
                for item in store_data.get("coupons", []):
                    code = str(item.get("code") or "").strip().upper()
                    ts = str(item.get("first_seen_at") or item.get("published_at") or "").strip()
                    if code and ts:
                        mapping[(store_id, code)] = ts
        for item in prev.get("coupons", []):
            code = str(item.get("code") or "").strip().upper()
            store_id = str(item.get("store") or "mercadolivre").strip().lower()
            ts = str(item.get("first_seen_at") or item.get("published_at") or "").strip()
            if code and ts and (store_id, code) not in mapping:
                mapping[(store_id, code)] = ts
        return mapping
    except Exception:
        return {}


def _normalize_iso(raw: str) -> str:
    """Normaliza datas ISO (incluindo offset -0300 sem dois-pontos) para UTC ISO 8601."""
    if not raw:
        return ""
    candidate = raw.strip()
    try:
        dt = datetime.fromisoformat(candidate)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except ValueError:
        return ""


async def build_feed() -> dict:
    previous_seen = _load_previous_first_seen()
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()

    manual_ml = load_manual_coupons(ROOT_DIR / "cupons.txt")

    aggregator_tasks = [fetch_aggregator_coupons(store=s) for s in SUPPORTED_STORES]
    telegram_task = fetch_telegram_coupons_all_stores()
    *aggregator_batches, telegram_by_store = await asyncio.gather(
        *aggregator_tasks,
        telegram_task,
    )

    stores_payload: dict[str, dict] = {}
    for store_id, agg_coupons in zip(SUPPORTED_STORES, aggregator_batches):
        store_cfg = get_store_config(store_id)
        manual_for_store = manual_ml if store_id == "mercadolivre" else []
        tg_coupons = telegram_by_store.get(store_id, [])
        coupons = deduplicate_coupons(manual_for_store + tg_coupons + agg_coupons)

        serialized: list[dict] = []
        by_origin: Counter[str] = Counter()
        for coupon in coupons:
            pub_iso = _normalize_iso(coupon.published_at)
            first_seen = pub_iso or previous_seen.get((store_id, coupon.code)) or now_iso
            if coupon.source != CouponSource.MANUAL and not is_coupon_active(
                first_seen,
                max_age_hours=DEFAULT_MAX_COUPON_AGE_HOURS,
                now=now_dt,
            ):
                continue
            item = coupon.to_dict()
            item["store"] = store_id
            item["first_seen_at"] = first_seen
            serialized.append(item)
            by_origin[coupon.origin_detail or coupon.source.value] += 1

        stores_payload[store_id] = {
            "id": store_cfg.id,
            "name": store_cfg.name,
            "total": len(serialized),
            "sources": dict(by_origin),
            "coupons": serialized,
        }

    ml_data = stores_payload["mercadolivre"]
    payload = {
        "updated_at": now_iso,
        "total": ml_data["total"],
        "sources": ml_data["sources"],
        "coupons": ml_data["coupons"],
        "stores": stores_payload,
    }
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return payload


if __name__ == "__main__":
    data = asyncio.run(build_feed())
    summary = ", ".join(f"{k}: {v['total']}" for k, v in data["stores"].items())
    print(f"Feed multi-loja gerado em {OUTPUT_PATH} ({summary})")
