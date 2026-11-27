"""Fontes de coleta de cupons do Mercado Livre."""

from .aggregators import fetch_aggregator_coupons
from .manual import load_manual_coupons, parse_cli_codes
from .ml_official import collect_and_activate_official_coupons

__all__ = [
    "collect_and_activate_official_coupons",
    "fetch_aggregator_coupons",
    "load_manual_coupons",
    "parse_cli_codes",
]
