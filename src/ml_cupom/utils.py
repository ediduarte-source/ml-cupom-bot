"""Utilitários de normalização de cupons, moeda BRL e deduplicação."""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone

from .models import Coupon, CouponSource

DEFAULT_MAX_COUPON_AGE_HOURS = 24.0

# Palavras comuns em HTML/texto que frequentemente parecem códigos em caixa alta,
# mas não são cupons reais.
STOPWORDS: frozenset[str] = frozenset(
    {
        "CUPOM",
        "CUPONS",
        "OFF",
        "DESCONTO",
        "DESCONTOS",
        "MERCADO",
        "LIVRE",
        "MERCADOLIVRE",
        "FRETE",
        "GRATIS",
        "PROMOCAO",
        "OFERTA",
        "OFERTAS",
        "VERIFICADO",
        "EXPIRADO",
        "VALIDO",
        "ATIVO",
        "APLICAR",
        "COPIAR",
        "CODIGO",
        "LOJA",
        "LOJAS",
        "SITE",
        "HTTPS",
        "HTTP",
        "HTML",
        "UTF8",
        "JSON",
        "TRUE",
        "FALSE",
        "NULL",
        "NONE",
        "BRASIL",
        "REAL",
        "REAIS",
        "PARCELAS",
        "CARRINHO",
        "COMPRA",
        "COMPRAS",
        "PRODUTO",
        "PRODUTOS",
        "MELHOR",
        "HOJE",
        "AGORA",
        "TODOS",
        "TODAS",
        "NOVO",
        "NOVOS",
        "BLACK",
        "FRIDAY",
    }
)

# Códigos de cupom do ML costumam ter entre 4 e 24 caracteres alfanuméricos
# (podendo conter hífen ou underscore).
COUPON_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{3,23}$")

# Extrai valores em reais como "R$ 1.234,56", "R$50,00", "R$ 120"
BRL_PRICE_RE = re.compile(r"R\$\s*(\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?|\d+(?:,\d{1,2})?)")


def normalize_code(raw: str) -> str:
    """Normaliza um código de cupom (trim + uppercase)."""
    return re.sub(r"\s+", "", raw.strip()).upper()


def is_valid_coupon_code(code: str) -> bool:
    """Verifica se uma string parece um código de cupom válido."""
    normalized = normalize_code(code)
    if not normalized or normalized in STOPWORDS:
        return False
    if not COUPON_CODE_RE.match(normalized):
        return False
    # Evita strings puramente numéricas muito curtas ou datas/anos isolados (ex: 2026)
    if normalized.isdigit() and len(normalized) <= 6:
        return False
    return True


def parse_brl(text: str | None) -> float | None:
    """Converte uma string monetária em BRL (ex: 'R$ 1.234,56') para float."""
    if not text:
        return None
    cleaned = text.replace("\xa0", " ").strip()
    # Normaliza quebras de linha comuns nos componentes Andes UI (ex: "R$\n1.234\n,\n56")
    cleaned = re.sub(r"\s*,\s*", ",", cleaned)
    cleaned = re.sub(r"R\$\s+", "R$ ", cleaned)
    match = BRL_PRICE_RE.search(cleaned)
    if match:
        number_str = match.group(1)
    else:
        # Fallback para números sem prefixo R$
        fallback = re.search(r"(\d{1,3}(?:\.\d{3})*,\d{2}|\d+,\d{2})", cleaned)
        if not fallback:
            return None
        number_str = fallback.group(1)

    normalized = number_str.replace(".", "").replace(",", ".")
    try:
        return round(float(normalized), 2)
    except ValueError:
        return None


def format_brl(value: float | None) -> str:
    """Formata um float para moeda brasileira (ex: 'R$ 1.234,56')."""
    if value is None:
        return "—"
    formatted = f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {formatted}"


def deduplicate_coupons(coupons: Iterable[Coupon]) -> list[Coupon]:
    """Remove cupons duplicados preservando a prioridade de fonte.

    Prioridade: MANUAL > ML_OFFICIAL > AGGREGATOR.
    """
    priority = {
        CouponSource.MANUAL: 0,
        CouponSource.ML_OFFICIAL: 1,
        CouponSource.AGGREGATOR: 2,
    }
    sorted_coupons = sorted(coupons, key=lambda c: priority.get(c.source, 99))
    seen: set[tuple[str, str]] = set()
    unique: list[Coupon] = []
    for coupon in sorted_coupons:
        code = normalize_code(coupon.code)
        key = (coupon.store, code)
        if not is_valid_coupon_code(code) or key in seen:
            continue
        seen.add(key)
        unique.append(
            Coupon(
                code=code,
                source=coupon.source,
                origin_detail=coupon.origin_detail,
                description=coupon.description,
                min_purchase=coupon.min_purchase,
                discount_label=coupon.discount_label,
                published_at=coupon.published_at,
                store=coupon.store,
            )
        )
    return unique


def is_coupon_active(
    published_at: str | None,
    max_age_hours: float = DEFAULT_MAX_COUPON_AGE_HOURS,
    now: datetime | None = None,
) -> bool:
    """Retorna True se o cupom estiver dentro do prazo máximo de existência (padrão: 48h)."""
    if not published_at:
        return True
    try:
        dt = datetime.fromisoformat(published_at.strip())
    except ValueError:
        return True
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    ref_now = now or datetime.now(timezone.utc)
    return (ref_now - dt.astimezone(timezone.utc)) <= timedelta(hours=max_age_hours)


def filter_active_coupons(
    coupons: Iterable[Coupon],
    max_age_hours: float = DEFAULT_MAX_COUPON_AGE_HOURS,
    now: datetime | None = None,
) -> list[Coupon]:
    """Descarta cupons cuja existência (published_at) ultrapassou max_age_hours (padrão: 48h)."""
    ref_now = now or datetime.now(timezone.utc)
    active: list[Coupon] = []
    for coupon in coupons:
        if coupon.source == CouponSource.MANUAL:
            active.append(coupon)
            continue
        if is_coupon_active(coupon.published_at, max_age_hours=max_age_hours, now=ref_now):
            active.append(coupon)
    return active
