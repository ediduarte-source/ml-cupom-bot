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
    AggregatorTarget("Promobit", "https://www.promobit.com.br/cupons/loja/mercado-livre/"),
    AggregatorTarget("Cuponomia", "https://www.cuponomia.com.br/desconto/mercado-livre"),
    AggregatorTarget("Descontos Top", "https://descontostop.com.br/loja/cupom-desconto-mercado-livre/"),
    AggregatorTarget("PegaDesconto", "https://pegadesconto.com.br/cupom-de-desconto/mercado-livre/"),
    AggregatorTarget("Picodi", "https://www.picodi.com/br/mercado-livre"),
    AggregatorTarget("Melhor Comprar", "https://www.melhorcomprar.com.br/cupom-desconto/mercado-livre"),
    AggregatorTarget("Méliuz", "https://www.meliuz.com.br/desconto/cupom-mercado-livre"),
    AggregatorTarget("Cuponation", "https://www.cuponation.com.br/cupom-de-desconto-mercado-livre"),
    AggregatorTarget("TecMundo", "https://www.tecmundo.com.br/cupons/mercado-livre"),
    AggregatorTarget("CupomVálido", "https://www.cupomvalido.com.br/desconto/mercado-livre/"),
    AggregatorTarget("Pelando", "https://www.pelando.com.br/cupons-de-descontos/mercado-livre"),
    AggregatorTarget("HardMOB Promoções", "https://www.hardmob.com.br/forums/407-Promocoes"),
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


# Extrai rótulo curto de desconto (ex: "25% OFF", "R$ 50 OFF", "Frete Grátis")
DISCOUNT_LABEL_RE = re.compile(
    r"(?:at[eé]\s+)?\d{1,3}%\s*(?:OFF|de\s+desconto)"
    r"|(?:at[eé]\s+)?R\$\s*\d{1,3}(?:\.\d{3})*(?:,\d{2})?\s*(?:OFF|de\s+desconto)?"
    r"|Frete\s+Gr[aá]tis",
    re.IGNORECASE,
)


def extract_discount_label(text: str) -> str:
    """Extrai a porcentagem ou valor de desconto de uma descrição."""
    if not text:
        return ""
    match = DISCOUNT_LABEL_RE.search(text)
    if not match:
        return ""
    label = re.sub(r"\s+", " ", match.group(0)).strip()
    label = re.sub(r"\bde desconto\b", "OFF", label, flags=re.IGNORECASE)
    return label


def extract_coupons_from_html(html: str, origin_name: str) -> list[Coupon]:
    """Extrai candidatos a códigos de cupom e seus descontos a partir de HTML/JSON."""
    soup = BeautifulSoup(html, "html.parser")
    found: dict[str, Coupon] = {}

    def _register(
        raw_code: str,
        description: str = "",
        discount_label: str = "",
        published_at: str = "",
    ) -> None:
        raw_stripped = raw_code.strip()
        if raw_stripped.islower():
            return
        code = normalize_code(raw_stripped)
        if not STRICT_AGGREGATOR_CODE_RE.match(code):
            return
        if not is_valid_coupon_code(code):
            return
        if not any(ch.isalpha() for ch in code):
            return

        clean_desc = re.sub(r"\s+", " ", description).strip()[:160]
        # Ignora cupons de outras lojas que aparecem na barra lateral de agregadores
        desc_lower = clean_desc.lower()
        other_stores = ("amazon", "shopee", "aliexpress", "magalu", "magazine luiza", "kabum", "shein")
        if (
            any(store in desc_lower for store in other_stores)
            and "mercado livre" not in desc_lower
            and "meli" not in desc_lower
        ):
            return

        clean_discount = re.sub(r"\s+", " ", discount_label).strip()[:40]
        if not clean_discount and clean_desc:
            clean_discount = extract_discount_label(clean_desc)
        if clean_discount and clean_desc and clean_discount.lower() not in clean_desc.lower():
            clean_desc = f"{clean_discount} — {clean_desc}"[:160]
        elif clean_discount and not clean_desc:
            clean_desc = f"Desconto de {clean_discount}"

        clean_pub = published_at.strip()

        existing = found.get(code)
        if existing is None:
            found[code] = Coupon(
                code=code,
                source=CouponSource.AGGREGATOR,
                origin_detail=origin_name,
                description=clean_desc,
                discount_label=clean_discount,
                published_at=clean_pub,
            )
        else:
            # Enriquece o cupom já registrado caso a nova fonte traga desconto/descrição/data melhor
            if clean_discount and not existing.discount_label:
                existing.discount_label = clean_discount
            if clean_pub and not existing.published_at:
                existing.published_at = clean_pub
            if clean_desc and (
                not existing.description
                or (clean_discount and existing.discount_label not in existing.description)
                or len(clean_desc) > len(existing.description)
            ):
                existing.description = clean_desc

    # 1. __NEXT_DATA__ (Promobit e outros agregadores Next.js — traz título e desconto exatos)
    next_data = soup.find("script", id="__NEXT_DATA__")
    if next_data and next_data.string:
        try:
            _extract_from_json_object(json.loads(next_data.string), _register)
        except Exception:
            pass

    # 2. JSON-LD (Schema.org Offer / DiscountCode)
    for script in soup.find_all("script", type="application/ld+json"):
        raw_json = script.string or ""
        try:
            payload = json.loads(raw_json)
        except Exception:
            continue
        _extract_from_json_object(payload, _register)

    # 3. Atributos e elementos HTML explícitos de cupom (com leitura do título do card pai)
    for selector in COUPON_SELECTORS:
        for el in soup.select(selector):
            card_desc = _extract_parent_card_title(el)
            for attr in (
                "data-coupon-code",
                "data-code",
                "data-voucher-code",
                "data-clipboard-text",
            ):
                val = el.get(attr)
                if isinstance(val, str) and val.strip():
                    _register(val, description=card_desc)
            text = el.get_text(" ", strip=True)
            if text and len(text) <= 26 and " " not in text:
                _register(text, description=card_desc)
            else:
                for m in VISIBLE_TEXT_CODE_PATTERN.finditer(text):
                    _register(m.group(1), description=card_desc)

    # 4. Chaves JSON explícitas no HTML/scripts embutidos
    for match in JSON_CODE_PATTERN.finditer(html):
        _register(match.group(1))

    # 5. Padrões em texto visível (removendo scripts e estilos antes)
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    visible_text = soup.get_text(" ", strip=True)
    for match in VISIBLE_TEXT_CODE_PATTERN.finditer(visible_text):
        _register(match.group(1))

    return list(found.values())


def _extract_parent_card_title(el) -> str:
    """Busca o título/descrição do card pai mais próximo de um elemento de cupom."""
    node = el.parent
    for _ in range(5):
        if node is None or getattr(node, "name", None) in ("body", "html", "[document]"):
            break
        for title_sel in ("h2", "h3", "h4", ".js-itemTitle", "[class*='title' i]"):
            heading = node.select_one(title_sel)
            if heading:
                txt = heading.get_text(" ", strip=True)
                if txt and len(txt) <= 180:
                    return txt
        if getattr(node, "name", None) in ("li", "article"):
            break
        node = node.parent
    return ""


def _extract_from_json_object(obj: object, register_fn) -> None:
    if isinstance(obj, dict):
        for key in ("couponCode", "discountCode", "voucherCode", "code"):
            val = obj.get(key)
            if isinstance(val, str):
                desc = str(
                    obj.get("couponTitle")
                    or obj.get("description")
                    or obj.get("title")
                    or obj.get("name")
                    or ""
                )
                discount = str(
                    obj.get("couponDiscountShort")
                    or obj.get("couponDiscount")
                    or obj.get("couponDiscountValue")
                    or ""
                )
                published = str(
                    obj.get("couponPublished")
                    or obj.get("publishedAt")
                    or obj.get("datePublished")
                    or obj.get("createdAt")
                    or ""
                )
                register_fn(val, desc, discount, published)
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
