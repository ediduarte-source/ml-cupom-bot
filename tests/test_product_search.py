"""Testes para busca de produtos, simulação de cupom + frete e histórico de preços."""

from datetime import datetime, timezone

from ml_cupom.models import Coupon, CouponSource
from ml_cupom.product_search import (
    ProductOffer,
    TrackedProduct,
    apply_coupons_to_offers,
    estimate_coupon_discount,
    record_price_snapshot,
)


def test_estimate_coupon_discount_pct_with_cap_and_min() -> None:
    c = Coupon(
        code="MELI20",
        source=CouponSource.AGGREGATOR,
        discount_label="20% OFF",
        description="20% OFF acima de R$ 200, limite de R$ 50",
    )
    assert estimate_coupon_discount(150.0, c) == 0.0
    assert estimate_coupon_discount(200.0, c) == 40.0
    assert estimate_coupon_discount(500.0, c) == 50.0


def test_apply_coupons_to_offers_ranks_by_final_price_including_shipping() -> None:
    offers = [
        ProductOffer("Prod A", "mercadolivre", 200.0, 20.0, False, "https://ml/a"),
        ProductOffer("Prod B", "mercadolivre", 210.0, 0.0, True, "https://ml/b"),
    ]
    coupons = {
        "mercadolivre": [
            Coupon("DESC30", CouponSource.AGGREGATOR, discount_label="R$ 30 OFF"),
        ]
    }
    ranked = apply_coupons_to_offers(offers, coupons)
    assert ranked[0].title == "Prod B"
    assert ranked[0].final_price == 180.0
    assert ranked[1].final_price == 190.0


def test_record_price_snapshot_tracks_lowest_price() -> None:
    prod = TrackedProduct(query="Air Fryer", target_price=300.0)
    o1 = [ProductOffer("AF", "mercadolivre", 350.0, 0.0, True, "https://ml/1", final_price=350.0)]
    o2 = [ProductOffer("AF", "mercadolivre", 290.0, 0.0, True, "https://ml/2", final_price=290.0)]
    record_price_snapshot(prod, o1, now=datetime(2026, 12, 25, tzinfo=timezone.utc))
    record_price_snapshot(prod, o2, now=datetime(2026, 12, 26, tzinfo=timezone.utc))
    assert prod.lowest_price == 290.0
    assert prod.latest_price == 290.0
    assert len(prod.history) == 2
