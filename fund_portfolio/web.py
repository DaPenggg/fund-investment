"""本地 Web 仪表盘后端：标准库 HTTP 服务与 JSON/Markdown 接口。"""

from __future__ import annotations

import json
import math
import os
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .analysis import analyze_portfolio
from .data import align_nav_series, load_nav_csv
from .forecast import ForecastError, build_forecast
from .metrics import portfolio_nav_from_returns, returns_from_navs
from .model_portfolios import (
    ModelLibraryError,
    export_model_portfolio,
    filter_models,
    get_model,
    load_model_library,
)
from .models import Fund, NavSeries, Portfolio
from .rebalance import rebalance_portfolio
from .report import build_markdown_report
from .valuation import evaluate_valuation
from .screening import (
    CATEGORIES as SCREEN_CATEGORIES,
    DEFAULT_NAV_PATH as SCREEN_DEFAULT_NAV_PATH,
    DEFAULT_RULES as SCREEN_RULES,
    build_fund_pool,
    run_default_screening,
)
from .evolution_dashboard import build_evolution_summary
from .holdings import evaluate_holdings, load_holdings, resolve_storage_path, save_holdings
from .hithink import (
    build_data_sources,
    load_market_snapshot,
    load_nav_snapshot,
    load_valuation_snapshot,
)
from .templates import render_dashboard_html

DEFAULT_RISK_FREE_RATE = 0.02
DEFAULT_CASH = 0.0
DEFAULT_MODEL_TOTAL_ASSETS = 100000.0


def validate_dashboard_params(risk_free_rate: float, cash: float) -> None:
    """校验仪表盘接口风险利率与现金参数。"""
    if not math.isfinite(risk_free_rate):
        raise ValueError("无风险利率必须是有限数字")
    if risk_free_rate < -1.0 or risk_free_rate > 1.0:
        raise ValueError("无风险利率需在 -100% 到 100% 之间（小数 -1 到 1）")
    if not math.isfinite(cash):
        raise ValueError("可用现金必须是有限数字")
    if cash < 0:
        raise ValueError("可用现金不能为负数")


def parse_dashboard_params(
    params: dict[str, list[str]],
    default_risk_free_rate: float = DEFAULT_RISK_FREE_RATE,
    default_cash: float = DEFAULT_CASH,
) -> tuple[float, float]:
    """解析查询串中的 risk_free_rate 与 cash 参数。"""
    def parse_float(name: str, default: float) -> float:
        values = params.get(name)
        if not values:
            return default
        raw = values[-1].strip()
        if raw == "":
            raise ValueError(f"参数 {name} 不能为空")
        try:
            value = float(raw)
        except ValueError as exc:
            raise ValueError(f"参数 {name} 必须是数字，当前为 {raw!r}") from exc
        if not math.isfinite(value):
            raise ValueError(f"参数 {name} 必须是有限数字")
        return value

    risk_free_rate = parse_float("risk_free_rate", default_risk_free_rate)
    cash = parse_float("cash", default_cash)
    validate_dashboard_params(risk_free_rate, cash)
    return risk_free_rate, cash


def parse_models_filters(
    params: dict[str, list[str]],
) -> tuple[float | None, str | None]:
    """解析 /api/models 的 target / risk 查询参数。"""
    target: float | None = None
    risk: str | None = None
    if "target" in params and params["target"]:
        raw = params["target"][-1].strip()
        if raw == "":
            raise ValueError("参数 target 不能为空")
        try:
            target = float(raw)
        except ValueError as exc:
            raise ValueError(f"参数 target 必须是数字，当前为 {raw!r}") from exc
        if not math.isfinite(target) or target <= 0:
            raise ValueError("参数 target 必须为正数")
    if "risk" in params and params["risk"]:
        risk = params["risk"][-1].strip()
        if risk == "":
            raise ValueError("参数 risk 不能为空")
    return target, risk


def build_models_payload(
    *,
    target: float | None = None,
    risk: str | None = None,
    library: dict[str, Any] | None = None,
) -> dict[str, Any]:
    library_data = library if library is not None else load_model_library()
    models = filter_models(
        library_data, target=target, risk=risk, include_all=True
    )
    return {
        "filters": {"target": target, "risk": risk},
        "count": len(models),
        "models": models,
        "valuation": evaluate_valuation(),
        "disclaimer": library_data.get("disclaimer", ""),
        "placeholder_note": library_data.get("placeholder_note", ""),
    }


def _portfolio_from_model_dict(data: dict[str, Any]) -> Portfolio:
    funds: list[Fund] = []
    for item in data.get("funds", []):
        shares = item.get("shares")
        amount = item.get("amount")
        funds.append(
            Fund(
                code=str(item["code"]),
                name=str(item.get("name", item["code"])),
                category=str(item["category"]),
                target_weight=float(item["target_weight"]),
                shares=float(shares) if shares is not None else None,
                amount=float(amount) if amount is not None else None,
            )
        )
    return Portfolio(
        name=str(data.get("name", "模型组合")),
        funds=funds,
        base_currency=str(data.get("base_currency", "CNY")),
    )


def _model_export_context(
    model_id: str,
    *,
    server_nav_data: dict[str, NavSeries],
    server_portfolio: Portfolio,
    use_pool: bool,
    pool_rule: str,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, NavSeries]]:
    """生成模型组合导出数据，并返回对应可用的 NAV 数据与模型定义。"""
    library = load_model_library()
    model = get_model(model_id, library)
    if use_pool:
        if pool_rule not in SCREEN_RULES:
            raise ValueError(f"未知筛选规则: {pool_rule}（支持 {SCREEN_RULES}）")
        screen_result = run_default_screening(rule=pool_rule)
        pool_data = build_fund_pool(screen_result)
        exported = export_model_portfolio(
            model_id,
            pool_data=pool_data,
            nav_data=None,
            catalog_portfolio=None,
            total_assets=DEFAULT_MODEL_TOTAL_ASSETS,
            library=library,
        )
        dashboard_nav = load_nav_csv(SCREEN_DEFAULT_NAV_PATH)
    else:
        exported = export_model_portfolio(
            model_id,
            nav_data=server_nav_data,
            catalog_portfolio=server_portfolio,
            total_assets=DEFAULT_MODEL_TOTAL_ASSETS,
            library=library,
        )
        dashboard_nav = server_nav_data
    return exported, model, dashboard_nav


def build_dashboard_data(
    portfolio: Portfolio,
    nav_data: dict[str, NavSeries],
    risk_free_rate: float = DEFAULT_RISK_FREE_RATE,
    cash: float = DEFAULT_CASH,
) -> dict[str, Any]:
    """构建仪表盘所需完整数据：分析结果 + 净值曲线 + 再平衡结果。"""
    validate_dashboard_params(risk_free_rate, cash)
    analysis = analyze_portfolio(portfolio, nav_data, risk_free_rate)
    rebalance = rebalance_portfolio(portfolio, nav_data, cash)

    codes = [fund.code for fund in portfolio.funds]
    dates, aligned_navs = align_nav_series(nav_data, codes)
    returns_by_fund = {code: returns_from_navs(aligned_navs[code]) for code in codes}
    weights = {fund.code: fund.target_weight for fund in portfolio.funds}
    portfolio_nav = portfolio_nav_from_returns(returns_by_fund, weights)

    data = dict(analysis)
    data["nav_series"] = {
        "dates": [d.isoformat() for d in dates],
        "portfolio": portfolio_nav,
        "funds": aligned_navs,
    }
    data["rebalance"] = rebalance
    data["query"] = {"risk_free_rate": risk_free_rate, "cash": cash}
    return data


class DashboardHTTPServer(ThreadingHTTPServer):
    """携带组合与净值数据的多线程 HTTP 服务。"""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        portfolio: Portfolio,
        nav_data: dict[str, NavSeries],
        holdings_path: str | Path | None = None,
    ) -> None:
        self.portfolio = portfolio
        self.nav_data = nav_data
        self.holdings_path = holdings_path
        super().__init__(server_address, DashboardRequestHandler)


class DashboardRequestHandler(BaseHTTPRequestHandler):
    """处理仪表盘页面与 API 请求。"""

    server: DashboardHTTPServer
    server_version = "FundPortfolioDashboard/0.2"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # 默认静默，设置环境变量后可输出访问日志
        if os.environ.get("FUND_PORTFOLIO_WEB_LOG"):
            super().log_message(format, *args)

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8")

    def _send_error_json(self, status: int, message: str) -> None:
        self._send_json(status, {"error": message})

    def _query_params(self, query: str) -> dict[str, list[str]]:
        return parse_qs(query, keep_blank_values=True)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
        path = parsed.path
        params = self._query_params(parsed.query)

        try:
            if path in ("/", "/index.html"):
                initial_data = build_dashboard_data(
                    self.server.portfolio, self.server.nav_data
                )
                try:
                    library = load_model_library()
                    initial_data["model_portfolios"] = {
                        "models": library.get("models", []),
                        "disclaimer": library.get("disclaimer", ""),
                        "placeholder_note": library.get("placeholder_note", ""),
                    }
                except (ModelLibraryError, ValueError) as exc:
                    initial_data["model_portfolios"] = {
                        "models": [],
                        "disclaimer": "",
                        "placeholder_note": "",
                        "error": str(exc),
                    }
                try:
                    initial_data["screening"] = run_default_screening(
                        rule="index_strict"
                    )
                except (ValueError, OSError) as exc:
                    initial_data["screening"] = {"error": str(exc)}
                try:
                    initial_data["evolution"] = build_evolution_summary()
                except (ValueError, OSError, KeyError) as exc:
                    initial_data["evolution"] = {"error": str(exc)}
                try:
                    initial_data["valuation"] = evaluate_valuation()
                except ValueError as exc:
                    initial_data["valuation"] = {"error": str(exc)}
                initial_data["hithink_market"] = load_market_snapshot()
                initial_data["hithink_nav"] = load_nav_snapshot()
                initial_data["hithink_valuation"] = load_valuation_snapshot()
                initial_data["data_sources"] = build_data_sources()
                html = render_dashboard_html(
                    initial_data,
                    holdings_path=getattr(self.server, "holdings_path", None),
                )
                self._send_bytes(
                    HTTPStatus.OK, html.encode("utf-8"), "text/html; charset=utf-8"
                )
                return

            if path == "/api/holdings":
                data = load_holdings(getattr(self.server, "holdings_path", None))
                storage_path = resolve_storage_path(getattr(self.server, "holdings_path", None))
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "transactions": data.get("transactions", []),
                        "storage": {
                            "mode": "local_file",
                            "path": str(storage_path),
                            "env_var": "FUND_INVESTMENT_HOLDINGS_FILE",
                            "privacy": "仅保存在本机私有文件，不上传 GitHub Pages 或 public 仓库",
                        },
                        "disclaimer": "个人持仓仅本机私有保存；再平衡建议为算术/规则展示，不构成投资建议，系统不会自动交易。",
                    },
                )
                return

            if path == "/api/quality":
                from .integration_sections import load_quality_report

                report = load_quality_report()
                self._send_json(HTTPStatus.OK, report)
                return

            if path == "/api/weekly-review":
                from .refresh_jobs import build_weekly_review

                model_id = params.get("model_id", ["10a"])[-1].strip() or "10a"
                holdings_path = getattr(self.server, "holdings_path", None)
                kwargs: dict[str, Any] = {"model_id": model_id}
                if holdings_path is not None:
                    kwargs["holdings_path"] = holdings_path
                review = build_weekly_review(**kwargs)
                self._send_json(HTTPStatus.OK, review)
                return

            if path == "/api/rebalance-rules":
                from .rebalance_rules import backtest_rebalance_rules, evaluate_rebalance_rules

                model_id = params.get("model_id", ["10a"])[-1].strip() or "10a"
                new_cash_raw = params.get("new_cash", ["0"])[-1].strip() or "0"
                try:
                    new_cash = float(new_cash_raw)
                except ValueError as exc:
                    raise ValueError(f"参数 new_cash 必须是数字，当前为 {new_cash_raw!r}") from exc
                if not math.isfinite(new_cash) or new_cash < 0:
                    raise ValueError("参数 new_cash 必须是非负有限数字")
                last_rebalance_date = params.get("last_rebalance_date", [""])[-1].strip() or None
                include_backtest = params.get("backtest", ["1"])[-1].strip().lower() not in ("0", "false", "no")
                holdings_path = getattr(self.server, "holdings_path", None)
                try:
                    loaded = load_holdings(holdings_path)
                    transactions = [t for t in (loaded.get("transactions") or []) if isinstance(t, dict)]
                except ValueError as exc:
                    raise ValueError(str(exc)) from exc
                evaluation = evaluate_holdings(transactions, model_id=model_id)
                payload = evaluate_rebalance_rules(
                    evaluation,
                    new_cash=new_cash,
                    last_rebalance_date=last_rebalance_date,
                )
                payload["holdings_status"] = {
                    "position_count": len(evaluation.get("positions") or []),
                    "transaction_count": len(transactions),
                    "has_holdings": bool(evaluation.get("positions")),
                }
                if include_backtest:
                    try:
                        payload["backtest"] = backtest_rebalance_rules(model_id)
                    except ValueError as exc:
                        payload["backtest_error"] = str(exc)
                self._send_json(HTTPStatus.OK, payload)
                return

            if path == "/api/dashboard":
                risk_free_rate, cash = parse_dashboard_params(params)
                model_id = params.get("model_id", [""])[-1].strip()
                if model_id:
                    use_pool_raw = params.get(
                        "use_pool", params.get("pool", ["0"])
                    )[-1].strip().lower()
                    use_pool = use_pool_raw in ("1", "true", "yes", "pool", "use")
                    pool_rule = params.get("pool_rule", ["index_strict"])[-1].strip()
                    try:
                        exported, model, dashboard_nav = _model_export_context(
                            model_id,
                            server_nav_data=self.server.nav_data,
                            server_portfolio=self.server.portfolio,
                            use_pool=use_pool,
                            pool_rule=pool_rule,
                        )
                    except ModelLibraryError as exc:
                        self._send_error_json(HTTPStatus.NOT_FOUND, str(exc))
                        return
                    model_portfolio = _portfolio_from_model_dict(exported)
                    data = build_dashboard_data(
                        model_portfolio,
                        dashboard_nav,
                        risk_free_rate,
                        cash,
                    )
                    data["model"] = {
                        "id": model["id"],
                        "name": model["name"],
                        "target_annual_return": model["target_annual_return"],
                        "risk_level": model["risk_level"],
                        "used_pool": use_pool,
                        "conditional_display": list(model.get("conditional_display") or []),
                        "valuation_conditions": list(model.get("valuation_conditions") or []),
                        "effective_index_category_weights": dict(model.get("effective_index_category_weights") or {}),
                        "effective_sub_allocation": dict(model.get("effective_sub_allocation") or {}),
                        "exported_portfolio": exported,
                    }
                else:
                    data = build_dashboard_data(
                        self.server.portfolio,
                        self.server.nav_data,
                        risk_free_rate,
                        cash,
                    )
                self._send_json(HTTPStatus.OK, data)
                return

            if path == "/api/evolution":
                root_param = params.get("root", [""])[-1].strip() or None
                payload = build_evolution_summary(root_param)
                self._send_json(HTTPStatus.OK, payload)
                return

            if path == "/api/valuation":
                self._send_json(HTTPStatus.OK, evaluate_valuation())
                return

            if path == "/api/hithink":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "provider": "hithink-finance-fund",
                        "providers": [
                            "hithink-finance-fund",
                            "hithink-finance-a-share",
                            "hithink-finance-meta",
                        ],
                        "market": load_market_snapshot(),
                        "nav": load_nav_snapshot(),
                        "valuation": load_valuation_snapshot(),
                        "data_sources": build_data_sources(),
                    },
                )
                return

            if path == "/api/models":
                target, risk = parse_models_filters(params)
                payload = build_models_payload(target=target, risk=risk)
                self._send_json(HTTPStatus.OK, payload)
                return

            if path == "/api/forecast":
                model_id = params.get("model", ["10c"])[-1].strip() or "10c"
                years_raw = params.get("years", ["1,3,5,10"])[-1].strip()
                if not years_raw:
                    raise ValueError("参数 years 不能为空")
                years: list[int] = []
                for part in years_raw.replace("，", ",").split(","):
                    text = part.strip()
                    if not text:
                        continue
                    try:
                        years.append(int(text))
                    except ValueError as exc:
                        raise ValueError(
                            f"参数 years 必须是正整数或逗号分隔的正整数，当前为 {years_raw!r}"
                        ) from exc
                if not years:
                    raise ValueError("参数 years 至少需要一个正整数")
                targets = None
                if "target" in params and params["target"] and params["target"][-1].strip():
                    raw_target = params["target"][-1].strip().rstrip("%")
                    try:
                        target_value = float(raw_target)
                    except ValueError as exc:
                        raise ValueError(f"参数 target 必须是数字，当前为 {raw_target!r}") from exc
                    if not math.isfinite(target_value) or target_value <= 0:
                        raise ValueError("参数 target 必须为正数")
                    if target_value > 1.0:
                        target_value = target_value / 100.0
                    targets = [target_value]
                runs = 2000
                if "runs" in params and params["runs"][-1].strip():
                    try:
                        runs = int(params["runs"][-1].strip())
                    except ValueError as exc:
                        raise ValueError("参数 runs 必须是正整数") from exc
                seed = 42
                if "seed" in params and params["seed"][-1].strip():
                    try:
                        seed = int(params["seed"][-1].strip())
                    except ValueError as exc:
                        raise ValueError("参数 seed 必须是整数") from exc
                historical = True
                if "historical" in params and params["historical"][-1].strip().lower() in (
                    "0",
                    "false",
                    "no",
                ):
                    historical = False
                try:
                    valuation_mode = None
                    if "valuation_mode" in params and params["valuation_mode"][-1].strip():
                        valuation_mode = params["valuation_mode"][-1].strip()
                    result = build_forecast(
                        model_id=model_id,
                        years=years,
                        runs=runs,
                        seed=seed,
                        targets=targets,
                        historical=historical,
                        valuation_mode=valuation_mode,
                    )
                except ModelLibraryError as exc:
                    self._send_error_json(HTTPStatus.NOT_FOUND, str(exc))
                    return
                except ForecastError as exc:
                    raise ValueError(str(exc)) from exc
                self._send_json(HTTPStatus.OK, result)
                return

            if path == "/api/screen":
                category = params.get("category", [""])[-1].strip() or None
                if category is not None and category not in SCREEN_CATEGORIES:
                    raise ValueError(
                        f"未知基金类别: {category}（支持 {SCREEN_CATEGORIES}）"
                    )
                rule = params.get("rule", ["index_strict"])[-1].strip()
                if rule not in SCREEN_RULES:
                    raise ValueError(f"未知筛选规则: {rule}（支持 {SCREEN_RULES}）")
                result = run_default_screening(category=category, rule=rule)
                self._send_json(HTTPStatus.OK, result)
                return

            if path == "/api/models/export":
                model_id = params.get("id", [""])[-1].strip()
                if not model_id:
                    raise ValueError("缺少参数 id（模型组合 id，如 6a）")
                use_pool_raw = params.get("pool", ["0"])[-1].strip().lower()
                use_pool = use_pool_raw in ("1", "true", "yes", "pool", "use")
                pool_rule = params.get("pool_rule", ["index_strict"])[-1].strip()
                try:
                    exported, model, dashboard_nav = _model_export_context(
                        model_id,
                        server_nav_data=self.server.nav_data,
                        server_portfolio=self.server.portfolio,
                        use_pool=use_pool,
                        pool_rule=pool_rule,
                    )
                except ModelLibraryError as exc:
                    self._send_error_json(HTTPStatus.NOT_FOUND, str(exc))
                    return
                fmt = params.get("format", ["portfolio"])[-1].strip().lower()
                dashboard_flag = params.get("dashboard", ["0"])[-1].strip().lower()
                if fmt == "dashboard" or dashboard_flag in ("1", "true", "yes"):
                    risk_free_rate, cash = parse_dashboard_params(params)
                    model_portfolio = _portfolio_from_model_dict(exported)
                    dashboard = build_dashboard_data(
                        model_portfolio,
                        dashboard_nav,
                        risk_free_rate,
                        cash,
                    )
                    dashboard["model"] = {
                        "id": model["id"],
                        "name": model["name"],
                        "target_annual_return": model["target_annual_return"],
                        "risk_level": model["risk_level"],
                        "used_pool": use_pool,
                        "conditional_display": list(model.get("conditional_display") or []),
                        "valuation_conditions": list(model.get("valuation_conditions") or []),
                        "effective_index_category_weights": dict(model.get("effective_index_category_weights") or {}),
                        "effective_sub_allocation": dict(model.get("effective_sub_allocation") or {}),
                        "exported_portfolio": exported,
                    }
                    self._send_json(HTTPStatus.OK, dashboard)
                else:
                    self._send_json(HTTPStatus.OK, exported)
                return

            if path == "/api/report":
                risk_free_rate, cash = parse_dashboard_params(params)
                markdown = build_markdown_report(
                    self.server.portfolio,
                    self.server.nav_data,
                    risk_free_rate,
                    cash,
                )
                download_raw = params.get("download", ["0"])[-1].strip().lower()
                headers: dict[str, str] = {}
                if download_raw in ("1", "true", "yes", "download"):
                    headers["Content-Disposition"] = (
                        'attachment; filename="fund_portfolio_report.md"'
                    )
                self._send_bytes(
                    HTTPStatus.OK,
                    markdown.encode("utf-8"),
                    "text/markdown; charset=utf-8",
                    headers,
                )
                return

            if path == "/favicon.ico":
                self._send_bytes(HTTPStatus.NO_CONTENT, b"", "image/x-icon")
                return

            self._send_error_json(HTTPStatus.NOT_FOUND, "未找到请求的资源")
        except Exception as exc:  # noqa: BLE001
            # 参数及数据校验错误返回 400，其余返回 500；均为 JSON
            if isinstance(exc, ValueError):
                self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            else:
                self._send_error_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR, f"服务器内部错误: {exc}"
                )

    def do_PUT(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
        if parsed.path != "/api/holdings":
            self._send_bytes(
                HTTPStatus.METHOD_NOT_ALLOWED,
                json.dumps({"error": "仅 /api/holdings 支持 PUT"}, ensure_ascii=False).encode("utf-8"),
                "application/json; charset=utf-8",
                {"Allow": "GET"},
            )
            return
        try:
            raw_length = self.headers.get("Content-Length") or "0"
            try:
                length = int(raw_length)
            except ValueError as exc:
                raise ValueError("Content-Length 非法") from exc
            if length <= 0:
                raise ValueError("请求体为空")
            if length > 2_000_000:
                raise ValueError("请求体过大（上限 2MB）")
            raw = self.rfile.read(length).decode("utf-8")
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError(f"JSON 解析失败: {exc}") from exc
            if isinstance(payload, list):
                transactions = payload
            elif isinstance(payload, dict) and isinstance(payload.get("transactions"), list):
                transactions = payload["transactions"]
            else:
                raise ValueError("请求体需要是交易列表或包含 transactions 数组的对象")
            saved = save_holdings(transactions, getattr(self.server, "holdings_path", None))
            storage_path = resolve_storage_path(getattr(self.server, "holdings_path", None))
            self._send_json(
                HTTPStatus.OK,
                {
                    "transactions": saved,
                    "storage": {
                        "mode": "local_file",
                        "path": str(storage_path),
                        "env_var": "FUND_INVESTMENT_HOLDINGS_FILE",
                    },
                },
            )
        except ValueError as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
        except Exception as exc:  # noqa: BLE001
            self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, f"服务器内部错误: {exc}")

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlsplit(self.path)
        if parsed.path != "/api/import-preview":
            self._send_bytes(
                HTTPStatus.METHOD_NOT_ALLOWED,
                json.dumps({"error": "仅支持 GET 请求"}, ensure_ascii=False).encode("utf-8"),
                "application/json; charset=utf-8",
                {"Allow": "GET"},
            )
            return
        try:
            from .statement_import import preview_statement_import

            raw_length = self.headers.get("Content-Length") or "0"
            try:
                length = int(raw_length)
            except ValueError as exc:
                raise ValueError("Content-Length 非法") from exc
            if length <= 0:
                raise ValueError("请求体为空")
            if length > 2_000_000:
                raise ValueError("请求体过大（上限 2MB）")
            raw = self.rfile.read(length).decode("utf-8")
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError(f"JSON 解析失败: {exc}") from exc
            if not isinstance(payload, dict):
                raise ValueError("请求体需要是 JSON 对象")
            text = payload.get("text")
            if not isinstance(text, str) or not text.strip():
                raise ValueError("缺少非空参数 text（对账单文本）")
            source = payload.get("source") or None
            if source == "auto":
                source = None
            encoding_hint = payload.get("encoding_hint") or None
            existing = payload.get("existing_transactions")
            if existing is not None and not isinstance(existing, list):
                raise ValueError("existing_transactions 必须是数组")
            replace = bool(payload.get("replace"))
            preview = preview_statement_import(
                text,
                existing_transactions=existing,
                source=source,
                encoding_hint=encoding_hint,
                as_of=payload.get("as_of") or None,
                date=payload.get("date") or None,
                replace=replace,
            )
            parsed_part = preview.get("parsed") if isinstance(preview.get("parsed"), dict) else {}
            sanitized_tx = []
            for tx in parsed_part.get("transactions") or []:
                if isinstance(tx, dict):
                    sanitized_tx.append({k: v for k, v in tx.items() if k != "raw"})
            response = {
                "source": parsed_part.get("source"),
                "encoding": parsed_part.get("encoding"),
                "detected_columns": parsed_part.get("detected_columns"),
                "warnings": parsed_part.get("warnings") or [],
                "skipped_count": parsed_part.get("skipped_count", 0),
                "transactions": sanitized_tx,
                "net_positions": preview.get("net_positions"),
                "holdings_transactions": preview.get("holdings_transactions"),
                "duplicates": preview.get("duplicates") or [],
                "merged_transactions": preview.get("merged_transactions") or [],
                "replace": bool(preview.get("replace")),
                "privacy": preview.get("privacy"),
            }
            self._send_json(HTTPStatus.OK, response)
        except ValueError as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
        except Exception as exc:  # noqa: BLE001
            self._send_error_json(HTTPStatus.INTERNAL_SERVER_ERROR, f"服务器内部错误: {exc}")


def create_dashboard_server(
    portfolio: Portfolio,
    nav_data: dict[str, NavSeries],
    host: str = "127.0.0.1",
    port: int = 8765,
    *,
    holdings_path: str | Path | None = None,
) -> DashboardHTTPServer:
    """创建仪表盘 HTTP 服务（调用方负责 serve_forever / shutdown / server_close）。"""
    return DashboardHTTPServer((host, port), portfolio, nav_data, holdings_path=holdings_path)


def serve_dashboard(
    portfolio: Portfolio,
    nav_data: dict[str, NavSeries],
    host: str = "127.0.0.1",
    port: int = 8765,
) -> None:
    """阻塞启动仪表盘服务，直到 Ctrl+C 中断。"""
    server = create_dashboard_server(portfolio, nav_data, host, port)
    bound_host, bound_port = server.server_address[:2]
    display_host = host
    if host in ("0.0.0.0", ""):
        display_host = "127.0.0.1"
    elif host == "::":
        display_host = "[::1]"
    print(
        f"基金组合仪表盘已启动: http://{display_host}:{bound_port} "
        f"(绑定 {bound_host}:{bound_port})",
        flush=True,
    )
    print("按 Ctrl+C 停止服务", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    print("服务已停止", flush=True)
