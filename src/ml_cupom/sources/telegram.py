"""Coleta de cupons do Mercado Livre em canais públicos populares do Telegram.

Usa apenas a prévia web pública dos canais (https://t.me/s/<canal>), sem login
nem API privada. Somente mensagens que citam o Mercado Livre são consideradas.
"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone

import httpx
from bs4 import BeautifulSoup
from rich.console import Console

from ..models import Coupon, CouponSource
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

MAX_MESSAGE_AGE = timedelta(hours=48)

ML_MARKERS = ("mercado livre", "mercadolivre", "meli.la", "mercadolibre", "#meli", " meli ")
OTHER_STORES = (
    "amazon", "shopee", "shope.ee", "aliexpress", "magalu", "magazine luiza",
    "kabum", "shein", "temu", "casas bahia", "americanas",
)

STANDALONE_CODE_RE = re.compile(r"^[A-Z0-9]{4,24}$")
INLINE_CODE_RE = re.compile(r"(?i:cupom|c[oó]digo|use|code)\s*[:\-–]?\s*([A-Z0-9]{4,24})\b")
_EMOJI_PREFIX_RE = re.compile(r"^[^\wÀ-ÿ$#]+")


def _is_ml_message(text: str) -> bool:
    lowered = f" {text.lower()} "
    if not any(marker in lowered for marker in ML_MARKERS):
        return False
    # Mensagem mista (ex: "Cupom Shopee ... Mercado Livre") só é aceita se o ML predomina
    mentions_ml = sum(lowered.count(m) for m in ML_MARKERS)
    mentions_other = sum(lowered.count(s) for s in OTHER_STORES)
    return mentions_ml >= mentions_other


def _looks_like_code(token: str) -> bool:
    if not STANDALONE_CODE_RE.match(token):
        return False
    has_letter = any(c.isalpha() for c in token)
    has_digit = any(c.isdigit() for c in token)
    # Palavras em caixa alta (ex: "OFERTAS") são ignoradas, exceto as que contêm MELI
    return has_letter and (has_digit or "MELI" in token) and is_valid_coupon_code(token)


def _clean_line(line: str) -> str:
    return re.sub(r"\s+", " ", _EMOJI_PREFIX_RE.sub("", line)).strip(" :-–")


def extract_coupons_from_telegram_html(
    html: str,
    channel: str,
    now: datetime | None = None,
) -> list[Coupon]:
    """Extrai cupons do Mercado Livre da página pública t.me/s/<canal>."""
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
        if not _is_ml_message(text):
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
            (l for l in lines if not _looks_like_code(l) and not l.startswith("http")),
            "Cupom Mercado Livre",
        )[:120]

        for idx, line in enumerate(lines):
            candidates: list[str] = []
            if _looks_like_code(line):
                candidates.append(line)
            candidates.extend(m.group(1) for m in INLINE_CODE_RE.finditer(line))
            for raw in candidates:
                code = normalize_code(raw)
                if not _looks_like_code(code) or code in seen:
                    continue
                seen.add(code)
                # Contexto do desconto: linha anterior (ex: "R$30 OFF acima de R$199:")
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
                    )
                )
    return coupons


async def _fetch_channel(
    client: httpx.AsyncClient,
    channel: str,
    console: Console | None = None,
) -> list[Coupon]:
    try:
        response = await client.get(f"https://t.me/s/{channel}", follow_redirects=True)
        if response.status_code != 200:
            if console:
                console.print(f"[dim]Telegram @{channel}: HTTP {response.status_code} (ignorado)[/dim]")
            return []
        coupons = extract_coupons_from_telegram_html(response.text, channel)
        if console:
            console.print(f"[cyan]Telegram @{channel}[/cyan]: {len(coupons)} cupom(ns) encontrado(s)")
        return coupons
    except Exception as exc:
        if console:
            console.print(f"[dim]Telegram @{channel} indisponível ({exc.__class__.__name__})[/dim]")
        return []


async def fetch_telegram_coupons(
    console: Console | None = None,
    timeout_seconds: float = 15.0,
) -> list[Coupon]:
    """Busca cupons do Mercado Livre nos canais públicos do Telegram em paralelo."""
    async with httpx.AsyncClient(
        headers=DEFAULT_HEADERS,
        timeout=httpx.Timeout(timeout_seconds),
    ) as client:
        results = await asyncio.gather(
            *(_fetch_channel(client, ch, console=console) for ch in TELEGRAM_CHANNELS)
        )
    return [coupon for batch in results for coupon in batch]
