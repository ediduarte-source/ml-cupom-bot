"""Testes unitários para fontes manuais e extração de HTML de agregadores."""

import json
from pathlib import Path

from ml_cupom.sources.aggregators import extract_coupons_from_html
from ml_cupom.sources.manual import load_manual_coupons, parse_cli_codes


def test_parse_cli_codes() -> None:
    coupons = parse_cli_codes("meli10, DESCONTO20; CUPOM, ")
    assert [c.code for c in coupons] == ["MELI10", "DESCONTO20"]


def test_load_manual_coupons_txt(tmp_path: Path) -> None:
    f = tmp_path / "cupons.txt"
    f.write_text("# comentario\nMELI15\n  promo25 # inline\n\n", encoding="utf-8")
    coupons = load_manual_coupons(f)
    assert [c.code for c in coupons] == ["MELI15", "PROMO25"]


def test_load_manual_coupons_csv(tmp_path: Path) -> None:
    f = tmp_path / "cupons.csv"
    f.write_text("codigo,descricao\nMELI30,30 reais off\nAPP10,10% no app\n", encoding="utf-8")
    coupons = load_manual_coupons(f)
    assert [c.code for c in coupons] == ["MELI30", "APP10"]
    assert coupons[0].description == "30 reais off"


def test_load_manual_coupons_json(tmp_path: Path) -> None:
    f = tmp_path / "cupons.json"
    f.write_text(
        json.dumps([{"code": "ML50", "description": "R$50 OFF"}, "FRETE01"]),
        encoding="utf-8",
    )
    coupons = load_manual_coupons(f)
    assert [c.code for c in coupons] == ["ML50", "FRETE01"]


def test_extract_coupons_from_aggregator_html() -> None:
    html = """
    <html>
      <head>
        <script type="application/ld+json">
          {"@type": "Offer", "couponCode": "JSONLD15", "name": "15% OFF"}
        </script>
      </head>
      <body>
        <button data-coupon-code="ATTR20">Ver cupom</button>
        <span class="coupon-code">CLASS10</span>
        <p>Use o código: TEXTO30 na finalização.</p>
        <span class="coupon-code">DESCONTO</span>
      </body>
    </html>
    """
    coupons = extract_coupons_from_html(html, "TesteAgg")
    codes = {c.code for c in coupons}
    assert codes == {"JSONLD15", "ATTR20", "CLASS10", "TEXTO30"}


def test_extract_coupons_from_telegram_html() -> None:
    from datetime import datetime, timezone

    from ml_cupom.sources.telegram import extract_coupons_from_telegram_html

    html = """
    <div class="tgme_widget_message">
      <div class="tgme_widget_message_text">🟨 CUPONS MERCADO LIVRE<br/>R$30 OFF acima de R$199:<br/>MELI33M<br/>ATIVE AQUI: https://meli.la/abc</div>
      <a class="tgme_widget_message_date"><time datetime="2026-11-29T22:00:12+00:00"></time></a>
    </div>
    <div class="tgme_widget_message">
      <div class="tgme_widget_message_text">Cupom Shopee<br/>R$20 OFF<br/>SHOP20OFF</div>
      <a class="tgme_widget_message_date"><time datetime="2026-11-29T22:00:12+00:00"></time></a>
    </div>
    """
    now = datetime(2026, 11, 30, tzinfo=timezone.utc)
    coupons = extract_coupons_from_telegram_html(html, "canal_teste", now=now)
    assert [c.code for c in coupons] == ["MELI33M"]
    assert coupons[0].discount_label == "R$30 OFF"
    assert coupons[0].origin_detail == "Telegram @canal_teste"
    assert coupons[0].published_at.startswith("2026-11-29T22:00:12")


def test_filter_active_coupons_24h() -> None:
    from datetime import datetime, timedelta, timezone

    from ml_cupom.models import Coupon, CouponSource
    from ml_cupom.utils import filter_active_coupons

    now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
    recent = Coupon(
        code="RECENTE10",
        source=CouponSource.AGGREGATOR,
        published_at=(now - timedelta(hours=23)).isoformat(),
    )
    expired = Coupon(
        code="EXPIRADO10",
        source=CouponSource.AGGREGATOR,
        published_at=(now - timedelta(hours=25)).isoformat(),
    )
    manual_old = Coupon(
        code="MANUAL10",
        source=CouponSource.MANUAL,
        published_at=(now - timedelta(hours=72)).isoformat(),
    )

    active = filter_active_coupons([recent, expired, manual_old], now=now)
    assert [c.code for c in active] == ["RECENTE10", "MANUAL10"]


def test_extract_coupons_from_telegram_multi_store() -> None:
    from datetime import datetime, timezone

    from ml_cupom.sources.telegram import extract_coupons_from_telegram_html

    html = """
    <div class="tgme_widget_message">
      <div class="tgme_widget_message_text">Cupom Shopee<br/>20% OFF<br/>SHOP20OFF<br/>https://s.shopee.com.br/abc</div>
      <a class="tgme_widget_message_date"><time datetime="2026-12-26T09:00:00+00:00"></time></a>
    </div>
    <div class="tgme_widget_message">
      <div class="tgme_widget_message_text">Cupom Amazon Brasil<br/>R$30 OFF<br/>AMZ30OFF<br/>https://amzn.to/abc</div>
      <a class="tgme_widget_message_date"><time datetime="2026-12-26T09:00:00+00:00"></time></a>
    </div>
    <div class="tgme_widget_message">
      <div class="tgme_widget_message_text">Cupom AliExpress<br/>R$50 OFF<br/>AEBR50<br/>https://s.click.aliexpress.com/abc</div>
      <a class="tgme_widget_message_date"><time datetime="2026-12-26T09:00:00+00:00"></time></a>
    </div>
    """
    now = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)
    assert [c.code for c in extract_coupons_from_telegram_html(html, "ch", now=now, store="shopee")] == ["SHOP20OFF"]
    assert [c.code for c in extract_coupons_from_telegram_html(html, "ch", now=now, store="amazon")] == ["AMZ30OFF"]
    assert [c.code for c in extract_coupons_from_telegram_html(html, "ch", now=now, store="aliexpress")] == ["AEBR50"]
