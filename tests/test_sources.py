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
