"""Configurações das lojas suportadas pelo Economiza by Edi."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AggregatorTarget:
    name: str
    url: str


@dataclass(frozen=True)
class StoreConfig:
    id: str
    name: str
    short_name: str
    cart_url: str
    coupons_url: str
    markers: tuple[str, ...]
    other_store_markers: tuple[str, ...]
    aggregator_targets: tuple[AggregatorTarget, ...]


SUPPORTED_STORES: tuple[str, ...] = (
    "mercadolivre",
    "shopee",
    "amazon",
    "aliexpress",
)

STORES: dict[str, StoreConfig] = {
    "mercadolivre": StoreConfig(
        id="mercadolivre",
        name="Mercado Livre",
        short_name="ML",
        cart_url="https://www.mercadolivre.com.br/gz/cart/v2",
        coupons_url="https://www.mercadolivre.com.br/cupons",
        markers=("mercado livre", "mercadolivre", "meli.la", "mercadolibre", "#meli", " meli "),
        other_store_markers=(
            "amazon",
            "amzn.to",
            "shopee",
            "shope.ee",
            "aliexpress",
            "magalu",
            "magazine luiza",
            "kabum",
            "shein",
            "temu",
            "casas bahia",
            "americanas",
        ),
        aggregator_targets=(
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
            AggregatorTarget("Oferta Esperta", "https://ofertaesperta.com/cupons/mercado-livre"),
        ),
    ),
    "shopee": StoreConfig(
        id="shopee",
        name="Shopee",
        short_name="Shopee",
        cart_url="https://shopee.com.br/cart",
        coupons_url="https://shopee.com.br/m/cupom-de-desconto",
        markers=("shopee", "shope.ee", "s.shopee", "#shopee"),
        other_store_markers=(
            "mercado livre",
            "mercadolivre",
            "meli.la",
            "amazon",
            "amzn.to",
            "aliexpress",
            "magalu",
            "magazine luiza",
            "kabum",
            "shein",
            "temu",
        ),
        aggregator_targets=(
            AggregatorTarget("Descontos Top", "https://descontostop.com.br/loja/cupom-desconto-shopee/"),
            AggregatorTarget("Cuponomia", "https://www.cuponomia.com.br/desconto/shopee"),
            AggregatorTarget("PegaDesconto", "https://pegadesconto.com.br/cupom-de-desconto/shopee/"),
            AggregatorTarget("Promobit", "https://www.promobit.com.br/cupons/loja/shopee/"),
        ),
    ),
    "amazon": StoreConfig(
        id="amazon",
        name="Amazon Brasil",
        short_name="Amazon",
        cart_url="https://www.amazon.com.br/gp/cart/view.html",
        coupons_url="https://www.amazon.com.br/coupons",
        markers=("amazon", "amzn.to", "link.amazon", "amazon.com.br", "#amazon"),
        other_store_markers=(
            "mercado livre",
            "mercadolivre",
            "meli.la",
            "shopee",
            "shope.ee",
            "aliexpress",
            "magalu",
            "magazine luiza",
            "kabum",
            "shein",
            "temu",
        ),
        aggregator_targets=(
            AggregatorTarget("Descontos Top", "https://descontostop.com.br/loja/cupom-desconto-amazon/"),
            AggregatorTarget("Cuponomia", "https://www.cuponomia.com.br/desconto/amazon"),
            AggregatorTarget("PegaDesconto", "https://pegadesconto.com.br/cupom-de-desconto/amazon/"),
            AggregatorTarget("Promobit", "https://www.promobit.com.br/cupons/loja/amazon/"),
        ),
    ),
    "aliexpress": StoreConfig(
        id="aliexpress",
        name="AliExpress",
        short_name="AliExpress",
        cart_url="https://www.aliexpress.com/p/shoppingcart/index.html",
        coupons_url="https://www.aliexpress.com/p/coupon/index.html",
        markers=("aliexpress", "ali express", "s.click.aliexpress", "aliexpress.com", "#aliexpress"),
        other_store_markers=(
            "mercado livre",
            "mercadolivre",
            "meli.la",
            "shopee",
            "shope.ee",
            "amazon",
            "amzn.to",
            "magalu",
            "magazine luiza",
            "kabum",
            "shein",
            "temu",
        ),
        aggregator_targets=(
            AggregatorTarget("Descontos Top", "https://descontostop.com.br/loja/cupom-desconto-aliexpress/"),
            AggregatorTarget("Cuponomia", "https://www.cuponomia.com.br/desconto/aliexpress"),
            AggregatorTarget("PegaDesconto", "https://pegadesconto.com.br/cupom-de-desconto/aliexpress/"),
            AggregatorTarget("Promobit", "https://www.promobit.com.br/cupons/loja/aliexpress/"),
        ),
    ),
}


def get_store_config(store_id: str) -> StoreConfig:
    """Retorna a configuração da loja solicitada."""
    normalized = (store_id or "mercadolivre").strip().lower()
    if normalized not in STORES:
        raise ValueError(
            f"Loja inválida: {store_id!r}. Opções válidas: {', '.join(SUPPORTED_STORES)}"
        )
    return STORES[normalized]
