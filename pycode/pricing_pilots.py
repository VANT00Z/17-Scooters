"""Replay two independent pricing rules and validate a one-hour availability forecast."""

import argparse
import json
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from math import ceil, floor

import numpy as np
import pandas as pd

from return_bonus import (
    BONUS_TIERS, CENT, HISTORY_CUTOFF, PICKUP_ZONES, RETURN_ZONES, STOCK_PATH, ZoneStock, quote_fare,
)


BASE_GROUPS = ("historical", "control")
FEATURES = ["zone_id", "clock_hour", "weekend"]
RISK_MINUTES = 15
FIXED_BONUS = 10
SURCHARGE = 5
EXAMPLE_FARE = Decimal("200.00")


def load_history():
    data = pd.read_csv(STOCK_PATH, parse_dates=["hour"]).rename(
        columns={"available_scooters_start": "ready"},
    )
    dates = data.hour.dt.normalize()
    groups = data.groupby(dates).experiment_group
    if data.duplicated(["zone_id", "hour"]).any() or groups.nunique().gt(1).any():
        raise ValueError("Нужны уникальные пары «зона–час» и согласованные тарифные метки.")
    data["group"] = dates.map(groups.first())
    return data


def at_hour(data, times):
    return data.assign(clock_hour=times.dt.hour, weekend=times.dt.day_of_week.ge(5))


def next_hour_snapshots(data):
    current = data.assign(arrival=data.hour + pd.Timedelta(hours=1))
    future = data[["zone_id", "hour", "ready", "requests", "empty_minutes", "group"]].rename(columns={
        "hour": "arrival", "ready": "actual_ready", "requests": "actual_requests",
        "empty_minutes": "actual_empty_minutes", "group": "arrival_group",
    })
    return current.merge(future, on=["zone_id", "arrival"], validate="one_to_one")


def inventory_band(ready):
    return ready.floordiv(4).clip(upper=4)


def fit_availability(earlier):
    current_hour = at_hour(earlier, earlier.hour)
    demand = current_hour.groupby(FEATURES).requests.mean().rename("expected_requests")
    pairs = next_hour_snapshots(earlier).dropna(subset=["ready", "actual_ready", "actual_empty_minutes"])
    pairs = at_hour(pairs, pairs.arrival).assign(
        change=lambda p: p.actual_ready - p.ready,
        risky=lambda p: p.actual_empty_minutes.ge(RISK_MINUTES),
        band=lambda p: inventory_band(p.ready),
    )
    profile = pairs.groupby(FEATURES).agg(
        usual_change=("change", "median"), usual_risk=("risky", "mean"),
    ).join(demand)
    risk_counts = pairs.groupby([*FEATURES, "band"]).risky.agg(risky_hours="sum", observed_hours="size")
    return profile, risk_counts, demand


def forecast_availability(snapshots, profile, risk_counts, demand):
    result = snapshots.assign(arrival=snapshots.hour + pd.Timedelta(hours=1))
    result["expected_now"] = at_hour(result, result.hour).join(demand, on=FEATURES).expected_requests
    result = at_hour(result, result.arrival).assign(band=inventory_band(result.ready))
    result = result.join(profile, on=FEATURES).join(risk_counts, on=[*FEATURES, "band"])
    result["forecast_ready"] = (result.ready + result.usual_change).clip(lower=0)
    # Four observations' weight on the calendar baseline reduces noise in sparse stock buckets.
    result["risk"] = (
        (result.risky_hours.fillna(0) + 4 * result.usual_risk)
        / (result.observed_hours.fillna(0) + 4)
    ).where(result.ready.notna())
    return result


def evaluate_forecast(prediction, actual):
    truth = actual[["zone_id", "hour", "ready", "empty_minutes"]].rename(columns={
        "hour": "arrival", "ready": "actual_ready", "empty_minutes": "actual_empty_minutes",
    })
    scored = prediction.merge(truth, on=["zone_id", "arrival"], validate="one_to_one").dropna(
        subset=["ready", "forecast_ready", "actual_ready", "actual_empty_minutes", "risk", "usual_risk"],
    )
    if scored.empty:
        raise ValueError("Нет полных наблюдений для оценки прогноза.")
    risky = scored.actual_empty_minutes.ge(RISK_MINUTES)
    alert = scored.risk.ge(0.5)
    correct_alerts = (alert & risky).sum()
    metrics = {
        "observations": len(scored),
        "baseline_mae": (scored.ready - scored.actual_ready).abs().mean(),
        "forecast_mae": (scored.forecast_ready - scored.actual_ready).abs().mean(),
        "baseline_brier": (scored.usual_risk - risky.astype(float)).pow(2).mean(),
        "forecast_brier": (scored.risk - risky.astype(float)).pow(2).mean(),
        "alerts": int(alert.sum()),
        "correct_alerts": int(correct_alerts),
        "observed_risk": int(risky.sum()),
    }
    return metrics


def bonus_quotes(snapshot, tiers, base=EXAMPLE_FARE):
    offers = []
    now = snapshot.hour.iloc[0].to_pydatetime()
    for pickup in PICKUP_ZONES:
        for destination in RETURN_ZONES:
            stock = {}
            donor = snapshot.loc[snapshot.zone_id.eq(pickup), ["ready", "expected_now"]].dropna()
            recipient = snapshot.loc[
                snapshot.zone_id.eq(destination), ["forecast_ready", "expected_requests"],
            ].dropna()
            if not donor.empty:
                ready, expected = donor.iloc[0]
                stock[pickup] = ZoneStock(int(ready), ceil(expected), now)
            if not recipient.empty:
                ready, expected = recipient.iloc[0]
                stock[destination] = ZoneStock(floor(ready), ceil(expected), now)
            args = (base, pickup, destination, stock, now, now + timedelta(hours=1))
            variable = quote_fare(*args, bonus_tiers=tiers)
            fixed = quote_fare(*args, fixed_bonus_percent=FIXED_BONUS)
            offers.append({
                "hour": now, "pickup_zone": pickup, "return_zone": destination,
                "shortage": stock[destination].shortage if destination in stock else None,
                "active": variable.bonus > 0,
                "variable_bonus_percent": variable.bonus_percent,
                "fixed_fare": float(fixed.discounted_fare),
                "variable_fare": float(variable.discounted_fare),
            })
    return offers


def replay_bonuses(prediction, tiers):
    hours = prediction[prediction.hour.dt.hour.eq(17) & prediction.hour.dt.day_of_week.lt(5)]
    return pd.DataFrame([
        quote
        for _, snapshot in hours.groupby("hour")
        for quote in bonus_quotes(snapshot, tiers)
    ])


def calibrate_bonus(early_prediction):
    offers = replay_bonuses(early_prediction, BONUS_TIERS)
    gaps = offers[offers.active].drop_duplicates(["hour", "return_zone"]).shortage
    if gaps.empty:
        raise ValueError("У ранних дат нет доступных сочетаний зон для оценки ступеней.")
    middle, upper = [ceil(value) for value in gaps.quantile([1 / 3, 2 / 3])]
    if not 1 < middle < upper:
        raise ValueError("Наблюдаемый дефицит не даёт трёх раздельных ступеней.")
    return ((upper, 15), (middle, 10), (1, 5))


def station_price_percent(zone_id, hour, ready, expected_requests):
    if (
        zone_id == "Z07" and hour.weekday() < 5 and hour.hour in (18, 19)
        and pd.notna(ready) and pd.notna(expected_requests)
        and expected_requests >= 20 and 4 <= ready <= 0.4 * expected_requests
    ):
        return SURCHARGE
    return 0


def station_quotes(prediction):
    station = prediction[
        prediction.zone_id.eq("Z07") & prediction.hour.dt.day_of_week.lt(5)
        & prediction.hour.dt.hour.isin([18, 19])
    ].copy()
    station["percent"] = [
        station_price_percent(row.zone_id, row.hour, row.ready, row.expected_now)
        for row in station.itertuples()
    ]
    return station


def rank_bonus_zones(prediction, base):
    snapshot = prediction[
        prediction.hour.dt.day_of_week.lt(5) & prediction.hour.dt.hour.eq(17)
        & prediction.zone_id.isin(RETURN_ZONES)
    ].copy()
    snapshot["date"] = snapshot.hour.dt.normalize()
    snapshot["now_gap"] = (np.ceil(snapshot.expected_now) - snapshot.ready).clip(lower=0)
    snapshot["arrival_gap"] = (np.ceil(snapshot.expected_requests) - np.floor(snapshot.forecast_ready)).clip(lower=0)
    evening = base[base.hour.dt.hour.isin([18, 19])].assign(date=lambda d: d.hour.dt.normalize())
    truth = evening.groupby(["date", "zone_id"]).empty_minutes.mean().rename("evening_empty_minutes")
    wide = snapshot.join(truth, on=["date", "zone_id"]).pivot(
        index="date", columns="zone_id", values=["now_gap", "arrival_gap", "evening_empty_minutes"],
    ).dropna()
    target_diff = wide["evening_empty_minutes"][RETURN_ZONES[0]] - wide["evening_empty_minutes"][RETURN_ZONES[1]]
    result = {"total_days": len(wide)}
    for metric in ("now_gap", "arrival_gap"):
        difference = wide[metric][RETURN_ZONES[0]] - wide[metric][RETURN_ZONES[1]]
        result[metric] = {"correct": int((difference * target_diff > 0).sum()), "ties": int(difference.eq(0).sum())}
    return result


def run_checks():
    data = load_history()
    early = data[data.hour.lt(HISTORY_CUTOFF) & data.group.isin(BASE_GROUPS)]
    base = data[data.hour.ge(HISTORY_CUTOFF) & data.group.eq("control")]
    model = fit_availability(early)
    prediction = forecast_availability(base, *model)
    forecast_metrics = evaluate_forecast(prediction, base)
    tiers = calibrate_bonus(forecast_availability(early, *model))
    bonus = replay_bonuses(prediction, tiers)
    station = station_quotes(prediction)
    ranking = rank_bonus_zones(prediction, base)
    return prediction, forecast_metrics, bonus, station, ranking, tiers


def demo_data(prediction, bonus, station):
    zones = pd.read_csv(STOCK_PATH.with_name("zones_clean.csv")).set_index("zone_id").zone_name.to_dict()
    recent = prediction[prediction.hour.dt.day_of_week.lt(5) & prediction.hour.dt.hour.isin([17, 18, 19])]
    fields = ["hour", "zone_id", "ready", "forecast_ready", "risk", "expected_now"]
    return {
        "dates": json.loads(recent[fields].to_json(orient="records", date_format="iso")),
        "zones": zones,
        "bonus": json.loads(bonus.to_json(orient="records", date_format="iso")),
        "station": json.loads(station[["hour", "percent"]].to_json(orient="records", date_format="iso")),
        "base_fare": float(EXAMPLE_FARE),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo-data", action="store_true", help="Export replay rows as JSON.")
    args = parser.parse_args()
    prediction, score, bonus, station, ranking, tiers = run_checks()
    if args.demo_data:
        print(json.dumps(demo_data(prediction, bonus, station), ensure_ascii=False))
        return
    print("Прогноз доступности на час вперёд:")
    print(pd.Series(score).round(3).to_string())
    active = bonus[bonus.active]
    print(f"Бонус: {len(active)} из {len(bonus)} сочетаний зон, {active.hour.nunique()} будних дат.")
    print("Откалиброванные ступени (минимальный дефицит, скидка %):", tiers)
    print(active.variable_bonus_percent.value_counts().sort_index().rename("offers").to_string())
    print(f"Средняя скидка при показе бонуса: {FIXED_BONUS}% при фиксированном, "
          f"{active.variable_bonus_percent.mean():.1f}% при переменном.")
    print("Приоритет зоны по данным вечернего дефицита:", ranking)
    raised = station[station.percent.gt(0)]
    price = (EXAMPLE_FARE * (100 + SURCHARGE) / 100).quantize(CENT, rounding=ROUND_HALF_UP)
    print(f"Надбавка: цена {price} ₽ в {len(raised)} из {len(station)} часов Z07 "
          f"на {raised.hour.dt.normalize().nunique()} будних датах.")


if __name__ == "__main__":
    main()
