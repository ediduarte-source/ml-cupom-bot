"""Coleta e ativação automática de cupons na página oficial do Mercado Livre."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from rich.console import Console

if TYPE_CHECKING:
    from playwright.async_api import Page

from ..browser import wait_if_challenge_detected
from ..models import Coupon, CouponSource
from ..utils import is_valid_coupon_code, normalize_code, parse_brl

ML_COUPONS_URL = "https://www.mercadolivre.com.br/cupons"
ML_ACTIVE_COUPONS_URL = "https://www.mercadolivre.com.br/cupons/filter?status=active"

CODE_IN_CARD_RE = re.compile(
    r"(?:c[oó]digo|cupom)\s*[:\-]?\s*([A-Z0-9][A-Z0-9_-]{3,23})",
    re.IGNORECASE,
)


@dataclass(slots=True)
class OfficialCouponsResult:
    coupons: list[Coupon]
    activated_count: int


async def collect_and_activate_official_coupons(
    page: Page,
    console: Console,
    activate: bool = True,
    max_scrolls: int = 6,
    action_delay: float = 1.0,
) -> OfficialCouponsResult:
    """Visita a página oficial de cupons do Mercado Livre, ativa os disponíveis
    na conta do usuário e extrai quaisquer códigos visíveis.
    """
    console.print("[cyan]Acessando página oficial de Cupons do Mercado Livre...[/cyan]")
    await page.goto(ML_COUPONS_URL, wait_until="domcontentloaded", timeout=30000)
    await asyncio.sleep(2.0)
    await wait_if_challenge_detected(page, console)

    # Faz scroll gradual para carregar os cards de cupons (lazy loading)
    for _ in range(max_scrolls):
        await page.evaluate("window.scrollBy(0, window.innerHeight * 0.85)")
        await asyncio.sleep(0.8)

    await page.evaluate("window.scrollTo(0, 0)")
    await asyncio.sleep(0.5)

    activated_count = 0
    if activate:
        activated_count = await _click_activate_buttons(page, console, action_delay)

    coupons = await _extract_codes_from_coupons_page(page, origin_detail="ml_cupons")

    # Também verifica a aba de cupons ativos na conta para coletar códigos já salvos
    try:
        await page.goto(ML_ACTIVE_COUPONS_URL, wait_until="domcontentloaded", timeout=20000)
        await asyncio.sleep(1.5)
        await wait_if_challenge_detected(page, console)
        active_coupons = await _extract_codes_from_coupons_page(
            page, origin_detail="ml_cupons_ativos"
        )
        coupons.extend(active_coupons)
    except Exception:
        pass

    console.print(
        f"[green]Página oficial do ML:[/green] {activated_count} cupom(ns) ativado(s) na conta, "
        f"{len(coupons)} código(s) extraído(s)."
    )
    return OfficialCouponsResult(coupons=coupons, activated_count=activated_count)


async def _click_activate_buttons(
    page: Page,
    console: Console,
    action_delay: float,
) -> int:
    """Clica nos botões de 'Aplicar' / 'Ativar' dos cupons oficiais disponíveis."""
    activated = 0
    # Botões típicos na vitrine de cupons do Mercado Livre
    button_locator = page.locator(
        "button:has-text('Aplicar'), button:has-text('Ativar'), "
        "button:has-text('Quero o cupom'), button:has-text('Pegar cupom')"
    )

    try:
        count = await button_locator.count()
    except Exception:
        return 0

    for idx in range(count):
        btn = button_locator.nth(idx)
        try:
            if not await btn.is_visible(timeout=800):
                continue
            if await btn.is_disabled():
                continue
            label = (await btn.inner_text(timeout=800)).strip().lower()
            # Evita clicar em botões que apenas removem ou redirecionam para fora
            if any(skip in label for skip in ("remover", "aplicado", "usado", "ver produtos")):
                continue
            await btn.scroll_into_view_if_needed(timeout=2000)
            await btn.click(timeout=2500)
            activated += 1
            await asyncio.sleep(action_delay)
        except Exception:
            continue

    if activated:
        console.print(f"[green]Ativados {activated} cupons diretamente na sua conta ML.[/green]")
    return activated


async def _extract_codes_from_coupons_page(
    page: Page,
    origin_detail: str,
) -> list[Coupon]:
    """Extrai códigos de cupom e metadados dos cards da página de cupons do ML."""
    coupons: list[Coupon] = []
    seen: set[str] = set()

    # Tenta ler cards de cupom por seletores comuns do ML
    cards = page.locator(
        "[class*='coupon'], [data-testid*='coupon'], article, .andes-card"
    )
    try:
        total_cards = min(await cards.count(), 120)
    except Exception:
        total_cards = 0

    for idx in range(total_cards):
        try:
            text = await cards.nth(idx).inner_text(timeout=1000)
        except Exception:
            continue
        if not text:
            continue

        for match in CODE_IN_CARD_RE.finditer(text):
            code = normalize_code(match.group(1))
            if not is_valid_coupon_code(code) or code in seen:
                continue
            seen.add(code)

            min_purchase = None
            min_match = re.search(r"m[ií]nim[oa].*?(R\$\s*[\d\.,]+)", text, re.IGNORECASE)
            if min_match:
                min_purchase = parse_brl(min_match.group(1))

            discount_match = re.search(
                r"(\d+%\s*OFF|R\$\s*[\d\.,]+\s*(?:OFF|de desconto))",
                text,
                re.IGNORECASE,
            )
            discount_label = discount_match.group(1) if discount_match else ""

            first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
            coupons.append(
                Coupon(
                    code=code,
                    source=CouponSource.ML_OFFICIAL,
                    origin_detail=origin_detail,
                    description=first_line[:120],
                    min_purchase=min_purchase,
                    discount_label=discount_label,
                )
            )

    return coupons
