"""组合配置与净值 CSV 的加载、校验和日期对齐。"""

from __future__ import annotations

import csv
import json
from datetime import date
from pathlib import Path
from typing import Iterable

from .models import Fund, NavSeries, Portfolio

WEIGHT_TOLERANCE = 1e-6


class PortfolioValidationError(ValueError):
    """组合配置或净值数据不合法时抛出。"""


def _require_number(value: object, field: str, context: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PortfolioValidationError(f"{context}: 字段 {field} 必须是数字")
    result = float(value)
    if result != result or result in (float("inf"), float("-inf")):
        raise PortfolioValidationError(f"{context}: 字段 {field} 必须是有限数字")
    return result


def load_portfolio(path: str | Path) -> Portfolio:
    """读取并校验组合 JSON 配置。"""
    file_path = Path(path)
    try:
        raw = json.loads(file_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise PortfolioValidationError(f"找不到组合配置文件: {file_path}") from exc
    except json.JSONDecodeError as exc:
        raise PortfolioValidationError(f"组合配置不是合法 JSON ({file_path}): {exc}") from exc

    if not isinstance(raw, dict):
        raise PortfolioValidationError("组合配置顶层必须是 JSON 对象")

    name = raw.get("name", "未命名组合")
    if not isinstance(name, str) or not name.strip():
        raise PortfolioValidationError("组合配置 name 必须是非空字符串")
    currency = raw.get("base_currency", "CNY")
    if not isinstance(currency, str) or not currency.strip():
        raise PortfolioValidationError("组合配置 base_currency 必须是非空字符串")

    raw_funds = raw.get("funds")
    if not isinstance(raw_funds, list) or not raw_funds:
        raise PortfolioValidationError("组合配置 funds 必须是非空数组")

    funds: list[Fund] = []
    seen_codes: set[str] = set()
    for index, item in enumerate(raw_funds):
        context = f"第 {index + 1} 只基金"
        if not isinstance(item, dict):
            raise PortfolioValidationError(f"{context}: 必须是 JSON 对象")

        code = item.get("code")
        if not isinstance(code, str) or not code.strip():
            raise PortfolioValidationError(f"{context}: code 必须是非空字符串")
        code = code.strip()
        if code in seen_codes:
            raise PortfolioValidationError(f"{context}: 基金代码 {code} 重复")
        seen_codes.add(code)

        fund_name = item.get("name", code)
        if not isinstance(fund_name, str) or not fund_name.strip():
            raise PortfolioValidationError(f"{context} ({code}): name 必须是非空字符串")

        category = item.get("category")
        if not isinstance(category, str) or not category.strip():
            raise PortfolioValidationError(f"{context} ({code}): category 必须是非空字符串")

        if "target_weight" not in item:
            raise PortfolioValidationError(f"{context} ({code}): 缺少 target_weight")
        weight = _require_number(item["target_weight"], "target_weight", f"{context} ({code})")
        if weight < 0 or weight > 1:
            raise PortfolioValidationError(
                f"{context} ({code}): target_weight 必须在 [0, 1] 区间内（小数形式），当前为 {weight}"
            )

        has_shares = "shares" in item and item["shares"] is not None
        has_amount = "amount" in item and item["amount"] is not None
        if not has_shares and not has_amount:
            raise PortfolioValidationError(f"{context} ({code}): 必须提供 shares 或 amount 之一")
        if has_shares and has_amount:
            raise PortfolioValidationError(f"{context} ({code}): shares 与 amount 只能提供其一")

        shares: float | None = None
        amount: float | None = None
        if has_shares:
            shares = _require_number(item["shares"], "shares", f"{context} ({code})")
            if shares < 0:
                raise PortfolioValidationError(f"{context} ({code}): shares 不能为负数")
        if has_amount:
            amount = _require_number(item["amount"], "amount", f"{context} ({code})")
            if amount < 0:
                raise PortfolioValidationError(f"{context} ({code}): amount 不能为负数")

        funds.append(
            Fund(
                code=code,
                name=fund_name.strip(),
                category=category.strip(),
                target_weight=weight,
                shares=shares,
                amount=amount,
            )
        )

    total_weight = sum(fund.target_weight for fund in funds)
    if abs(total_weight - 1.0) > WEIGHT_TOLERANCE:
        raise PortfolioValidationError(
            f"目标权重合计必须为 100%（小数合计为 1.0），当前合计为 {total_weight:.6f}"
        )

    return Portfolio(name=name.strip(), funds=funds, base_currency=currency.strip())


def load_nav_csv(path: str | Path) -> dict[str, NavSeries]:
    """读取净值 CSV（列：date,fund_code,nav），按基金代码返回升序序列。"""
    file_path = Path(path)
    try:
        handle = file_path.open("r", encoding="utf-8", newline="")
    except FileNotFoundError as exc:
        raise PortfolioValidationError(f"找不到净值文件: {file_path}") from exc

    grouped: dict[str, dict[date, float]] = {}
    with handle:
        reader = csv.DictReader(handle)
        expected = {"date", "fund_code", "nav"}
        if reader.fieldnames is None or not expected.issubset(set(reader.fieldnames)):
            raise PortfolioValidationError(
                f"净值 CSV 缺少必要列（需要 date,fund_code,nav），实际列为 {reader.fieldnames}"
            )
        for line_no, row in enumerate(reader, start=2):
            raw_date = (row.get("date") or "").strip()
            code = (row.get("fund_code") or "").strip()
            raw_nav = (row.get("nav") or "").strip()
            if not code:
                raise PortfolioValidationError(f"净值 CSV 第 {line_no} 行 fund_code 为空")
            try:
                nav_date = date.fromisoformat(raw_date)
            except ValueError as exc:
                raise PortfolioValidationError(
                    f"净值 CSV 第 {line_no} 行 date 非法（应为 YYYY-MM-DD）: {raw_date}"
                ) from exc
            try:
                nav = float(raw_nav)
            except ValueError as exc:
                raise PortfolioValidationError(
                    f"净值 CSV 第 {line_no} 行 nav 非法: {raw_nav}"
                ) from exc
            if nav <= 0 or nav != nav or nav in (float("inf"), float("-inf")):
                raise PortfolioValidationError(
                    f"净值 CSV 第 {line_no} 行 nav 必须为正的有限数字: {raw_nav}"
                )
            series = grouped.setdefault(code, {})
            if nav_date in series:
                raise PortfolioValidationError(
                    f"净值 CSV 第 {line_no} 行存在重复记录: {code} @ {nav_date.isoformat()}"
                )
            series[nav_date] = nav

    result: dict[str, NavSeries] = {}
    for code, mapping in grouped.items():
        dates = sorted(mapping)
        result[code] = NavSeries(code=code, dates=dates, navs=[mapping[d] for d in dates])
    return result


def align_nav_series(
    nav_data: dict[str, NavSeries], codes: Iterable[str]
) -> tuple[list[date], dict[str, list[float]]]:
    """按所有基金共同交易日对齐净值序列。

    返回 (共同日期列表, {基金代码: 对齐后的净值列表})。
    """
    code_list = list(codes)
    if not code_list:
        raise PortfolioValidationError("组合中没有基金")
    series_list: list[NavSeries] = []
    for code in code_list:
        if code not in nav_data:
            raise PortfolioValidationError(f"净值数据缺少基金 {code}")
        series = nav_data[code]
        if len(series.dates) < 2:
            raise PortfolioValidationError(f"基金 {code} 的净值数据不足 2 条")
        series_list.append(series)

    common = set(series_list[0].dates)
    for series in series_list[1:]:
        common &= set(series.dates)
    common_dates = sorted(common)
    if len(common_dates) < 2:
        raise PortfolioValidationError("组合内基金没有足够的共同交易日净值数据（至少需要 2 个共同日期）")

    aligned: dict[str, list[float]] = {}
    for series in series_list:
        mapping = dict(zip(series.dates, series.navs))
        aligned[series.code] = [mapping[d] for d in common_dates]
    return common_dates, aligned


def latest_navs(nav_data: dict[str, NavSeries], codes: Iterable[str]) -> dict[str, float]:
    """取每只基金最新一条净值；缺少数据时抛出校验错误。"""
    result: dict[str, float] = {}
    for code in codes:
        if code not in nav_data or not nav_data[code].navs:
            raise PortfolioValidationError(f"净值数据缺少基金 {code}")
        result[code] = nav_data[code].navs[-1]
    return result


def detect_frequency(dates: list[date]) -> tuple[str, int]:
    """根据日期间隔中位数识别数据频率。

    约定：间隔中位数 <= 4 个自然日视为日频（年化因子 252）；
    5~10 个自然日视为周频（年化因子 52）；其余不支持。
    返回 (频率标签, 年化因子)。
    """
    if len(dates) < 2:
        raise PortfolioValidationError("识别频率至少需要 2 个日期")
    gaps = sorted((later - earlier).days for earlier, later in zip(dates, dates[1:]))
    mid = len(gaps) // 2
    median_gap = gaps[mid] if len(gaps) % 2 == 1 else (gaps[mid - 1] + gaps[mid]) / 2.0
    if median_gap <= 4:
        return "daily", 252
    if median_gap <= 10:
        return "weekly", 52
    raise PortfolioValidationError(
        f"无法识别净值频率（日期间隔中位数 {median_gap:g} 天），仅支持日频或周频数据"
    )
