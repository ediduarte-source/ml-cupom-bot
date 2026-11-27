"""Carregamento de cupons manuais via arquivo (.txt, .csv, .json) ou CLI."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from ..models import Coupon, CouponSource
from ..utils import is_valid_coupon_code, normalize_code


def parse_cli_codes(raw_codes: str | None) -> list[Coupon]:
    """Converte uma string separada por vírgula/espaço em objetos Coupon."""
    if not raw_codes:
        return []
    tokens = [part.strip() for part in raw_codes.replace(";", ",").split(",")]
    coupons: list[Coupon] = []
    for token in tokens:
        code = normalize_code(token)
        if is_valid_coupon_code(code):
            coupons.append(
                Coupon(
                    code=code,
                    source=CouponSource.MANUAL,
                    origin_detail="cli",
                )
            )
    return coupons


def load_manual_coupons(file_path: Path | None) -> list[Coupon]:
    """Carrega cupons de um arquivo .txt, .csv ou .json."""
    if file_path is None or not file_path.exists():
        return []

    suffix = file_path.suffix.lower()
    if suffix == ".json":
        return _load_json(file_path)
    if suffix == ".csv":
        return _load_csv(file_path)
    return _load_text(file_path)


def _load_text(file_path: Path) -> list[Coupon]:
    coupons: list[Coupon] = []
    for line in file_path.read_text(encoding="utf-8").splitlines():
        cleaned = line.split("#", 1)[0].strip()
        if not cleaned:
            continue
        code = normalize_code(cleaned)
        if is_valid_coupon_code(code):
            coupons.append(
                Coupon(
                    code=code,
                    source=CouponSource.MANUAL,
                    origin_detail=file_path.name,
                )
            )
    return coupons


def _load_csv(file_path: Path) -> list[Coupon]:
    coupons: list[Coupon] = []
    with file_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames and any(
            col.lower() in {"code", "codigo", "cupom"} for col in reader.fieldnames
        ):
            code_col = next(
                col
                for col in reader.fieldnames
                if col.lower() in {"code", "codigo", "cupom"}
            )
            desc_col = next(
                (
                    col
                    for col in reader.fieldnames
                    if col.lower() in {"description", "descricao", "desc"}
                ),
                None,
            )
            for row in reader:
                code = normalize_code(row.get(code_col, "") or "")
                if is_valid_coupon_code(code):
                    coupons.append(
                        Coupon(
                            code=code,
                            source=CouponSource.MANUAL,
                            origin_detail=file_path.name,
                            description=(row.get(desc_col, "") or "").strip()
                            if desc_col
                            else "",
                        )
                    )
        else:
            handle.seek(0)
            for row in csv.reader(handle):
                if not row:
                    continue
                code = normalize_code(row[0])
                if is_valid_coupon_code(code):
                    coupons.append(
                        Coupon(
                            code=code,
                            source=CouponSource.MANUAL,
                            origin_detail=file_path.name,
                            description=row[1].strip() if len(row) > 1 else "",
                        )
                    )
    return coupons


def _load_json(file_path: Path) -> list[Coupon]:
    raw = json.loads(file_path.read_text(encoding="utf-8"))
    items = raw if isinstance(raw, list) else raw.get("coupons", [])
    coupons: list[Coupon] = []
    for item in items:
        if isinstance(item, str):
            code = normalize_code(item)
            desc = ""
        elif isinstance(item, dict):
            code = normalize_code(
                str(item.get("code") or item.get("codigo") or item.get("cupom") or "")
            )
            desc = str(item.get("description") or item.get("descricao") or "").strip()
        else:
            continue

        if is_valid_coupon_code(code):
            coupons.append(
                Coupon(
                    code=code,
                    source=CouponSource.MANUAL,
                    origin_detail=file_path.name,
                    description=desc,
                )
            )
    return coupons
