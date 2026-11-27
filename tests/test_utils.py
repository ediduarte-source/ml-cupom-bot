"""Testes unitários para utilitários de moeda e normalização de cupons."""

from ml_cupom.models import Coupon, CouponSource
from ml_cupom.utils import (
    deduplicate_coupons,
    format_brl,
    is_valid_coupon_code,
    normalize_code,
    parse_brl,
)


def test_parse_brl_formats() -> None:
    assert parse_brl("R$ 1.234,56") == 1234.56
    assert parse_brl("R$\n1.234\n,\n56") == 1234.56
    assert parse_brl("R$50,00") == 50.0
    assert parse_brl("R$ 120") == 120.0
    assert parse_brl("Total: R$\xa089,90") == 89.90
    assert parse_brl("sem valor") is None
    assert parse_brl(None) is None


def test_format_brl() -> None:
    assert format_brl(1234.56) == "R$ 1.234,56"
    assert format_brl(0.0) == "R$ 0,00"
    assert format_brl(None) == "—"


def test_coupon_code_validation_and_normalization() -> None:
    assert normalize_code("  meli10 ") == "MELI10"
    assert is_valid_coupon_code("MELI10")
    assert is_valid_coupon_code("GANHE-20OFF")
    assert not is_valid_coupon_code("CUPOM")
    assert not is_valid_coupon_code("AB")
    assert not is_valid_coupon_code("2026")


def test_deduplicate_coupons_respects_source_priority() -> None:
    coupons = [
        Coupon(code="meli10", source=CouponSource.AGGREGATOR, origin_detail="Cuponomia"),
        Coupon(code="MELI10", source=CouponSource.MANUAL, origin_detail="cupons.txt"),
        Coupon(code="OFICIAL20", source=CouponSource.ML_OFFICIAL, origin_detail="ml_cupons"),
        Coupon(code="CUPOM", source=CouponSource.AGGREGATOR),  # stopword filtrada
    ]
    result = deduplicate_coupons(coupons)
    assert [c.code for c in result] == ["MELI10", "OFICIAL20"]
    assert result[0].source == CouponSource.MANUAL
