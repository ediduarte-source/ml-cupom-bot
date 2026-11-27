"""Gerenciamento do navegador Playwright com sessão persistente e login manual."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from playwright.async_api import BrowserContext, Page, async_playwright
from rich.console import Console

DEFAULT_PROFILE_DIR = Path(".browser-profile")
ML_BASE_URL = "https://www.mercadolivre.com.br"

# Padrões de URL/texto que indicam tela de login ou verificação humana (CAPTCHA/2FA)
AUTH_OR_CHALLENGE_URL_HINTS = (
    "/jms/mlb/lgz/login",
    "mercadolibre.com/authorization",
    "/security/",
    "/gz/account-verification",
    "challenge",
    "captcha",
)


@asynccontextmanager
async def open_persistent_browser(
    profile_dir: Path = DEFAULT_PROFILE_DIR,
    headless: bool = False,
) -> AsyncIterator[BrowserContext]:
    """Abre um contexto persistente do Chromium para manter a sessão do usuário."""
    profile_path = profile_dir.expanduser().resolve()
    profile_path.mkdir(parents=True, exist_ok=True)

    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(profile_path),
            headless=headless,
            locale="pt-BR",
            timezone_id="America/Sao_Paulo",
            viewport={"width": 1366, "height": 860},
            args=["--disable-blink-features=AutomationControlled"],
        )
        try:
            yield context
        finally:
            await context.close()


async def is_auth_or_challenge_page(page: Page) -> bool:
    """Detecta se a página atual exige login ou verificação humana."""
    url = page.url.lower()
    if any(hint in url for hint in AUTH_OR_CHALLENGE_URL_HINTS):
        return True

    try:
        body_text = (await page.inner_text("body", timeout=2000)).lower()
    except Exception:
        return False

    challenge_phrases = (
        "digite seu e-mail ou telefone",
        "confirme que você não é um robô",
        "verificação de segurança",
        "complete o captcha",
        "entre na sua conta",
    )
    return any(phrase in body_text for phrase in challenge_phrases)


async def ensure_logged_in(page: Page, console: Console) -> None:
    """Garante que o usuário esteja autenticado no Mercado Livre.

    Se o site pedir login, 2FA ou verificação humana, pausa e aguarda o usuário
    concluir diretamente na janela visível do navegador.
    """
    await page.goto(ML_BASE_URL, wait_until="domcontentloaded", timeout=30000)
    await asyncio.sleep(1.5)

    # Verifica se há indicador de usuário logado no cabeçalho do ML
    logged_in_selectors = [
        "a[data-js='user-menu-trigger']",
        ".nav-header-user",
        "a[href*='/my-account']",
        "a[href*='/my-purchases']",
    ]

    is_logged = False
    for selector in logged_in_selectors:
        try:
            if await page.locator(selector).first.is_visible(timeout=1500):
                is_logged = True
                break
        except Exception:
            continue

    if is_logged and not await is_auth_or_challenge_page(page):
        console.print("[green]Sessão do Mercado Livre detectada.[/green]")
        return

    console.print(
        "\n[bold yellow]Ação necessária no navegador:[/bold yellow]\n"
        "1. Faça login na sua conta do Mercado Livre na janela aberta.\n"
        "2. Se aparecer verificação de segurança ou CAPTCHA, conclua manualmente.\n"
        "3. Depois de logado, volte aqui e pressione [bold]ENTER[/bold] para continuar."
    )
    await asyncio.to_thread(input, "\nPressione ENTER após concluir o login... ")
    await page.wait_for_load_state("domcontentloaded")


async def wait_if_challenge_detected(page: Page, console: Console) -> None:
    """Pausa a automação caso o Mercado Livre exiba login ou verificação humana."""
    if not await is_auth_or_challenge_page(page):
        return

    console.print(
        "\n[bold yellow]Verificação ou login detectado![/bold yellow]\n"
        "Conclua a verificação diretamente na janela do navegador e pressione "
        "[bold]ENTER[/bold] para retomar."
    )
    await asyncio.to_thread(input, "\nPressione ENTER para continuar... ")
    await page.wait_for_load_state("domcontentloaded")
