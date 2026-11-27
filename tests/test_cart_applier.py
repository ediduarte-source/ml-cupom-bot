"""Testes unitários para classificação de feedback e seleção do melhor cupom."""

from ml_cupom.cart_applier import classify_feedback_message, select_best_result
from ml_cupom.models import CouponSource, CouponStatus, CouponTestResult


def test_classify_feedback_message() -> None:
    assert classify_feedback_message("Este cupom expirou.") == CouponStatus.EXPIRED
    assert (
        classify_feedback_message("Valor mínimo de compra não atingido.")
        == CouponStatus.NOT_ELIGIBLE
    )
    assert classify_feedback_message("Código inválido.") == CouponStatus.INVALID


def test_select_best_result_picks_highest_discount() -> None:
    results = [
        CouponTestResult(
            code="INVALIDO",
            source=CouponSource.AGGREGATOR,
            status=CouponStatus.INVALID,
            discount_amount=0.0,
        ),
        CouponTestResult(
            code="MELI10",
            source=CouponSource.MANUAL,
            status=CouponStatus.APPLIED,
            discount_amount=10.0,
            total_before=100.0,
            total_after=90.0,
        ),
        CouponTestResult(
            code="MELI25",
            source=CouponSource.ML_OFFICIAL,
            status=CouponStatus.APPLIED,
            discount_amount=25.0,
            total_before=100.0,
            total_after=75.0,
        ),
    ]
    best = select_best_result(results)
    assert best is not None
    assert best.code == "MELI25"
    assert best.discount_amount == 25.0


def test_select_best_result_none_when_all_invalid() -> None:
    results = [
        CouponTestResult(
            code="EXPIRED1",
            source=CouponSource.AGGREGATOR,
            status=CouponStatus.EXPIRED,
        )
    ]
    assert select_best_result(results) is None
