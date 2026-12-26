"""Interface de linha de comando (CLI) da aplicação ML Cupom Bot."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Sequence

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from .browser import DEFAULT_PROFILE_DIR, ensure_logged_in, open_persistent_browser
from .cart_applier import CartCouponApplier
from .models import CartSummary, Coupon, CouponStatus
from .sources import (
    collect_and_activate_official_coupons,
    fetch_aggregator_coupons,
    fetch_telegram_coupons,
    load_manual_coupons,
    parse_cli_codes,
)
from .utils import deduplicate_coupons, filter_active_coupons, format_brl


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ml-cupom-bot",
        description=(
            "Busca cupons disponíveis do Mercado Livre (página oficial, agregadores "
            "públicos, canais do Telegram e lista manual) e aplica o melhor desconto no seu carrinho."
        ),
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # Comando principal: run (coleta + ativa + testa e aplica o melhor)
    run_cmd = subparsers.add_parser(
        "run",
        help="Coleta cupons de todas as fontes, ativa os oficiais e aplica o melhor no carrinho.",
    )
    _add_common_source_args(run_cmd)
    _add_cart_args(run_cmd)
    run_cmd.add_argument(
        "--no-activate",
        action="store_true",
        help="Não clicar em 'Ativar/Aplicar' nos cupons da página oficial do ML.",
    )

    # Comando: collect (apenas coleta e exibe/salva cupons sem mexer no carrinho)
    collect_cmd = subparsers.add_parser(
        "collect",
        help="Apenas coleta e lista os cupons disponíveis sem alterar o carrinho.",
    )
    _add_common_source_args(collect_cmd)
    collect_cmd.add_argument(
        "--output",
        type=Path,
        default=Path("cupons_encontrados.json"),
        help="Arquivo JSON para salvar os cupons coletados (padrão: cupons_encontrados.json).",
    )
    collect_cmd.add_argument(
        "--profile-dir",
        type=Path,
        default=DEFAULT_PROFILE_DIR,
        help="Diretório do perfil persistente do navegador.",
    )

    # Comando: apply (testa códigos específicos ou de um arquivo direto no carrinho)
    apply_cmd = subparsers.add_parser(
        "apply",
        help="Testa códigos específicos (via --codes ou --file) direto no carrinho.",
    )
    apply_cmd.add_argument(
        "--codes",
        type=str,
        default=None,
        help="Códigos separados por vírgula (ex: MELI10,DESCONTO15).",
    )
    apply_cmd.add_argument(
        "--file",
        type=Path,
        default=Path("cupons.txt"),
        help="Arquivo .txt, .csv ou .json com códigos manuais (padrão: cupons.txt).",
    )
    _add_cart_args(apply_cmd)

    return parser


def _add_common_source_args(cmd: argparse.ArgumentParser) -> None:
    cmd.add_argument(
        "--codes",
        type=str,
        default=None,
        help="Códigos extras separados por vírgula (ex: MELI10,DESCONTO15).",
    )
    cmd.add_argument(
        "--file",
        type=Path,
        default=Path("cupons.txt"),
        help="Arquivo .txt, .csv ou .json com códigos manuais (padrão: cupons.txt).",
    )
    cmd.add_argument(
        "--no-official",
        action="store_true",
        help="Ignorar a página oficial de cupons do Mercado Livre.",
    )
    cmd.add_argument(
        "--no-aggregators",
        action="store_true",
        help="Ignorar agregadores públicos de cupons da web.",
    )
    cmd.add_argument(
        "--store",
        choices=("mercadolivre", "shopee", "amazon", "aliexpress"),
        default="mercadolivre",
        help="Loja alvo para coleta de cupons (padrão: mercadolivre).",
    )
    cmd.add_argument(
        "--no-telegram",
        action="store_true",
        help="Ignorar canais públicos de cupons no Telegram.",
    )


def _add_cart_args(cmd: argparse.ArgumentParser) -> None:
    cmd.add_argument(
        "--mode",
        choices=("best", "first"),
        default="best",
        help="'best' testa todos e aplica o maior desconto; 'first' para no primeiro válido.",
    )
    cmd.add_argument(
        "--delay",
        type=float,
        default=2.0,
        help="Intervalo em segundos entre tentativas de cupom (padrão: 2.0).",
    )
    cmd.add_argument(
        "--profile-dir",
        type=Path,
        default=DEFAULT_PROFILE_DIR,
        help="Diretório do perfil persistente do navegador.",
    )
    cmd.add_argument(
        "--export",
        type=Path,
        default=None,
        help="Exportar relatório completo de resultados para um arquivo JSON.",
    )


def render_coupons_table(coupons: list[Coupon], console: Console) -> None:
    table = Table(title=f"Cupons Coletados ({len(coupons)})", show_lines=False)
    table.add_column("Código", style="bold cyan")
    table.add_column("Fonte", style="magenta")
    table.add_column("Origem", style="dim")
    table.add_column("Descrição")

    for coupon in coupons:
        table.add_row(
            coupon.code,
            coupon.source.value,
            coupon.origin_detail or "—",
            coupon.description or coupon.discount_label or "—",
        )
    console.print(table)


def render_summary(summary: CartSummary, console: Console) -> None:
    if summary.results:
        table = Table(
            title=f"Status de Todos os Cupons Testados ({len(summary.results)})",
            show_lines=False,
        )
        table.add_column("Código", style="bold cyan")
        table.add_column("Fonte", style="dim")
        table.add_column("Status")
        table.add_column("Desconto", justify="right")
        table.add_column("Total c/ Cupom", justify="right")
        table.add_column("Retorno")

        for res in summary.results:
            if res.status == CouponStatus.APPLIED:
                status_str = "[bold green]✓ aplicado[/bold green]"
                discount_str = f"[bold green]{format_brl(res.discount_amount)}[/bold green]"
                total_str = f"[green]{format_brl(res.total_after)}[/green]"
            else:
                status_str = f"[dim]{res.status.value}[/dim]"
                discount_str = "—"
                total_str = "—"
            table.add_row(
                res.code,
                res.source.value,
                status_str,
                discount_str,
                total_str,
                res.message or "—",
            )
        console.print(table)

        valid_results = sorted(
            [r for r in summary.results if r.is_valid],
            key=lambda r: r.discount_amount,
            reverse=True,
        )
        if valid_results:
            valid_table = Table(
                title=f"Cupons Válidos no Seu Carrinho ({len(valid_results)})",
                show_lines=False,
                border_style="green",
            )
            valid_table.add_column("#", justify="right", style="dim")
            valid_table.add_column("Código", style="bold cyan")
            valid_table.add_column("Desconto", justify="right", style="bold green")
            valid_table.add_column("Total Final", justify="right")
            valid_table.add_column("Observação")

            best_code = summary.best_coupon.code if summary.best_coupon else None
            for rank, res in enumerate(valid_results, start=1):
                tag = "★ MELHOR (mantido no carrinho)" if res.code == best_code else res.message
                valid_table.add_row(
                    str(rank),
                    res.code,
                    format_brl(res.discount_amount),
                    format_brl(res.total_after),
                    tag,
                )
            console.print(valid_table)

    if summary.best_coupon:
        body = (
            f"[bold green]Melhor cupom aplicado:[/bold green] [bold cyan]{summary.best_coupon.code}[/bold cyan]\n"
            f"Total inicial: {format_brl(summary.initial_total)}\n"
            f"Total final:   [bold green]{format_brl(summary.final_total)}[/bold green]\n"
            f"Economia:      [bold green]{format_brl(max(summary.total_savings, summary.best_coupon.discount_amount))}[/bold green]"
        )
    else:
        body = (
            "[yellow]Nenhum código de cupom gerou desconto adicional no carrinho atual.[/yellow]\n"
            f"Cupons oficiais ativados na conta: {summary.activated_official_count}\n"
            f"Total atual do carrinho: {format_brl(summary.final_total)}"
        )

    console.print(Panel(body, title="Resumo Final", border_style="green" if summary.best_coupon else "yellow"))


async def _handle_run(args: argparse.Namespace, console: Console) -> int:
    collected: list[Coupon] = []
    collected.extend(parse_cli_codes(args.codes))
    collected.extend(load_manual_coupons(args.file))

    if not args.no_telegram:
        console.print(f"[cyan]Buscando cupons ({args.store}) em canais públicos do Telegram...[/cyan]")
        collected.extend(await fetch_telegram_coupons(console=console, store=args.store))

    if not args.no_aggregators:
        console.print(f"[cyan]Buscando cupons ({args.store}) em agregadores públicos...[/cyan]")
        collected.extend(await fetch_aggregator_coupons(console=console, store=args.store))

    activated_official = 0
    async with open_persistent_browser(profile_dir=args.profile_dir, headless=False) as context:
        page = context.pages[0] if context.pages else await context.new_page()
        await ensure_logged_in(page, console)

        if not args.no_official:
            official_result = await collect_and_activate_official_coupons(
                page=page,
                console=console,
                activate=not args.no_activate,
            )
            collected.extend(official_result.coupons)
            activated_official = official_result.activated_count

        deduped = deduplicate_coupons(collected)
        unique_coupons = filter_active_coupons(deduped)
        expired_count = len(deduped) - len(unique_coupons)
        if expired_count:
            console.print(
                f"[dim]{expired_count} cupom(ns) descartado(s) por estarem inativos (>24h).[/dim]"
            )
        if unique_coupons:
            render_coupons_table(unique_coupons, console)
        else:
            console.print(
                "[yellow]Nenhum código de cupom textual encontrado nas fontes selecionadas.[/yellow]"
            )

        applier = CartCouponApplier(page=page, console=console, delay_seconds=args.delay)
        summary = await applier.apply_all_and_pick_best(
            coupons=unique_coupons,
            mode=args.mode,
            activated_official_count=activated_official,
        )
        render_summary(summary, console)

        if args.export:
            args.export.write_text(
                json.dumps(summary.to_dict(), indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            console.print(f"[green]Relatório salvo em:[/green] {args.export}")

        console.print(
            "\n[bold]O carrinho está pronto na janela do navegador.[/bold] "
            "Pressione ENTER quando quiser fechar o navegador."
        )
        await asyncio.to_thread(input, "")

    return 0


async def _handle_collect(args: argparse.Namespace, console: Console) -> int:
    collected: list[Coupon] = []
    collected.extend(parse_cli_codes(args.codes))
    collected.extend(load_manual_coupons(args.file))

    if not args.no_telegram:
        console.print(f"[cyan]Buscando cupons ({args.store}) em canais públicos do Telegram...[/cyan]")
        collected.extend(await fetch_telegram_coupons(console=console, store=args.store))

    if not args.no_aggregators:
        console.print(f"[cyan]Buscando cupons ({args.store}) em agregadores públicos...[/cyan]")
        collected.extend(await fetch_aggregator_coupons(console=console, store=args.store))

    if not args.no_official:
        async with open_persistent_browser(profile_dir=args.profile_dir, headless=False) as context:
            page = context.pages[0] if context.pages else await context.new_page()
            await ensure_logged_in(page, console)
            official_result = await collect_and_activate_official_coupons(
                page=page,
                console=console,
                activate=False,
            )
            collected.extend(official_result.coupons)

    deduped = deduplicate_coupons(collected)
    unique_coupons = filter_active_coupons(deduped)
    expired_count = len(deduped) - len(unique_coupons)
    if expired_count:
        console.print(
            f"[dim]{expired_count} cupom(ns) descartado(s) por estarem inativos (>24h).[/dim]"
        )
    render_coupons_table(unique_coupons, console)

    if args.output:
        args.output.write_text(
            json.dumps(
                [c.to_dict() for c in unique_coupons],
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        console.print(f"[green]Cupons salvos em:[/green] {args.output}")
    return 0


async def _handle_apply(args: argparse.Namespace, console: Console) -> int:
    collected = deduplicate_coupons(
        parse_cli_codes(args.codes) + load_manual_coupons(args.file)
    )
    if not collected:
        console.print(
            "[bold red]Nenhum código fornecido.[/bold red] "
            "Use --codes COD1,COD2 ou adicione códigos em cupons.txt."
        )
        return 1

    render_coupons_table(collected, console)

    async with open_persistent_browser(profile_dir=args.profile_dir, headless=False) as context:
        page = context.pages[0] if context.pages else await context.new_page()
        await ensure_logged_in(page, console)

        applier = CartCouponApplier(page=page, console=console, delay_seconds=args.delay)
        summary = await applier.apply_all_and_pick_best(
            coupons=collected,
            mode=args.mode,
        )
        render_summary(summary, console)

        if args.export:
            args.export.write_text(
                json.dumps(summary.to_dict(), indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            console.print(f"[green]Relatório salvo em:[/green] {args.export}")

        console.print(
            "\n[bold]O carrinho está pronto na janela do navegador.[/bold] "
            "Pressione ENTER quando quiser fechar o navegador."
        )
        await asyncio.to_thread(input, "")

    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    console = Console()

    try:
        if args.command == "run":
            return asyncio.run(_handle_run(args, console))
        if args.command == "collect":
            return asyncio.run(_handle_collect(args, console))
        if args.command == "apply":
            return asyncio.run(_handle_apply(args, console))
    except KeyboardInterrupt:
        console.print("\n[yellow]Execução cancelada pelo usuário.[/yellow]")
        return 130
    return 0
