#!/usr/bin/env python3
"""A股实时证据与条件情景分析（非自动交易指令）。"""
import argparse
from datetime import datetime, timezone
import json

import ashare_core as ac


SCHEMA_VERSION = "1.0"
LADDER = (("60分", 60), ("日", 101), ("周", 102), ("月", 103))


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("code", nargs="?", default="600519", help="A股代码，默认 600519")
    parser.add_argument("--profile", choices=sorted(ac.PROFILES), default="balanced",
                        help="确认、相对风险和最低信号强度档位")
    return parser.parse_args()


def fmt_price(value):
    return "—" if value is None or value <= 0 else f"{value:.2f}"


def fmt_money(value):
    return "—" if value is None else f"{value / 1e8:+.2f}亿"


def direction_text(direction):
    return "↑多" if direction == 1 else "↓空" if direction == -1 else "→震荡" if direction == 0 else "—"


def drivers(rows, positive, limit=2):
    pool = [row for row in rows if (row[3] > 0) == positive and row[3] != 0]
    pool.sort(key=lambda row: -abs(row[3]))
    return pool[:limit]


def level_or(default_name, default_value, levels, index=0):
    return levels[index] if len(levels) > index else (default_name, default_value)


def rr_value(reward, risk):
    return reward / risk if risk and risk > 0 else None


def rr_text(value):
    return "—" if value is None else f"1:{value:.1f}"


def market_for(code):
    sid, normalized = ac.secid(code)
    if normalized.startswith(("4", "8", "920")):
        return "BJ"
    return "SH" if sid.startswith("1.") else "SZ"


def emit_json(payload):
    print("\n----- JSON -----")
    print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))


def base_payload(args, profile, errors, realtime=None):
    _, normalized = ac.secid(args.code)
    instrument = {
        "code": (realtime or {}).get("code") or normalized,
        "name": (realtime or {}).get("name"),
        "market": market_for(args.code),
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "asset_class": "china_a_share",
        "instrument": instrument,
        "as_of": datetime.now(timezone.utc).isoformat(),
        "profile": profile,
        "profile_name": profile["name"],
        "can_form_direction": False,
        "can_size": False,
        "reference_levels": {},
        "candidates": [],
        "realtime": realtime,
        "tech": None,
        "fflow_today": None,
        "mtf": [],
        "resonance": None,
        "data_quality": {
            "status": "NO_TRADE",
            "status_label": "核心数据不可用",
            "expected_timeframes": [label for label, _ in LADDER],
            "available_timeframes": [],
            "missing_timeframes": [label for label, _ in LADDER],
            "unclosed_timeframes": [],
            "core_missing": [],
            "optional_missing": [],
            "trade_ready": False,
        },
        "no_trade": True,
        "no_trade_reasons": [],
        "bias_score": None,
        "bias": None,
        "errors": errors,
    }


def candidate(identifier, name, side, trigger, entry, stop, targets, profile):
    prices = [entry, stop, *targets]
    if any(ac.num(value) is None or value <= 0 for value in prices):
        return None
    reward = abs(targets[-1] - entry) if targets else None
    risk = abs(entry - stop) if stop is not None else None
    return {
        "id": identifier,
        "name": name,
        "side": side,
        "trigger": trigger,
        "entry": entry,
        "stop": stop,
        "targets": targets,
        "rr_structural": rr_value(reward, risk),
        "confirmed_closes": profile["confirmed_closes"],
        "profile_risk_fraction": profile["risk_fraction"],
        "disclaimer": "条件情景；不是交易指令、仓位建议或成交保证。",
    }


def main():
    args = parse_args()
    profile = ac.profile_config(args.profile)
    errors = []

    realtime = ac.realtime(args.code, errors)
    raw_daily = ac.kline(args.code, 101, 120, errors)
    if raw_daily and "last_bar_closed" not in raw_daily:
        raw_daily = ac.annotate_kline(raw_daily, 101)
    daily = ac.closed_kline(raw_daily)
    tech = ac.build_tech(daily)
    flow = ac.fflow(args.code, 6, errors)
    flow_today = None
    flow_date_aligned = False
    lhb = ac.lhb(args.code, errors)

    out = base_payload(args, profile, errors, realtime)
    core_missing = []
    if not realtime or realtime.get("price") is None:
        core_missing.append("实时行情")
    if not tech:
        core_missing.append("有效已收盘日线技术数据")
    if core_missing:
        out["data_quality"]["core_missing"] = core_missing
        out["no_trade_reasons"] = ["核心数据缺失：" + "、".join(core_missing)]
        out["fflow_today"] = flow[-1] if flow else None
        print("！！数据获取失败（不要编造）：" + "；".join(core_missing))
        if errors:
            print("数据源错误：" + "; ".join(errors))
        emit_json(out)
        return 1

    recent_dates = {str(date)[:10] for date in daily["date"][-20:]}
    daily_last_date = str(daily["date"][-1])[:10]
    if flow:
        flow_date_aligned = str(flow[-1].get("date") or "")[:10] == daily_last_date
        flow_today = flow[-1].get("main") if flow_date_aligned else None
    lhb_today = bool(lhb and lhb.get("on_list") and
                     lhb.get("date", "")[:10] == str(daily["date"][-1])[:10])
    lhb_recent = bool(lhb and lhb.get("on_list") and lhb.get("date", "")[:10] in recent_dates)

    mtf = []
    for label, klt in LADDER:
        raw = raw_daily if klt == 101 else ac.kline(args.code, klt, 60, errors)
        if raw and "last_bar_closed" not in raw:
            raw = ac.annotate_kline(raw, klt)
        series = ac.closed_kline(raw)
        item = {
            "tf": label,
            "dir": None,
            "rsi": None,
            "close": None,
            "closed": False,
            "time": None,
            "source": (raw or {}).get("source"),
            "raw_last_bar_time": (raw or {}).get("last_bar_time"),
            "raw_last_bar_closed": (raw or {}).get("last_bar_closed"),
        }
        closes = (series or {}).get("close", [])
        if len(closes) >= 20:
            ma5, ma20 = ac.ma(closes, 5), ac.ma(closes, 20)
            rsi_value = ac.rsi(closes)
            if ma5 is not None and ma20 is not None and rsi_value is not None:
                item.update({
                    "dir": 1 if closes[-1] > ma5 > ma20 else -1 if closes[-1] < ma5 < ma20 else 0,
                    "rsi": rsi_value,
                    "close": closes[-1],
                    "closed": True,
                    "time": series.get("last_bar_time"),
                })
        mtf.append(item)

    mtf_state = ac.summarize_mtf(mtf)
    quality = mtf_state["data_quality"]
    optional_missing = list(quality["optional_missing"])
    if not flow:
        optional_missing.append("资金流")
    elif not flow_date_aligned:
        optional_missing.append(
            f"资金流日期未对齐（日线{daily_last_date}，资金流{str(flow[-1].get('date') or '未知')[:10]}）"
        )
    if lhb is None:
        optional_missing.append("龙虎榜")
    quality["optional_missing"] = optional_missing
    if quality["status"] == "READY" and optional_missing:
        quality["status"] = "CAUTION"
        quality["status_label"] = "辅助数据缺失"

    no_trade = mtf_state["no_trade"]
    no_trade_reasons = mtf_state["no_trade_reasons"]
    rows, total, bias = ac.signal_rows(
        realtime, tech, flow_today, flow if flow_date_aligned else None, lhb, lhb_today
    )
    p = realtime["price"]
    g = ac._fmt
    amp = ((realtime["high"] - realtime["low"]) / realtime["prevclose"] * 100
           if realtime.get("prevclose") and realtime.get("high") is not None and realtime.get("low") is not None
           else None)

    ma5, ma10, ma20, ma60 = (tech.get("ma5"), tech.get("ma10"), tech.get("ma20"), tech.get("ma60"))
    sh20, sl20 = tech.get("swing_high_20"), tech.get("swing_low_20")
    sh60, sl60 = tech.get("swing_high_60"), tech.get("swing_low_60")
    atr_value = tech.get("atr14")
    unit_basis = atr_value if atr_value is not None else p * 0.02
    unit = max(1.2 * unit_basis, p * 0.001)
    raw_levels = [("MA5", ma5), ("MA10", ma10), ("MA20", ma20), ("MA60", ma60),
                  ("近20高", sh20), ("近20低", sl20), ("前高", sh60), ("前低", sl60)]
    raw_levels = [(name, value) for name, value in raw_levels if value is not None]
    above = sorted([(name, value) for name, value in raw_levels if value > p * 1.002], key=lambda item: item[1])
    below = sorted([(name, value) for name, value in raw_levels if value < p * 0.998], key=lambda item: -item[1])
    res1_name, res1 = level_or("ATR上沿", p + unit, above)
    res2_name, res2 = level_or("ATR延伸", res1 + max(unit * 2, p * 0.01), above, 1)
    sup1_name, sup1 = level_or("ATR下沿", p - unit, below)
    sup2_name, sup2 = level_or("ATR延伸", sup1 - max(unit * 2, p * 0.01), below, 1)
    breakout_target = res1 + max(res2 - res1, 2 * unit)
    ma20_state = "上方" if ma20 is not None and p >= ma20 else "下方" if ma20 is not None else "未知"
    reference_levels = {
        "price": p,
        "resistance": [{"name": res1_name, "value": res1}, {"name": res2_name, "value": res2}],
        "support": [{"name": sup1_name, "value": sup1}, {"name": sup2_name, "value": sup2}],
        "ma20": ma20,
        "atr14": atr_value,
        "distance_unit": unit,
        "distance_source": "ATR14" if atr_value is not None else "现价2%降级估算",
        "daily_bar_time": daily.get("last_bar_time"),
    }

    candidates = []
    score_passes = abs(total) >= profile["min_signal_score"]
    if not no_trade and score_passes:
        count = profile["confirmed_closes"]
        proposed = [
            candidate("pullback_long", "回踩观察", "long",
                      f"{count}根日线收盘确认{fmt_price(sup1)}({sup1_name})企稳且量能不过热",
                      sup1, sup1 - unit, [res1, res2], profile),
            candidate("breakout_long", "突破观察", "long",
                      f"{count}根日线收盘站上{fmt_price(res1)}({res1_name})并确认量能",
                      res1, res1 - unit, [breakout_target], profile),
        ]
        candidates.extend(item for item in proposed if item is not None)
        if ma20 is not None and p < ma20 * 0.998:
            rejection = candidate(
                "rejection_short_watch", "反弹受压观察", "short_observation",
                f"{count}根日线确认反弹至{fmt_price(ma20)}(MA20)受压；仅适用于具备合规融券条件的使用者",
                ma20, ma20 + unit, [sup1], profile,
            )
            if rejection is not None:
                candidates.append(rejection)

    print(f"===== {realtime['name']}({realtime['code']}) · A股 · DATA CONTEXT · STRUCTURED EVIDENCE =====")
    print(f"现价 {fmt_price(p)} | 涨跌 {g(realtime['chg_pct'])}% | 振幅 {g(amp)}% | "
          f"换手 {g(realtime['turnover'])}% | 量比 {g(realtime['vol_ratio'])}")
    print(f"\n**数据质量：{quality['status']}（{quality['status_label']}）**")
    if quality["core_missing"]:
        print("核心缺失：" + "、".join(quality["core_missing"]))
    if quality["optional_missing"]:
        print("辅助/盘中提示：" + "；".join(quality["optional_missing"]))
    if no_trade:
        print("**NO_TRADE：是** — " + "；".join(no_trade_reasons))
        print("机械方向与可执行候选已停用；下方仅展示可核对事实和参考位。")
    else:
        print("**NO_TRADE：否** — 可形成条件情景，但仍由模型/使用者结合上下文选择或放弃。")

    print(f"\n**多周期状态：{mtf_state['resonance']}**")
    print("| 周期 | 方向 | RSI | 分析K时间 | closed | 当前原始K时间/状态 | 来源 |")
    print("|---|---|---:|---|---|---|---|")
    for item in mtf:
        raw_state = "closed" if item["raw_last_bar_closed"] else "forming" if item["raw_last_bar_closed"] is False else "unknown"
        print(f"| {item['tf']} | {direction_text(item['dir'])} | {g(item['rsi'], 0)} | {item['time'] or '—'} | "
              f"{str(item['closed']).lower()} | {item['raw_last_bar_time'] or '—'}/{raw_state} | {item['source'] or '—'} |")

    if no_trade:
        print("\n**观察分数：停用（核心数据闸门优先）**")
        print("| 指标 | 数值 | 可用事实 |")
        print("|---|---|---|")
        for name, value, description, _score in rows:
            print(f"| {name} | {value} | {description} |")
    else:
        print(f"\n**观察分数 {total} → 基调:{bias}**（启发式标签，非预测概率或交易命令）")
        print("| 指标 | 数值 | 解读 | 倾向 |")
        print("|---|---|---|---|")
        for name, value, description, score in rows:
            print(f"| {name} | {value} | {description} | {ac.bias_emoji(score)} |")

    if flow:
        today_flow = flow[-1]
        print(f"\n**资金流（最近可得·源{today_flow.get('source', '?')}）** 超大单 {fmt_money(today_flow['xbig'])} ｜ "
              f"大单 {fmt_money(today_flow['big'])} ｜ 中单 {fmt_money(today_flow['mid'])} ｜ "
              f"小单 {fmt_money(today_flow['small'])} → 净流入 {fmt_money(today_flow['main'])}")
    if lhb_recent:
        lhb_tag = "最近交易日上榜" if lhb_today else f"近期上榜({lhb['date']})"
        print(f"**龙虎榜·{lhb_tag}** {lhb.get('reason', '')} ｜ {lhb.get('detail', '')} ｜ "
              f"净额 {fmt_money(lhb.get('net_amt'))}（不据此确认投资者身份）")

    print(f"\n**参考位（不是触发）** 压力 {fmt_price(res1)}({res1_name})/{fmt_price(res2)}({res2_name}) ｜ "
          f"现价 {fmt_price(p)}·MA20{ma20_state} ｜ 支撑 {fmt_price(sup1)}({sup1_name})/{fmt_price(sup2)}({sup2_name})")
    print(f"**档案：{profile['label']}（{profile['name']}）** {profile['confirmed_closes']}根收盘确认 ｜ "
          f"相对用户风险上限 {profile['risk_fraction']:.0%} ｜ 最低信号强度 {profile['min_signal_score']}")

    if no_trade:
        print("\n**候选情景：已由 NO_TRADE 硬闸门停用。**")
    elif not score_passes:
        print(f"\n**候选情景：当前 |score|={abs(total):.2f} 未达到档位门槛 "
              f"{profile['min_signal_score']:.2f}；保留参考位，留给模型结合基本面/持仓期限继续判断。**")
    else:
        print("\n**候选情景（条件分支，不预设唯一选择）**")
        print("| 情景 | 方向 | 收盘确认条件 | 参考进场 | 失效位 | 目标 | 结构R:R |")
        print("|---|---|---|---:|---:|---|---:|")
        for item in candidates:
            targets = "→".join(fmt_price(value) for value in item["targets"])
            print(f"| {item['name']} | {item['side']} | {item['trigger']} | {fmt_price(item['entry'])} | "
                  f"{fmt_price(item['stop'])} | {targets} | {rr_text(item['rr_structural'])} |")

    if not no_trade:
        bull, bear = drivers(rows, True), drivers(rows, False)
        print("\n**决策上下文（由模型/使用者权衡，不是唯一结论）**")
        print("- 多方线索：" + ("；".join(f"{name}({desc})" for name, _, desc, _ in bull) if bull else "暂无"))
        print("- 风险线索：" + ("；".join(f"{name}({desc})" for name, _, desc, _ in bear) if bear else "暂无"))
    print("- A股 T+1、涨跌停和流动性可能使止损或候选价无法成交；profile 不代表胜率。")
    print("⚠️ 技术分析快照，非投资建议。参考位与 R:R 未含滑点、跳空或成交保证。")
    if errors:
        print("\n**数据源错误/回退**")
        for error in errors:
            print("-", error)

    out.update({
        "instrument": {"code": realtime["code"], "name": realtime["name"], "market": market_for(args.code)},
        "can_form_direction": not no_trade,
        "can_size": bool(candidates),
        "reference_levels": {
            **reference_levels,
            "resistance": [item for item in reference_levels["resistance"] if item["value"] > 0],
            "support": [item for item in reference_levels["support"] if item["value"] > 0],
        },
        "candidates": candidates,
        "realtime": realtime,
        "tech": tech,
        "fflow_today": flow[-1] if flow else None,
        "mtf": mtf,
        "resonance": mtf_state["resonance"],
        "data_quality": quality,
        "no_trade": no_trade,
        "no_trade_reasons": no_trade_reasons,
        "bias_score": None if no_trade else total,
        "bias": None if no_trade else bias,
        "errors": errors,
    })
    emit_json(out)
    return 0


if __name__ == "__main__":
    exit_code = main()
    if exit_code:
        raise SystemExit(exit_code)
