"""Automação de teste e aplicação do melhor cupom no carrinho do Mercado Livre."""

from __future__ import annotations

import asyncio
import re
from typing import Literal

from playwright.async_api import Page
from rich.console import Console

from .browser import wait_if_challenge_detected
from .models import CartSummary, Coupon, CouponStatus, CouponTestResult
from .utils import format_brl, parse_brl

ML_CART_URL = "https://www.mercadolivre.com.br/gz/cart/v2"

# Seletores resilientes para localizar o total do carrinho no Mercado Livre
CART_TOTAL_SELECTORS: tuple[str, ...] = (
    "[data-testid='summary-total-price']",
    "[data-testid='total-price']",
    ".summary-row--total .price-tag",
    ".summary-total .andes-money-amount",
    ".cart-summary__total .andes-money-amount",
    "div:has(> span:has-text('Total')) .andes-money-amount",
)

# Botões/links/elementos que abrem o campo de inserção de cupom no carrinho do ML
COUPON_TRIGGER_SELECTORS: tuple[str, ...] = (
    "[data-testid='coupon-button']",
    "[data-testid='add-coupon-button']",
    "button:has-text('Inserir código do cupom')",
    "a:has-text('Inserir código do cupom')",
    "span:has-text('Inserir código do cupom')",
    "button:has-text('Inserir cupom')",
    "a:has-text('Inserir cupom')",
    "button:has-text('Adicionar cupom')",
    "a:has-text('Adicionar cupom')",
    "button:has-text('Usar cupom')",
    "a:has-text('Usar cupom')",
    "button:has-text('Tenho um cupom')",
    "a:has-text('Tenho um cupom')",
    "button:has-text('Cupons')",
    "a:has-text('Cupons')",
    "button:has-text('Cupom')",
    "a:has-text('Cupom')",
)

COUPON_TRIGGER_TEXT_RE = re.compile(
    r"(?:inserir|adicionar|usar|aplicar|tenho).{0,20}cupom|c[oó]digo do cupom|^cupons?$",
    re.IGNORECASE,
)

# Campo de texto do código do cupom (exclui a barra de busca superior do ML: as_word / nav-search-input)
COUPON_INPUT_SELECTORS: tuple[str, ...] = (
    "input[name*='coupon' i]",
    "input[id*='coupon' i]",
    "input[placeholder*='cupom' i]",
    "input[placeholder*='código' i]",
    "input[aria-label*='cupom' i]",
    "input[aria-label*='código' i]",
    "[data-testid*='coupon' i] input",
    ".andes-modal input:not([type='hidden']):not([type='checkbox']):not([type='radio'])",
    "[role='dialog'] input:not([type='hidden']):not([type='checkbox']):not([type='radio'])",
    ".andes-drawer input:not([type='hidden']):not([type='checkbox']):not([type='radio'])",
    "[class*='coupon' i] input:not([type='hidden']):not([type='checkbox']):not([type='radio'])",
    "main input.andes-form-control__field:not([name='as_word']):not(.nav-search-input)",
)

# Fallback genérico: qualquer input de texto visível que NÃO seja a busca do topo nem quantidade
GENERIC_COUPON_INPUT_SELECTOR = (
    "input:not([type='hidden']):not([type='checkbox']):not([type='radio'])"
    ":not([type='number']):not([type='search']):not([type='submit']):not([type='button'])"
    ":not([name='as_word']):not(.nav-search-input):not([aria-label*='buscar' i])"
    ":not([placeholder*='buscar' i]):not([aria-label*='quantidade' i])"
)

# Botão de confirmar aplicação do cupom (prioriza 'Inserir' usado na janela do carrinho do ML)
COUPON_SUBMIT_SELECTORS: tuple[str, ...] = (
    ".andes-modal button:text-is('Inserir')",
    "[role='dialog'] button:text-is('Inserir')",
    ".andes-drawer button:text-is('Inserir')",
    "button[type='submit']:text-is('Inserir')",
    "button:text-is('Inserir')",
    "[data-testid='coupon-apply-button']",
    "[data-testid*='coupon' i] button:has-text('Inserir')",
    "[data-testid*='coupon' i] button:has-text('Aplicar')",
    ".andes-modal button:has-text('Aplicar')",
    "[role='dialog'] button:has-text('Aplicar')",
    ".andes-drawer button:has-text('Aplicar')",
    ".andes-modal button:has-text('Adicionar')",
    "[role='dialog'] button:has-text('Adicionar')",
    ".andes-modal button:has-text('Usar')",
    "[role='dialog'] button:has-text('Usar')",
    "button[type='submit']:has-text('Aplicar')",
    "button:has-text('Aplicar')",
    "button:has-text('Adicionar')",
    "button:has-text('Validar')",
    "button:has-text('Confirmar')",
)

# Botão para remover um cupom aplicado (para testar os demais no modo 'best')
COUPON_REMOVE_SELECTORS: tuple[str, ...] = (
    "[data-testid='remove-coupon-button']",
    "button[aria-label*='remover cupom' i]",
    "button:has-text('Remover cupom')",
    "button:has-text('Excluir cupom')",
    "[class*='coupon'] button:has-text('Remover')",
    "[class*='coupon'] button:has-text('Excluir')",
)

ERROR_KEYWORDS: tuple[tuple[str, CouponStatus], ...] = (
    ("expirado", CouponStatus.EXPIRED),
    ("expirou", CouponStatus.EXPIRED),
    ("esgotado", CouponStatus.EXPIRED),
    ("mínimo", CouponStatus.NOT_ELIGIBLE),
    ("minimo", CouponStatus.NOT_ELIGIBLE),
    ("não se aplica", CouponStatus.NOT_ELIGIBLE),
    ("não é válido para", CouponStatus.NOT_ELIGIBLE),
    ("já utilizou", CouponStatus.NOT_ELIGIBLE),
    ("já foi usado", CouponStatus.NOT_ELIGIBLE),
    ("inválido", CouponStatus.INVALID),
    ("invalido", CouponStatus.INVALID),
    ("não existe", CouponStatus.INVALID),
    ("não encontrado", CouponStatus.INVALID),
)


def classify_feedback_message(message: str) -> CouponStatus:
    """Classifica uma mensagem de erro/retorno do campo de cupom do ML."""
    lower = message.lower()
    for keyword, status in ERROR_KEYWORDS:
        if keyword in lower:
            return status
    return CouponStatus.INVALID


def select_best_result(results: list[CouponTestResult]) -> CouponTestResult | None:
    """Seleciona o cupom válido que proporcionou o maior desconto em R$."""
    valid = [r for r in results if r.is_valid]
    if not valid:
        return None
    return max(valid, key=lambda r: (r.discount_amount, -(r.total_after or 0.0)))


class CartCouponApplier:
    """Controla a interação com o carrinho do Mercado Livre via Playwright."""

    def __init__(
        self,
        page: Page,
        console: Console,
        delay_seconds: float = 2.0,
    ) -> None:
        self.page = page
        self.console = console
        self.delay_seconds = max(0.5, delay_seconds)
        self._asked_manual_open = False

    async def open_cart(self) -> None:
        self.console.print("[cyan]Abrindo o carrinho do Mercado Livre...[/cyan]")
        await self.page.goto(ML_CART_URL, wait_until="domcontentloaded", timeout=30000)
        await asyncio.sleep(2.0)
        await wait_if_challenge_detected(self.page, self.console)

    async def is_cart_empty(self) -> bool:
        try:
            body_text = (await self.page.inner_text("body", timeout=3000)).lower()
        except Exception:
            return False
        empty_hints = (
            "seu carrinho está vazio",
            "monte um carrinho de compras",
            "você ainda não adicionou produtos",
        )
        return any(hint in body_text for hint in empty_hints)

    async def read_cart_total(self) -> float | None:
        """Lê o valor total atual do carrinho em reais (BRL)."""
        for selector in CART_TOTAL_SELECTORS:
            try:
                loc = self.page.locator(selector).first
                if await loc.is_visible(timeout=800):
                    text = await loc.inner_text(timeout=800)
                    value = parse_brl(text)
                    if value is not None:
                        return value
            except Exception:
                continue

        # Fallback: busca no texto do resumo por "Total ... R$ X,XX"
        try:
            body_text = await self.page.inner_text("body", timeout=2000)
            match = re.search(
                r"Total\s*(?:\n|\s)*R\$\s*([\d\.\n\s,]+)", body_text, re.IGNORECASE
            )
            if match:
                return parse_brl(f"R$ {match.group(1)}")
        except Exception:
            pass
        return None

    async def read_applied_discount(self) -> float:
        """Lê o valor de desconto exibido no resumo do carrinho ou modal (ex: '- R$ 30,00')."""
        discount_selectors = (
            "[data-testid*='coupon-discount' i]",
            "[data-testid*='discount' i]",
            "[class*='coupon' i] .andes-money-amount",
            "[class*='discount' i] .andes-money-amount",
        )
        for target in self._active_targets():
            for selector in discount_selectors:
                try:
                    loc = target.locator(selector).first
                    if await loc.is_visible(timeout=300):
                        val = parse_brl(await loc.inner_text(timeout=300))
                        if val is not None and val > 0:
                            return val
                except Exception:
                    continue

        # Fallback por texto no resumo/página (ex: "Cupom -R$ 30,00" ou "Desconto - R$ 25,50")
        try:
            body_text = await self.page.inner_text("body", timeout=1500)
            patterns = (
                r"(?:cupons?|desconto|economiz\w*)\s*[:\-–—]?\s*[-–—]?\s*R\$\s*([\d\.\s,]+)",
                r"[-–—]\s*R\$\s*([\d\.\s,]+)",
            )
            for pat in patterns:
                match = re.search(pat, body_text, re.IGNORECASE)
                if match:
                    val = parse_brl(f"R$ {match.group(1)}")
                    if val is not None and val > 0:
                        return val
        except Exception:
            pass
        return 0.0

    async def apply_all_and_pick_best(
        self,
        coupons: list[Coupon],
        mode: Literal["best", "first"] = "best",
        activated_official_count: int = 0,
    ) -> CartSummary:
        """Testa os cupons no carrinho e mantém aplicado o melhor desconto."""
        await self.open_cart()

        if await self.is_cart_empty():
            self.console.print(
                "[bold red]Seu carrinho está vazio![/bold red] "
                "Adicione ao menos um produto ao carrinho do Mercado Livre e tente novamente."
            )
            return CartSummary(
                initial_total=0.0,
                final_total=0.0,
                best_coupon=None,
                results=[],
                activated_official_count=activated_official_count,
            )

        # Lê o total inicial (base de comparação sem cupom)
        initial_total = await self.read_cart_total() or 0.0
        initial_discount = await self.read_applied_discount()
        baseline_total = round(initial_total + initial_discount, 2) if initial_total > 0 else 0.0
        self.console.print(
            f"[bold]Total inicial do carrinho:[/bold] {format_brl(baseline_total or initial_total)}"
        )

        results: list[CouponTestResult] = []

        for idx, coupon in enumerate(coupons, start=1):
            self.console.print(
                f"[{idx}/{len(coupons)}] Testando cupom [bold cyan]{coupon.code}[/bold cyan] "
                f"[dim]({coupon.source.value})[/dim]..."
            )
            result = await self._try_single_coupon(
                coupon,
                baseline_total=baseline_total or initial_total,
            )
            results.append(result)

            if result.is_valid:
                self.console.print(
                    f"  [bold green]✓ APLICADO![/bold green] Desconto: "
                    f"[bold green]{format_brl(result.discount_amount)}[/bold green] "
                    f"(Total: {format_brl(result.total_after)}) — {result.message}"
                )
                if mode == "first":
                    break
                # No modo 'best', remove para testar os próximos sem interferência
                if idx < len(coupons):
                    await self._remove_applied_coupon()
                    await asyncio.sleep(self.delay_seconds)
            else:
                self.console.print(
                    f"  [dim]✗ {result.status.value}: {result.message or 'não aplicável'}[/dim]"
                )
                await asyncio.sleep(self.delay_seconds)

        best = select_best_result(results)

        # No modo 'best', garante que o melhor cupom fique aplicado no final
        if best is not None and mode == "best":
            current_discount = await self.read_applied_discount()
            current_total = await self.read_cart_total()
            needs_reapply = (
                abs(current_discount - best.discount_amount) > 0.01
                or (
                    current_total is not None
                    and best.total_after is not None
                    and abs(current_total - best.total_after) > 0.01
                )
            )
            if needs_reapply:
                self.console.print(
                    f"\n[bold green]Reaplicando o melhor cupom encontrado: "
                    f"{best.code} (desconto de {format_brl(best.discount_amount)})...[/bold green]"
                )
                await self._remove_applied_coupon()
                await asyncio.sleep(0.8)
                reapplied = await self._try_single_coupon(
                    Coupon(code=best.code, source=best.source),
                    baseline_total=baseline_total or initial_total,
                )
                if reapplied.is_valid:
                    self.console.print(
                        f"  [bold green]✓ Melhor cupom ({best.code}) mantido no carrinho![/bold green]"
                    )

        final_total = await self.read_cart_total()
        if final_total is None:
            final_total = (
                best.total_after
                if best and best.total_after is not None
                else (baseline_total or initial_total)
            )

        return CartSummary(
            initial_total=baseline_total or initial_total,
            final_total=final_total,
            best_coupon=best,
            results=results,
            activated_official_count=activated_official_count,
        )

    async def _try_single_coupon(
        self,
        coupon: Coupon,
        baseline_total: float,
    ) -> CouponTestResult:
        """Tenta inserir e aplicar um único código de cupom na interface do carrinho."""
        await wait_if_challenge_detected(self.page, self.console)

        input_loc = await self._find_or_open_coupon_input()
        if input_loc is None:
            return CouponTestResult(
                code=coupon.code,
                source=coupon.source,
                status=CouponStatus.ERROR,
                total_before=baseline_total,
                total_after=baseline_total,
                message="Campo de cupom não encontrado na página do carrinho.",
            )

        try:
            await input_loc.fill("")
            await input_loc.fill(coupon.code)
            await asyncio.sleep(0.3)
        except Exception as exc:
            return CouponTestResult(
                code=coupon.code,
                source=coupon.source,
                status=CouponStatus.ERROR,
                total_before=baseline_total,
                total_after=baseline_total,
                message=f"Falha ao preencher código: {exc}",
            )

        submitted = await self._click_submit_coupon(input_loc)
        if not submitted:
            return CouponTestResult(
                code=coupon.code,
                source=coupon.source,
                status=CouponStatus.ERROR,
                total_before=baseline_total,
                total_after=baseline_total,
                message="Botão 'Inserir' não encontrado.",
            )

        await asyncio.sleep(2.2)
        await wait_if_challenge_detected(self.page, self.console)

        # Lê eventual erro, total atualizado e valor explícito de desconto na tela
        error_msg = await self._read_coupon_feedback_error()
        total_after = await self.read_cart_total()
        explicit_discount = await self.read_applied_discount()

        diff_discount = 0.0
        if total_after is not None and baseline_total > 0 and total_after < baseline_total - 0.009:
            diff_discount = round(baseline_total - total_after, 2)

        discount = max(diff_discount, explicit_discount)
        computed_total_after = (
            total_after
            if total_after is not None
            else (round(baseline_total - discount, 2) if baseline_total > 0 and discount > 0 else baseline_total)
        )

        if discount > 0.0 and not error_msg:
            return CouponTestResult(
                code=coupon.code,
                source=coupon.source,
                status=CouponStatus.APPLIED,
                discount_amount=discount,
                total_before=baseline_total,
                total_after=computed_total_after,
                message=f"Cupom aplicado com desconto de {format_brl(discount)}.",
            )

        # Mesmo que o desconto seja R$ 0 (ex: frete grátis ou cashback),
        # verifica se há indicador explícito de cupom aplicado sem erro
        if not error_msg and await self._has_applied_coupon_badge(coupon.code):
            return CouponTestResult(
                code=coupon.code,
                source=coupon.source,
                status=CouponStatus.APPLIED,
                discount_amount=discount,
                total_before=baseline_total,
                total_after=computed_total_after,
                message="Cupom aplicado (desconto em frete ou benefício especial).",
            )

        status = classify_feedback_message(error_msg) if error_msg else CouponStatus.INVALID
        return CouponTestResult(
            code=coupon.code,
            source=coupon.source,
            status=status,
            discount_amount=0.0,
            total_before=baseline_total,
            total_after=total_after or baseline_total,
            message=error_msg or "Cupom não aplicável ao carrinho atual.",
        )

    def _active_targets(self):
        """Retorna todas as abas abertas (priorizando a mais recente) e seus iframes."""
        pages = list(reversed(self.page.context.pages)) if self.page.context else [self.page]
        targets = []
        for p in pages:
            targets.append(p)
            targets.extend(p.frames)
        return targets

    async def _is_forbidden_input(self, loc) -> bool:
        """Garante que o elemento é realmente um <input>/<textarea> e não a busca do topo."""
        try:
            return bool(
                await loc.evaluate(
                    """el => {
                        if (!el) return true;
                        const tag = (el.tagName || '').toUpperCase();
                        if (tag !== 'INPUT' && tag !== 'TEXTAREA') return true;
                        const id = (el.id || '').toLowerCase();
                        const name = (el.name || '').toLowerCase();
                        const role = (el.getAttribute('role') || '').toLowerCase();
                        const type = (el.type || '').toLowerCase();
                        if (id === 'cb1-edit' || name === 'as_word' || role === 'combobox') return true;
                        if (['hidden', 'checkbox', 'radio', 'number', 'search', 'submit', 'button'].includes(type)) return true;
                        if (el.closest('header, nav, [role="banner"], [role="search"], .nav-header, .nav-search, form[action*="mercadolivre.com.br"]')) return true;
                        const meta = [
                            el.placeholder || '',
                            el.getAttribute('aria-label') || '',
                            el.className || '',
                        ].join(' ').toLowerCase();
                        return meta.includes('buscar') || meta.includes('search') || meta.includes('quantidade');
                    }"""
                )
            )
        except Exception:
            return True

    async def _locate_visible_input(self, allow_generic: bool = False):
        """Procura um campo de cupom visível na página principal, popups ou iframes."""
        targets = self._active_targets()
        label_re = re.compile(r"cupom|c[oó]digo", re.IGNORECASE)

        # 1. Prioriza um input que já esteja com foco (ex: clicado pelo usuário no modal)
        for target in targets:
            try:
                focused = target.locator(f"{GENERIC_COUPON_INPUT_SELECTOR}:focus").first
                if await focused.is_visible(timeout=250) and not await self._is_forbidden_input(focused):
                    return focused
            except Exception:
                continue

        # 2. Seletores explícitos de cupom / modal / dialog
        for target in targets:
            for selector in COUPON_INPUT_SELECTORS:
                try:
                    loc = target.locator(selector).first
                    if await loc.is_visible(timeout=350) and not await self._is_forbidden_input(loc):
                        return loc
                except Exception:
                    continue

            for getter in (target.get_by_label, target.get_by_placeholder):
                try:
                    loc = getter(label_re).first
                    if await loc.is_visible(timeout=350) and not await self._is_forbidden_input(loc):
                        return loc
                except Exception:
                    continue

        if not allow_generic:
            return None

        # 3. Fallback genérico (apenas depois de abrir a janela de cupom)
        for target in targets:
            try:
                candidates = target.locator(GENERIC_COUPON_INPUT_SELECTOR)
                count = await candidates.count()
                for idx in range(count - 1, -1, -1):
                    cand = candidates.nth(idx)
                    if (
                        await cand.is_visible(timeout=300)
                        and await cand.is_enabled(timeout=300)
                        and not await self._is_forbidden_input(cand)
                    ):
                        return cand
            except Exception:
                continue

        return None

    async def _click_coupon_trigger(self) -> bool:
        """Tenta clicar no botão/link que abre o campo de cupom."""
        for trigger in COUPON_TRIGGER_SELECTORS:
            try:
                btn = self.page.locator(trigger).first
                if await btn.is_visible(timeout=600):
                    await btn.scroll_into_view_if_needed(timeout=1500)
                    await btn.click(timeout=2500)
                    await asyncio.sleep(1.5)
                    return True
            except Exception:
                continue

        # Fallback por texto em qualquer elemento clicável (span, div, a, button)
        try:
            text_loc = self.page.get_by_text(COUPON_TRIGGER_TEXT_RE)
            count = min(await text_loc.count(), 8)
            for idx in range(count):
                el = text_loc.nth(idx)
                if await el.is_visible(timeout=500):
                    await el.scroll_into_view_if_needed(timeout=1500)
                    await el.click(timeout=2500)
                    await asyncio.sleep(1.5)
                    return True
        except Exception:
            pass
        return False

    async def _find_or_open_coupon_input(self):
        """Encontra o input de cupom ou clica no botão que o exibe."""
        # Antes de clicar no botão de cupom, aceita apenas seletores explícitos de modal/cupom
        loc = await self._locate_visible_input(allow_generic=False)
        if loc is not None:
            return loc

        # Tenta clicar em "Inserir código do cupom" / "Cupons" para abrir a janela
        if await self._click_coupon_trigger():
            loc = await self._locate_visible_input(allow_generic=True)
            if loc is not None:
                return loc

        # Fallback interativo (uma única vez): permite ao usuário abrir a janela de cupom
        # e clicar dentro do campo de texto para o bot assumir a partir daí.
        if not self._asked_manual_open:
            self._asked_manual_open = True
            self.console.print(
                "\n[bold yellow]Não consegui abrir a janela de cupom automaticamente.[/bold yellow]\n"
                "1. Na janela do navegador, clique em [bold]'Cupons' / 'Inserir código do cupom'[/bold].\n"
                "2. Clique [bold]dentro da caixinha de digitar o cupom[/bold] na janela que abrir.\n"
                "3. Volte aqui e pressione [bold]ENTER[/bold] — o bot vai testar todos os cupons automaticamente."
            )
            await asyncio.to_thread(input, "\nPressione ENTER após clicar no campo de cupom... ")
            await asyncio.sleep(0.5)
            return await self._locate_visible_input(allow_generic=True)

        return None

    async def _click_first_enabled(self, locator) -> str | None:
        """Clica no primeiro elemento visível e habilitado de um locator e retorna seu texto."""
        try:
            count = min(await locator.count(), 10)
        except Exception:
            return None
        for idx in range(count):
            el = locator.nth(idx)
            try:
                if await el.is_visible(timeout=350) and await el.is_enabled(timeout=350):
                    label = (await el.inner_text(timeout=350)).strip()
                    await el.scroll_into_view_if_needed(timeout=1500)
                    await el.click(timeout=2500)
                    return label or "botão"
            except Exception:
                continue
        return None

    async def _click_submit_coupon(self, input_loc) -> bool:
        submit_name_re = re.compile(
            r"^\s*(inserir|aplicar|adicionar|validar|usar|confirmar)\s*$",
            re.IGNORECASE,
        )
        inserir_re = re.compile(r"^\s*inserir\s*$", re.IGNORECASE)

        # 1. Procura o botão diretamente no mesmo formulário/contêiner do input
        ancestor_xpaths = (
            "xpath=ancestor::form[1]",
            "xpath=ancestor::*[@role='dialog'][1]",
            "xpath=ancestor::*[contains(@class,'modal')][1]",
            "xpath=../..",
            "xpath=../../..",
        )
        for xp in ancestor_xpaths:
            try:
                container = input_loc.locator(xp).first
                if await container.count() == 0:
                    continue
                for candidate in (
                    container.get_by_role("button", name=inserir_re),
                    container.get_by_text(inserir_re),
                    container.get_by_role("button", name=submit_name_re),
                ):
                    clicked = await self._click_first_enabled(candidate)
                    if clicked:
                        return True
            except Exception:
                continue

        # 2. Procura globalmente por botão exato 'Inserir' nas abas/iframes ativos
        for target in self._active_targets():
            for candidate in (
                target.get_by_role("button", name=inserir_re),
                target.get_by_text(inserir_re),
            ):
                clicked = await self._click_first_enabled(candidate)
                if clicked:
                    return True

        # 3. Seletores CSS tradicionais de fallback
        for target in self._active_targets():
            for selector in COUPON_SUBMIT_SELECTORS:
                clicked = await self._click_first_enabled(target.locator(selector))
                if clicked:
                    return True

        # 4. Último recurso: pressiona Enter no input
        try:
            self.console.print("  [dim](botão 'Inserir' não localizado — enviando Enter)[/dim]")
            await input_loc.press("Enter")
            return True
        except Exception:
            return False

    async def _read_coupon_feedback_error(self) -> str:
        error_selectors = (
            ".andes-form-control__message",
            "[role='alert']",
            ".andes-snackbar",
            "[class*='coupon'] [class*='error']",
            "[class*='coupon'] [class*='helper']",
        )
        for selector in error_selectors:
            try:
                loc = self.page.locator(selector).first
                if await loc.is_visible(timeout=700):
                    text = (await loc.inner_text(timeout=700)).strip()
                    if text:
                        return text
            except Exception:
                continue
        return ""

    async def _has_applied_coupon_badge(self, code: str) -> bool:
        try:
            body_text = (await self.page.inner_text("body", timeout=1500)).upper()
            return code.upper() in body_text and (
                "CUPOM APLICADO" in body_text
                or "REMOVER CUPOM" in body_text
                or "DESCONTO" in body_text
            )
        except Exception:
            return False

    async def _remove_applied_coupon(self) -> None:
        for selector in COUPON_REMOVE_SELECTORS:
            try:
                btn = self.page.locator(selector).first
                if await btn.is_visible(timeout=800):
                    await btn.click(timeout=2000)
                    await asyncio.sleep(1.0)
                    return
            except Exception:
                continue

    async def _dismiss_modal_if_open(self) -> None:
        close_selectors = (
            ".andes-modal__close-button",
            "button[aria-label='Fechar']",
            "button[aria-label='Close']",
        )
        for selector in close_selectors:
            try:
                btn = self.page.locator(selector).first
                if await btn.is_visible(timeout=400):
                    await btn.click(timeout=1500)
                    await asyncio.sleep(0.3)
                    return
            except Exception:
                continue
