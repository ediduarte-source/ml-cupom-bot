"""Coleta de cupons públicos do Mercado Livre em agregadores da web."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass

import httpx
from bs4 import BeautifulSoup
from rich.console import Console

from ..models import Coupon, CouponSource
from ..utils import is_valid_coupon_code, normalize_code

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
}


@dataclass(frozen=True)
class AggregatorTarget:
    name: str
    url: str


AGGREGATOR_TARGETS: tuple[AggregatorTarget, ...] = (
    AggregatorTarget("Cuponomia", "https://www.cuponomia.com.br/desconto/mercado-livre"),
    AggregatorTarget("Méliuz", "https://www.meliuz.com.br/desconto/cupom-mercado-livre"),
    AggregatorTarget("Cuponation", "https://www.cuponation.com.br/cupom-de-desconto-mercado-livre"),
    AggregatorTarget("Promobit", "https://www.promobit.com.br/cupons/loja/mercado-livre/"),
    AggregatorTarget("Pelando", "https://www.pelando.com.br/cupons-de-descontos/mercado-livre"),
)

# Padrões em JSON embutido (exige código estritamente em caixa alta alfanumérico)
JSON_CODE_PATTERN = re.compile(
    r'"(?:couponCode|discountCode|voucherCode|codigoCupom|coupon_code)"\s*:\s*"([A-Z0-9]{4,24})"'
)

# Padrão em texto visível da página (ex: "Cupom: MELI10" ou "Código: DESCONTO20")
VISIBLE_TEXT_CODE_PATTERN = re.compile(
    r"(?i:c[oó]digo|cupom)\s*:\s*([A-Z0-9]{4,24})\b"
)

# Apenas códigos alfanuméricos puros para extração automática de agregadores
STRICT_AGGREGATOR_CODE_RE = re.compile(r"^[A-Z0-9]{4,24}$")

# Seletores CSS frequentes em agregadores de cupons
COUPON_SELECTORS: tuple[str, ...] = (
    "[data-coupon-code]",
    "[data-code]",
    "[data-voucher-code]",
    "[data-clipboard-text]",
    ".coupon-code",
    ".voucher-code",
    ".code-text",
)


def extract_coupons_from_html(html: str, origin_name: str) -> list[Coupon]:
    """Extrai candidatos a códigos de cupom a partir de HTML de um agregador."""
    soup = BeautifulSoup(html, "html.parser")
    found: dict[str, Coupon] = {}

    def _register(raw_code: str, description: str = "") -> None:
        raw_stripped = raw_code.strip()
        # Em agregadores, códigos reais aparecem em maiúsculas ou mistos com dígitos;
        # rejeita palavras comuns totalmente minúsculas de CSS/JS.
        if raw_stripped.islower():
            return
        code = normalize_code(raw_stripped)
        if not STRICT_AGGREGATOR_CODE_RE.match(code):
            return
        if not is_valid_coupon_code(code):
            return
        # Exige ao menos uma letra para evitar IDs numéricos soltos em HTML
        if not any(ch.isalpha() for ch in code):
            return
        if code not in found:
            found[code] = Coupon(
                code=code,
                source=CouponSource.AGGREGATOR,
                origin_detail=origin_name,
                description=description.strip()[:140],
            )

    # 1. Atributos e elementos HTML explícitos de cupom
    for selector in COUPON_SELECTORS:
        for el in soup.select(selector):
            for attr in (
                "data-coupon-code",
                "data-code",
                "data-voucher-code",
                "data-clipboard-text",
            ):
                val = el.get(attr)
                if isinstance(val, str) and val.strip():
                    _register(val)
            text = el.get_text(" ", strip=True)
            if text and len(text) <= 26 and " " not in text:
                _register(text)

    # 2. JSON-LD (Schema.org Offer / DiscountCode)
    for script in soup.find_all("script", type="application/ld+json"):
        raw_json = script.string or ""
        try:
            payload = json.loads(raw_json)
        except Exception:
            continue
        _extract_from_json_object(payload, _register)

    # 3. Chaves JSON explícitas no HTML/scripts embutidos
    for match in JSON_CODE_PATTERN.finditer(html):
        _register(match.group(1))

    # 4. Padrões em texto visível (removendo scripts e estilos antes)
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    visible_text = soup.get_text(" ", strip=True)
    for match in VISIBLE_TEXT_CODE_PATTERN.finditer(visible_text):
        _register(match.group(1))

    return list(found.values())


def _extract_from_json_object(obj: object, register_fn) -> None:
    if isinstance(obj, dict):
        for key in ("couponCode", "discountCode", "voucherCode", "code"):
            val = obj.get(key)
            if isinstance(val, str):
                desc = str(obj.get("name") or obj.get("description") or "")
                register_fn(val, desc)
        for value in obj.values():
            _extract_from_json_object(value, register_fn)
    elif isinstance(obj, list):
        for item in obj:
            _extract_from_json_object(item, register_fn)


async def _fetch_single_aggregator(
    client: httpx.AsyncClient,
    target: AggregatorTarget,
    console: Console | None = None,
) -> list[Coupon]:
    try:
        response = await client.get(target.url, follow_redirects=True)
        if response.status_code != 200:
            if console:
                console.print(
                    f"[dim]Agregador {target.name}: HTTP {response.status_code} (ignorado)[/dim]"
                )
            return []
        coupons = extract_coupons_from_html(response.text, target.name)
        if console:
            console.print(
                f"[cyan]{target.name}[/cyan]: {len(coupons)} cupom(ns) encontrado(s)"
            )
        return coupons
    except Exception as exc:
        if console:
            console.print(f"[dim]Agregador {target.name} indisponível ({exc.__class__.__name__})[/dim]")
        return []


async def fetch_aggregator_coupons(
    console: Console | None = None,
    timeout_seconds: float = 15.0,
) -> list[Coupon]:
    """Busca cupons em todos os agregadores públicos configurados em paralelo."""
    async with httpx.AsyncClient(
        headers=DEFAULT_HEADERS,
        timeout=httpx.Timeout(timeout_seconds),
    ) as client:
        tasks = [
            _fetch_single_aggregator(client, target, console=console)
            for target in AGGREGATOR_TARGETS
        ]
        results = await asyncio.gather(*tasks)

    all_coupons: list[Coupon] = []
    for batch in results:
        all_coupons.extend(batch)
    return all_coupons
