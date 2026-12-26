"""Coleta de cupons em canais públicos populares do Telegram (multi-loja).

Usa apenas a prévia web pública dos canais (https://t.me/s/<canal>), sem login
nem API privada. Cada mensagem é classificada para a loja correspondente
(Mercado Livre, Shopee, Amazon Brasil ou AliExpress).
"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone

import httpx
from bs4 import BeautifulSoup
from rich.console import Console

from ..models import Coupon, CouponSource
from ..stores import SUPPORTED_STORES, StoreConfig, get_store_config
from ..utils import is_valid_coupon_code, normalize_code
from .aggregators import DEFAULT_HEADERS, extract_discount_label

# Canais públicos populares de cupons/ofertas (verificados via t.me/s/)
TELEGRAM_CHANNELS: tuple[str, ...] = (
    "cupons_mercadolivre",
    "ofertasdodia",
    "cuponomia",
    "canaltechofertas",
    "promocoesdodia",
    "promoforte",
    "pelandobr",
    "meliuz",
    "cupomdodia",
    "achadinhosml",
)

MAX_MESSAGE_AGE = timedelta(hours=24)

STANDALONE_CODE_RE = re.compile(r"^[A-Z0-9]{4,24}$")
INLINE_CODE_RE = re.compile(r"(?i:cupom|c[oó]digo|use|code)\s*[:\-–]?\s*([A-Z0-9]{4,24})\b")
_EMOJI_PREFIX_RE = re.compile(r"^[^\wÀ-ÿ$#]+")

_STORE_CODE_HINTS: dict[str, tuple[str, ...]] = {
    "mercadolivre": ("MELI",),
    "shopee": ("SHOP", "SHP"),
    "amazon": ("AMZ", "AMAZ", "PRIME"),
    "aliexpress": ("ALI", "AEBR"),
}


def _is_store_message(text: str, store_cfg: StoreConfig) -> bool:
    lowered = f" {text.lower()} "
    if not any(marker in lowered for marker in store_cfg.markers):
        return False
    mentions_store = sum(lowered.count(m) for m in store_cfg.markers)
    mentions_other = sum(lowered.count(s) for s in store_cfg.other_store_markers)
    return mentions_store >= mentions_other


def _looks_like_code(token: str, store: str = "mercadolivre") -> bool:
    if not STANDALONE_CODE_RE.match(token):
        return False
    has_letter = any(c.isalpha() for c in token)
    has_digit = any(c.isdigit() for c in token)
    hints = _STORE_CODE_HINTS.get(store, ())
    has_hint = any(h in token for h in hints)
    return has_letter and (has_digit or has_hint) and is_valid_coupon_code(token)


def _clean_line(line: str) -> str:
    return re.sub(r"\s+", " ", _EMOJI_PREFIX_RE.sub("", line)).strip(" :-–")


def extract_coupons_from_telegram_html(
    html: str,
    channel: str,
    now: datetime | None = None,
    store: str = "mercadolivre",
) -> list[Coupon]:
    """Extrai cupons de uma loja específica da página pública t.me/s/<canal>."""
    store_cfg = get_store_config(store)
    now = now or datetime.now(timezone.utc)
    soup = BeautifulSoup(html, "html.parser")
    coupons: list[Coupon] = []
    seen: set[str] = set()

    for message in soup.select(".tgme_widget_message"):
        text_el = message.select_one(".tgme_widget_message_text")
        if text_el is None:
            continue
        for br in text_el.find_all("br"):
            br.replace_with("\n")
        text = text_el.get_text("\n")
        if not _is_store_message(text, store_cfg):
            continue

        published_at = ""
        time_el = message.select_one(".tgme_widget_message_date time[datetime]")
        if time_el is not None:
            raw_dt = str(time_el.get("datetime") or "")
            try:
                dt = datetime.fromisoformat(raw_dt)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                if now - dt > MAX_MESSAGE_AGE:
                    continue
                published_at = dt.astimezone(timezone.utc).isoformat()
            except ValueError:
                pass

        lines = [_clean_line(l) for l in text.split("\n")]
        lines = [l for l in lines if l]
        title = next(
            (l for l in lines if not _looks_like_code(l, store_cfg.id) and not l.startswith("http")),
            f"Cupom {store_cfg.name}",
        )[:120]

        for idx, line in enumerate(lines):
            candidates: list[str] = []
            if _looks_like_code(line, store_cfg.id):
                candidates.append(line)
            candidates.extend(m.group(1) for m in INLINE_CODE_RE.finditer(line))
            for raw in candidates:
                code = normalize_code(raw)
                if not _looks_like_code(code, store_cfg.id) or code in seen:
                    continue
                seen.add(code)
                context = lines[idx - 1] if idx > 0 else line
                label = extract_discount_label(context) or extract_discount_label(line)
                detail = context if context != code else title
                description = f"{title} — {detail}" if detail and detail != title else title
                coupons.append(
                    Coupon(
                        code=code,
                        source=CouponSource.AGGREGATOR,
                        origin_detail=f"Telegram @{channel}",
                        description=description[:160],
                        discount_label=label,
                        published_at=published_at,
                        store=store_cfg.id,
                    )
                )
    return coupons


async def _fetch_channel_html(
    client: httpx.AsyncClient,
    channel: str,
    console: Console | None = None,
) -> str | None:
    try:
        response = await client.get(f"https://t.me/s/{channel}", follow_redirects=True)
        if response.status_code != 200:
            if console:
                console.print(f"[dim]Telegram @{channel}: HTTP {response.status_code} (ignorado)[/dim]")
            return None
        return response.text
    except Exception as exc:
        if console:
            console.print(f"[dim]Telegram @{channel} indisponível ({exc.__class__.__name__})[/dim]")
        return None


async def fetch_telegram_coupons(
    console: Console | None = None,
    timeout_seconds: float = 15.0,
    store: str = "mercadolivre",
) -> list[Coupon]:
    """Busca cupons de uma loja nos canais públicos do Telegram em paralelo."""
    store_cfg = get_store_config(store)
    async with httpx.AsyncClient(
        headers=DEFAULT_HEADERS,
        timeout=httpx.Timeout(timeout_seconds),
    ) as client:
        pages = await asyncio.gather(
            *(_fetch_channel_html(client, ch, console=console) for ch in TELEGRAM_CHANNELS)
        )
    all_coupons: list[Coupon] = []
    for ch, html in zip(TELEGRAM_CHANNELS, pages):
        if not html:
            continue
        coupons = extract_coupons_from_telegram_html(html, ch, store=store_cfg.id)
        if console:
            console.print(f"[cyan]Telegram @{ch}[/cyan]: {len(coupons)} cupom(ns) encontrado(s)")
        all_coupons.extend(coupons)
    return all_coupons


async def fetch_telegram_coupons_all_stores(
    console: Console | None = None,
    timeout_seconds: float = 15.0,
) -> dict[str, list[Coupon]]:
    """Baixa cada canal do Telegram uma única vez e classifica cupons para todas as lojas."""
    async with httpx.AsyncClient(
        headers=DEFAULT_HEADERS,
        timeout=httpx.Timeout(timeout_seconds),
    ) as client:
        pages = await asyncio.gather(
            *(_fetch_channel_html(client, ch, console=console) for ch in TELEGRAM_CHANNELS)
        )
    by_store: dict[str, list[Coupon]] = {s: [] for s in SUPPORTED_STORES}
    for ch, html in zip(TELEGRAM_CHANNELS, pages):
        if not html:
            continue
        for store_id in SUPPORTED_STORES:
            by_store[store_id].extend(extract_coupons_from_telegram_html(html, ch, store=store_id))
    return by_store
