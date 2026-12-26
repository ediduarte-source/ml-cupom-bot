"""Modelos de dados para cupons e resultados de aplicação no carrinho."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class CouponSource(str, Enum):
    ML_OFFICIAL = "ml_oficial"
    AGGREGATOR = "agregador"
    MANUAL = "manual"


class CouponStatus(str, Enum):
    APPLIED = "aplicado"
    INVALID = "invalido"
    NOT_ELIGIBLE = "nao_elegivel"
    EXPIRED = "expirado"
    ERROR = "erro"
    ACTIVATED_ACCOUNT = "ativado_na_conta"


@dataclass(slots=True)
class Coupon:
    code: str
    source: CouponSource
    origin_detail: str = ""
    description: str = ""
    min_purchase: float | None = None
    discount_label: str = ""
    published_at: str = ""
    store: str = "mercadolivre"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["source"] = self.source.value
        return data


@dataclass(slots=True)
class CouponTestResult:
    code: str
    source: CouponSource
    status: CouponStatus
    discount_amount: float = 0.0
    total_before: float | None = None
    total_after: float | None = None
    message: str = ""
    tested_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    @property
    def is_valid(self) -> bool:
        return self.status == CouponStatus.APPLIED

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["source"] = self.source.value
        data["status"] = self.status.value
        return data


@dataclass(slots=True)
class CartSummary:
    initial_total: float
    final_total: float
    best_coupon: CouponTestResult | None
    results: list[CouponTestResult] = field(default_factory=list)
    activated_official_count: int = 0

    @property
    def total_savings(self) -> float:
        return max(0.0, round(self.initial_total - self.final_total, 2))

    def to_dict(self) -> dict[str, Any]:
        return {
            "initial_total": self.initial_total,
            "final_total": self.final_total,
            "total_savings": self.total_savings,
            "activated_official_count": self.activated_official_count,
            "best_coupon": self.best_coupon.to_dict() if self.best_coupon else None,
            "results": [r.to_dict() for r in self.results],
        }
