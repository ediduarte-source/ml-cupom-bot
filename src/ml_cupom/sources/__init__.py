"""Fontes de coleta de cupons do Mercado Livre."""

from .aggregators import fetch_aggregator_coupons
from .manual import load_manual_coupons, parse_cli_codes
from .telegram import fetch_telegram_coupons

__all__ = [
    "collect_and_activate_official_coupons",
    "fetch_aggregator_coupons",
    "fetch_telegram_coupons",
    "load_manual_coupons",
    "parse_cli_codes",
]


def __getattr__(name: str):
    """Importa ml_official sob demanda para não exigir Playwright no coletor da nuvem."""
    if name == "collect_and_activate_official_coupons":
        from .ml_official import collect_and_activate_official_coupons

        return collect_and_activate_official_coupons
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
