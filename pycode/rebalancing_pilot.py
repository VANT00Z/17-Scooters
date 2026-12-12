"""Screen historical stock and run a paired rebalancing pilot."""

import argparse
from pathlib import Path
from random import Random

import numpy as np
import pandas as pd


DONORS = ("Z02", "Z03")
TARGETS = ("Z04", "Z05")
ZONES = DONORS + TARGETS
SCHEDULE_COLUMNS = ["date", "pair", "arm"]
MEASUREMENTS = ["empty_minutes", "requests", "offers", "trips", "revenue_rub", "move_cost_rub"]
MEASUREMENT_COLUMNS = ["date", "zone_id", *MEASUREMENTS]
STOCK_HOURS = (16, 17, 18)
STOCK_PATH = Path(__file__).resolve().parents[1] / "analysis_tables/zone_hour_clean.csv"


def historical_capacity(stock, reserves, loads):
    """Count dates with enough logged stock under each reserve and load scenario."""
    data = stock.assign(date=stock.hour.dt.normalize(), pickup_hour=stock.hour.dt.hour)
    if data.groupby("date").experiment_group.nunique().gt(1).any():
        raise ValueError("В одну дату указано несколько тарифных групп.")
    base_days = data.loc[
        data.experiment_group.eq("control") & data.date.dt.day_of_week.lt(5), "date"
    ].unique()
    if len(base_days) == 0:
        raise ValueError("В таблице нет будней с базовым тарифом (control).")

    donors = data[
        data.date.isin(base_days) & data.zone_id.isin(DONORS) & data.pickup_hour.isin(STOCK_HOURS)
    ]
    snapshots = (
        donors.pivot(index=["pickup_hour", "date"], columns="zone_id", values="available_scooters_start")
        .reindex(index=pd.MultiIndex.from_product([STOCK_HOURS, sorted(base_days)]), columns=DONORS)
        .rename_axis(["pickup_hour", "date"])
    )
    snapshots = snapshots.where(snapshots.ge(0))
    result = []
    for pickup_hour, observed in snapshots.groupby(level="pickup_hour"):
        observed = observed.dropna()
        for reserve in reserves:
            spare = observed.sub(reserve).clip(lower=0)
            for load in loads:
                result.append({
                    "pickup_hour": pickup_hour,
                    "reserve_per_donor": reserve,
                    "load": load,
                    "base_weekdays": len(base_days),
                    "complete_stock_days": len(observed),
                    "one_donor_days": spare.max(axis=1).ge(load).sum(),
                    "up_to_two_donors_days": spare.sum(axis=1).ge(load).sum(),
                })
    return pd.DataFrame(result)


def assign_days(dates, seed):
    if dates.empty or dates.isna().any() or dates.duplicated().any():
        raise ValueError("Нужен список уникальных дат без пропусков.")
    weekdays = dates.dt.day_of_week
    if weekdays.ge(5).any():
        raise ValueError("Календарь пилота рассчитан на будни.")

    rng = Random(seed)
    rows = []
    pair = 1
    for weekday, group in dates.groupby(weekdays):
        days = group.sort_values().tolist()
        if len(days) % 2:
            raise ValueError(f"День недели {weekday + 1} указан нечётное число раз. Дополните пару дат.")
        for first, second in zip(days[::2], days[1::2]):
            arms = ["pilot", "control"]
            rng.shuffle(arms)
            rows.extend([(first, pair, arms[0]), (second, pair, arms[1])])
            pair += 1
    return pd.DataFrame(rows, columns=SCHEDULE_COLUMNS).sort_values("date")


def read_schedule(path):
    schedule = pd.read_csv(path, dtype={"pair": "string"})
    schedule["date"] = pd.to_datetime(schedule.date, format="%Y-%m-%d")
    if schedule.empty or schedule[SCHEDULE_COLUMNS].isna().any().any() or schedule.date.duplicated().any():
        raise ValueError("Календарь пуст или содержит пропуски либо повторные даты.")
    if schedule.date.dt.day_of_week.ge(5).any() or not schedule.arm.isin(["pilot", "control"]).all():
        raise ValueError("Календарь должен содержать будни и метки pilot/control.")
    pairs = schedule.assign(weekday=schedule.date.dt.day_of_week).groupby("pair")
    if not (pairs.size().eq(2) & pairs.arm.nunique().eq(2) & pairs.weekday.nunique().eq(1)).all():
        raise ValueError("В каждой паре нужны два одинаковых дня недели и обе метки.")
    return schedule[SCHEDULE_COLUMNS]


def measurement_template(schedule):
    return (
        schedule[["date"]].merge(pd.DataFrame({"zone_id": ZONES}), how="cross")
        .reindex(columns=MEASUREMENT_COLUMNS)
    )


def paired_results(schedule, observations):
    observations = observations[MEASUREMENT_COLUMNS].copy()
    observations["date"] = pd.to_datetime(observations.date, format="%Y-%m-%d")
    if (
        observations.duplicated(["date", "zone_id"]).any()
        or not observations.date.isin(schedule.date).all()
        or not observations.zone_id.isin(ZONES).all()
    ):
        raise ValueError("В журнале есть повторная зона на дату, посторонняя дата или зона.")

    values = observations[MEASUREMENTS].apply(pd.to_numeric)
    if (
        np.isinf(values.to_numpy(dtype=float)).any()
        or values.drop(columns="revenue_rub").lt(0).any().any()
        or values.empty_minutes.gt(120).any()
        or values.offers.gt(values.requests).any()
    ):
        raise ValueError("Проверьте значения в журнале. За два часа возможно до 120 минут без самокатов.")
    observations[MEASUREMENTS] = values

    complete_dates = observations.dropna(subset=MEASUREMENTS).groupby("date").size()
    complete_days = schedule[schedule.date.isin(complete_dates[complete_dates.eq(len(ZONES))].index)]
    pair_sizes = complete_days.groupby("pair").size()
    complete_pairs = pair_sizes[pair_sizes.eq(2)].index
    slots = complete_days[complete_days.pair.isin(complete_pairs)]
    progress = {"complete_pairs": len(complete_pairs), "scheduled_pairs": schedule.pair.nunique()}
    if slots.empty:
        return progress, pd.DataFrame()

    recorded = observations[observations.date.isin(slots.date)]
    target = recorded[recorded.zone_id.isin(TARGETS)].groupby("date")
    donor = recorded[recorded.zone_id.isin(DONORS)].groupby("date")
    daily = recorded.groupby("date")[MEASUREMENTS].sum()
    daily["target_empty_min_per_hour"] = target.empty_minutes.mean() / 2
    daily["donor_empty_min_per_hour"] = donor.empty_minutes.mean() / 2
    for name, group in [("target", target), ("donor", donor)]:
        requests = group.requests.sum()
        daily[f"{name}_no_offer_pct"] = 100 * (requests - group.offers.sum()) / requests.where(requests > 0)
    daily["revenue_minus_move_cost_rub"] = daily.revenue_rub - daily.move_cost_rub

    metrics = [
        "target_empty_min_per_hour", "target_no_offer_pct",
        "donor_empty_min_per_hour", "donor_no_offer_pct",
        "trips", "revenue_rub", "move_cost_rub", "revenue_minus_move_cost_rub",
    ]
    by_arm = slots.join(daily[metrics], on="date").pivot(index="pair", columns="arm", values=metrics)
    differences = by_arm.xs("pilot", axis=1, level="arm") - by_arm.xs("control", axis=1, level="arm")
    return progress, differences


def summarize(differences):
    """Summarize paired differences with an approximate paired-bootstrap interval."""
    rng = np.random.default_rng(42)
    summaries = []
    for metric, series in differences.items():
        deltas = series.dropna().to_numpy(dtype=float)
        lower = upper = np.nan
        if len(deltas) > 1:
            samples = rng.choice(deltas, size=(5000, len(deltas)), replace=True)
            lower, upper = np.quantile(samples.mean(axis=1), [0.025, 0.975])
        summaries.append({
            "metric": metric,
            "pairs": len(deltas),
            "pilot_minus_control": deltas.mean() if len(deltas) else np.nan,
            "lower_95": lower,
            "upper_95": upper,
        })
    return pd.DataFrame(summaries)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    history = commands.add_parser("history", help="Compare pickup times, reserve floors and loads.")
    history.add_argument("--reserves", nargs="+", type=int, default=[5, 8, 10])
    history.add_argument("--loads", nargs="+", type=int, default=[4, 6, 8])
    assign = commands.add_parser("assign", help="Assign pilot and control arms to pairs of eligible weekdays.")
    assign.add_argument("dates", type=Path)
    assign.add_argument("--seed", type=int, required=True)
    template = commands.add_parser("template", help="Generate the measurement CSV for an assigned calendar.")
    template.add_argument("calendar", type=Path)
    evaluate = commands.add_parser("evaluate", help="Evaluate paired differences from the filled measurement CSV.")
    evaluate.add_argument("calendar", type=Path)
    evaluate.add_argument("observations", type=Path)
    args = parser.parse_args()

    try:
        if args.command == "history":
            if min(args.reserves) < 0 or min(args.loads) < 1:
                raise ValueError("Резерв должен быть неотрицательным, а партия — положительной.")
            stock = pd.read_csv(STOCK_PATH, parse_dates=["hour"])
            print(historical_capacity(stock, args.reserves, args.loads).to_string(index=False))
        elif args.command == "assign":
            dates = pd.to_datetime(pd.read_csv(args.dates)["date"], format="%Y-%m-%d")
            print(assign_days(dates, args.seed).to_csv(index=False, date_format="%Y-%m-%d"), end="")
        elif args.command == "template":
            print(measurement_template(read_schedule(args.calendar)).to_csv(index=False, date_format="%Y-%m-%d"), end="")
        else:
            progress, differences = paired_results(read_schedule(args.calendar), pd.read_csv(args.observations))
            print(f"Пар с полными данными: {progress['complete_pairs']} из {progress['scheduled_pairs']}.")
            if not differences.empty:
                print(summarize(differences).round(2).to_string(index=False))
    except (OSError, KeyError, ValueError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
