"""Busca de produtos, simulação de cupom + frete, histórico de preço e monitoramento."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from .models import Coupon
from .sources.aggregators import DEFAULT_HEADERS
from .utils import parse_brl

DEFAULT_TRACKER_FILE = Path("tracked_products.json")

_PCT_RE = re.compile(r"(\d{1,3})\s*%")
_BRL_RE = re.compile(r"R\$\s*(\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?|\d+(?:,\d{1,2})?)", re.IGNORECASE)
_MIN_RE = re.compile(
    r"(?:acima\s+de|m[ií]n(?:imo)?\.?\s*(?:de)?|em\s+compras\s+de)\s*R\$\s*(\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?|\d+)",
    re.IGNORECASE,
)
_CAP_RE = re.compile(
    r"(?:limite|m[aá]x(?:imo)?\.?)\s*(?:de)?\s*R\$\s*(\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?|\d+)",
    re.IGNORECASE,
)


@dataclass(slots=True)
class ProductOffer:
    title: str
    store: str
    price: float
    shipping: float
    free_shipping: bool
    url: str
    thumbnail: str = ""
    best_coupon_code: str = ""
    best_coupon_discount: float = 0.0
    final_price: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class PriceSnapshot:
    timestamp: str
    min_price: float
    avg_price: float
    best_store: str = "mercadolivre"
    best_coupon: str = ""


@dataclass(slots=True)
class TrackedProduct:
    query: str
    target_price: float | None = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    history: list[PriceSnapshot] = field(default_factory=list)

    @property
    def lowest_price(self) -> float | None:
        return min((h.min_price for h in self.history), default=None)

    @property
    def latest_price(self) -> float | None:
        return self.history[-1].min_price if self.history else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "target_price": self.target_price,
            "created_at": self.created_at,
            "history": [asdict(h) for h in self.history],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TrackedProduct":
        return cls(
            query=str(data.get("query") or "").strip(),
            target_price=data.get("target_price"),
            created_at=str(data.get("created_at") or datetime.now(timezone.utc).isoformat()),
            history=[PriceSnapshot(**h) for h in data.get("history", []) if isinstance(h, dict)],
        )


def estimate_coupon_discount(price: float, coupon: Coupon) -> float:
    """Estima o desconto em R$ de um cupom para um produto de preço `price`."""
    if price <= 0:
        return 0.0
    text = f"{coupon.discount_label} {coupon.description}".strip()
    if not text:
        return 0.0

    min_purchase = coupon.min_purchase
    if min_purchase is None:
        m_min = _MIN_RE.search(text)
        if m_min:
            min_purchase = parse_brl(f"R$ {m_min.group(1)}")
    if min_purchase is not None and price < min_purchase:
        return 0.0

    cap: float | None = None
    m_cap = _CAP_RE.search(text)
    if m_cap:
        cap = parse_brl(f"R$ {m_cap.group(1)}")

    discount = 0.0
    m_pct = _PCT_RE.search(coupon.discount_label or text)
    if m_pct:
        pct = min(int(m_pct.group(1)), 90)
        discount = round(price * (pct / 100.0), 2)
        if cap is not None:
            discount = min(discount, cap)
    else:
        m_brl = _BRL_RE.search(coupon.discount_label or text)
        if m_brl:
            val = parse_brl(f"R$ {m_brl.group(1)}") or 0.0
            # Evita desconto maior que o próprio preço
            if val < price:
                discount = round(val, 2)

    return max(0.0, min(discount, price))


def pick_best_coupon_for_price(price: float, coupons: list[Coupon]) -> tuple[Coupon | None, float]:
    """Escolhe o cupom que gera o maior desconto estimado para o preço informado."""
    best_coupon: Coupon | None = None
    best_discount = 0.0
    for coupon in coupons:
        disc = estimate_coupon_discount(price, coupon)
        if disc > best_discount:
            best_discount = disc
            best_coupon = coupon
    return best_coupon, best_discount


def _find_buscape_hits(obj: Any, depth: int = 0) -> list[dict[str, Any]]:
    if depth > 7:
        return []
    if (
        isinstance(obj, list)
        and obj
        and isinstance(obj[0], dict)
        and "name" in obj[0]
        and "price" in obj[0]
    ):
        return obj
    if isinstance(obj, dict):
        for val in obj.values():
            found = _find_buscape_hits(val, depth + 1)
            if found:
                return found
    return []


def _normalize_store_from_merchant(merchant_name: str) -> str:
    low = (merchant_name or "").lower()
    if "mercado livre" in low or "meli" in low:
        return "mercadolivre"
    if "shopee" in low:
        return "shopee"
    if "amazon" in low:
        return "amazon"
    if "aliexpress" in low:
        return "aliexpress"
    return merchant_name.strip() or "mercadolivre"


async def search_mercadolivre_offers(
    query: str,
    limit: int = 10,
    timeout_seconds: float = 15.0,
) -> list[ProductOffer]:
    """Busca ofertas reais multi-loja via Buscapé (HTTP 200, sem API bloqueada)."""
    from bs4 import BeautifulSoup

    url = "https://www.buscape.com.br/search"
    async with httpx.AsyncClient(
        headers=DEFAULT_HEADERS,
        timeout=timeout_seconds,
        follow_redirects=True,
    ) as client:
        response = await client.get(url, params={"q": query})
        if response.status_code != 200:
            return []

    soup = BeautifulSoup(response.text, "html.parser")
    nd = soup.find("script", id="__NEXT_DATA__")
    if not nd or not nd.string:
        return []
    try:
        data = json.loads(nd.string)
    except json.JSONDecodeError:
        return []

    hits = _find_buscape_hits(data)
    offers: list[ProductOffer] = []
    for item in hits[:limit]:
        try:
            price = float(item.get("price") or 0.0)
        except (TypeError, ValueError):
            continue
        if price <= 0:
            continue
        best_offer = item.get("bestOffer") if isinstance(item.get("bestOffer"), dict) else {}
        merchant = str(
            best_offer.get("merchantName")
            or best_offer.get("storeName")
            or "Buscapé"
        )
        store_id = _normalize_store_from_merchant(merchant)
        raw_url = str(item.get("url") or "")
        full_url = raw_url if raw_url.startswith("http") else f"https://www.buscape.com.br{raw_url}"
        img = item.get("image")
        thumb = img.get("url", "") if isinstance(img, dict) else (str(img) if img else "")
        offers.append(
            ProductOffer(
                title=str(item.get("name") or "").strip(),
                store=store_id,
                price=round(price, 2),
                shipping=0.0,
                free_shipping=False,
                url=full_url,
                thumbnail=thumb,
                final_price=round(price, 2),
            )
        )
    return offers


def apply_coupons_to_offers(
    offers: list[ProductOffer],
    coupons_by_store: dict[str, list[Coupon]],
) -> list[ProductOffer]:
    """Aplica a simulação do melhor cupom ativo + frete e ordena pelo menor preço final."""
    enriched: list[ProductOffer] = []
    for offer in offers:
        store_coupons = coupons_by_store.get(offer.store, [])
        best_coupon, discount = pick_best_coupon_for_price(offer.price, store_coupons)
        final_price = round(max(0.0, offer.price - discount) + offer.shipping, 2)
        enriched.append(
            ProductOffer(
                title=offer.title,
                store=offer.store,
                price=offer.price,
                shipping=offer.shipping,
                free_shipping=offer.free_shipping,
                url=offer.url,
                thumbnail=offer.thumbnail,
                best_coupon_code=best_coupon.code if best_coupon else "",
                best_coupon_discount=discount,
                final_price=final_price,
            )
        )
    enriched.sort(key=lambda o: o.final_price)
    return enriched


def load_tracked_products(path: Path = DEFAULT_TRACKER_FILE) -> list[TrackedProduct]:
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return [TrackedProduct.from_dict(item) for item in raw if isinstance(item, dict)]
    except Exception:
        return []


def save_tracked_products(
    products: list[TrackedProduct],
    path: Path = DEFAULT_TRACKER_FILE,
) -> None:
    path.write_text(
        json.dumps([p.to_dict() for p in products], indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def record_price_snapshot(
    product: TrackedProduct,
    offers: list[ProductOffer],
    now: datetime | None = None,
) -> PriceSnapshot | None:
    """Registra um novo ponto no histórico de preços de um produto monitorado."""
    if not offers:
        return None
    best = min(offers, key=lambda o: o.final_price)
    avg = round(sum(o.final_price for o in offers) / len(offers), 2)
    snap = PriceSnapshot(
        timestamp=(now or datetime.now(timezone.utc)).isoformat(),
        min_price=best.final_price,
        avg_price=avg,
        best_store=best.store,
        best_coupon=best.best_coupon_code,
    )
    product.history.append(snap)
    # Mantém os últimos 90 registros por produto
    if len(product.history) > 90:
        product.history = product.history[-90:]
    return snap
