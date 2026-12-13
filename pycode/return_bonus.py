"""Prototype a fixed fare with a bonus for returning a scooter to a shortage zone."""

import argparse
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

import numpy as np
import pandas as pd


CENT = Decimal("0.01")
BONUS_TIERS = ((8, 15), (4, 10), (1, 5))
PICKUP_RESERVE = 8
OFFER_LIFETIME = timedelta(minutes=5)
STOCK_MAX_AGE = timedelta(minutes=10)
PICKUP_ZONES = ("Z02", "Z03")
RETURN_ZONES = ("Z04", "Z05")
HISTORY_CUTOFF = pd.Timestamp("2025-06-30")
STOCK_PATH = Path(__file__).resolve().parents[1] / "analysis_tables/zone_hour_clean.csv"


@dataclass(frozen=True)
class ZoneStock:
    ready: int
    target: int
    observed_at: datetime
    pending_returns: int = 0

    def __post_init__(self):
        if any(not isinstance(value, int) or value < 0 for value in (self.ready, self.target, self.pending_returns)):
            raise ValueError("Остаток, целевой запас и ожидаемые возвраты должны быть неотрицательными целыми числами.")

    @property
    def shortage(self):
        return max(0, self.target - self.ready - self.pending_returns)


@dataclass(frozen=True)
class FareQuote:
    pickup_zone: str
    return_zone: str
    base_fare: Decimal
    bonus: Decimal
    bonus_percent: int
    shortage: int
    quoted_at: datetime
    accept_by: datetime
    park_by: datetime

    @property
    def discounted_fare(self):
        return self.base_fare - self.bonus


@dataclass(frozen=True)
class AcceptedFare:
    quote: FareQuote
    started_at: datetime


@dataclass(frozen=True)
class FareResult:
    amount_due: Decimal
    bonus_applied: Decimal
    reason: str


def quote_fare(
    base_fare: Decimal, pickup_zone: str, return_zone: str,
    stock: dict[str, ZoneStock], quoted_at: datetime, park_by: datetime,
    *, fixed_bonus_percent: int | None = None, bonus_tiers: tuple[tuple[int, int], ...] = BONUS_TIERS,
) -> FareQuote:
    if not base_fare.is_finite() or base_fare <= 0:
        raise ValueError("Фиксированная цена должна быть положительной.")
    base_fare = base_fare.quantize(CENT, rounding=ROUND_HALF_UP)
    if not base_fare or not pickup_zone or not return_zone or park_by <= quoted_at:
        raise ValueError("Проверьте цену, зоны и срок парковки.")
    if fixed_bonus_percent is not None and (
        not isinstance(fixed_bonus_percent, int) or not 0 <= fixed_bonus_percent <= BONUS_TIERS[0][1]
    ):
        raise ValueError("Фиксированный бонус должен быть целым числом от 0 до 15%.")
    if not bonus_tiers or any(
        not isinstance(minimum, int) or not isinstance(rate, int)
        or minimum < 1 or not 1 <= rate <= BONUS_TIERS[0][1]
        for minimum, rate in bonus_tiers
    ) or any(
        higher_min <= lower_min or higher_rate < lower_rate
        for (higher_min, higher_rate), (lower_min, lower_rate) in zip(bonus_tiers, bonus_tiers[1:])
    ):
        raise ValueError("Ступени бонуса должны идти по убыванию дефицита и не превышать 15%.")

    origin = stock.get(pickup_zone)
    destination = stock.get(return_zone)
    shortage = 0
    if (
        pickup_zone != return_zone
        and origin is not None
        and destination is not None
        and timedelta(0) <= quoted_at - origin.observed_at <= STOCK_MAX_AGE
        and timedelta(0) <= quoted_at - destination.observed_at <= STOCK_MAX_AGE
        and origin.ready - 1 >= max(PICKUP_RESERVE, origin.target)
    ):
        shortage = destination.shortage

    percent = next((rate for minimum, rate in bonus_tiers if shortage >= minimum), 0)
    if percent and fixed_bonus_percent is not None:
        percent = fixed_bonus_percent
    bonus = (base_fare * percent / 100).quantize(CENT, rounding=ROUND_HALF_UP)
    return FareQuote(
        pickup_zone, return_zone, base_fare, bonus, percent, shortage, quoted_at,
        min(quoted_at + OFFER_LIFETIME, park_by), park_by,
    )


def accept_fare(quote: FareQuote, started_at: datetime, actual_pickup_zone: str) -> AcceptedFare:
    if not quote.quoted_at <= started_at <= quote.accept_by or started_at >= quote.park_by:
        raise ValueError("Срок предложения истёк или время начала некорректно.")
    if actual_pickup_zone != quote.pickup_zone:
        raise ValueError("Для этой зоны начала требуется новое предложение.")
    return AcceptedFare(quote, started_at)


def settle_fare(
    fare: AcceptedFare, finished_at: datetime, actual_return_zone: str, parking_confirmed: bool,
) -> FareResult:
    quote = fare.quote
    if finished_at < fare.started_at:
        raise ValueError("Поездка завершилась раньше времени её начала.")
    if not quote.bonus:
        reason = "base_fare"
    elif actual_return_zone != quote.return_zone:
        reason = "different_zone"
    elif finished_at > quote.park_by:
        reason = "late_return"
    elif not parking_confirmed:
        reason = "parking_unconfirmed"
    else:
        return FareResult(quote.discounted_fare, quote.bonus, "bonus_applied")
    return FareResult(quote.base_fare, Decimal("0.00"), reason)


def historical_inputs():
    data = pd.read_csv(STOCK_PATH, parse_dates=["hour"])
    data["date"] = data.hour.dt.normalize()
    data["clock_hour"] = data.hour.dt.hour
    data["weekend"] = data.hour.dt.day_of_week.ge(5)
    if data.duplicated(["zone_id", "hour"]).any() or data.groupby("date").experiment_group.nunique().gt(1).any():
        raise ValueError("Проверьте уникальность наблюдений и тарифные группы.")
    data["group"] = data.date.map(data.groupby("date").experiment_group.first())
    train = data[data.date.lt(HISTORY_CUTOFF) & data.group.isin(["historical", "control"])]
    keys = ["zone_id", "clock_hour", "weekend"]
    target = np.ceil(train.groupby(keys).requests.mean()).rename("target")
    later_control = data[data.date.ge(HISTORY_CUTOFF) & data.group.eq("control")]
    return later_control.join(target, on=keys)


def to_stock(snapshot: pd.DataFrame, observed_at: datetime) -> dict[str, ZoneStock]:
    known = snapshot.dropna(subset=["available_scooters_start", "target"])
    return {
        row.zone_id: ZoneStock(int(row.available_scooters_start), int(row.target), observed_at)
        for row in known.itertuples()
    }


def historical_offers(data: pd.DataFrame, base_fare: Decimal) -> pd.DataFrame:
    rows = []
    selection = data[~data.weekend & data.clock_hour.eq(17)]
    for hour, snapshot in selection.groupby("hour"):
        quoted_at = hour.to_pydatetime()
        stock = to_stock(snapshot, quoted_at)
        for pickup in PICKUP_ZONES:
            for destination in RETURN_ZONES:
                quote = quote_fare(base_fare, pickup, destination, stock, quoted_at, quoted_at + timedelta(hours=1))
                rows.append((quoted_at, pickup, destination, quote.bonus_percent, quote.bonus > 0))
    return pd.DataFrame(rows, columns=["hour", "pickup_zone", "return_zone", "bonus_percent", "offered"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="Show fixed quotes based on a recorded stock snapshot.")
    demo.add_argument("--at", default="2025-07-18T17:00", type=datetime.fromisoformat)
    demo.add_argument("--pickup", default="Z03", choices=PICKUP_ZONES)
    demo.add_argument("--base-fare", default=Decimal("200"), type=Decimal)
    commands.add_parser("history", help="Count offers on later control weekdays.")
    args = parser.parse_args()

    try:
        data = historical_inputs()
        if args.command == "history":
            offers = historical_offers(data, Decimal("200"))
            active = offers[offers.offered]
            print(f"Будни с предложением: {active.hour.nunique()} из {offers.hour.nunique()}.")
            print("Количество сочетаний «дата, зона начала, зона парковки»:")
            print(offers.groupby(["return_zone", "bonus_percent"]).size().rename("count").to_string())
            return

        snapshot = data[data.hour.eq(args.at)]
        if snapshot.empty:
            raise ValueError("Укажите начало часа из контрольных дат с 30 июня 2025 года.")
        stock = to_stock(snapshot, args.at)
        deadline = args.at + timedelta(hours=1)
        for destination in RETURN_ZONES:
            quote = quote_fare(args.base_fare, args.pickup, destination, stock, args.at, deadline)
            ride = accept_fare(quote, args.at, args.pickup)
            discounted = settle_fare(ride, deadline, destination, parking_confirmed=True)
            elsewhere = settle_fare(ride, deadline, args.pickup, parking_confirmed=True)
            print(
                f"{args.pickup} → {destination} | дефицит {quote.shortage} | "
                f"скидка {quote.bonus_percent}% | "
                f"при парковке в {destination} до {deadline:%H:%M}: {discounted.amount_due:.2f} ₽ | "
                f"в другой зоне: {elsewhere.amount_due:.2f} ₽"
            )
    except (OSError, InvalidOperation, ValueError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
