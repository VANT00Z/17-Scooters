"""Apply the K17 corrections to the team's existing cleaned tables."""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
RATE_FACTORS = {"historical": 1.0, "control": 1.0, "discount": 0.85, "surcharge": 1.15}
KEY = ["hour", "zone_id"]
COUNTERS = ["requests", "price_offers", "operations_in", "operations_out", "available_scooters_start"]
WEATHER = ["temperature_c", "precipitation_mm", "wind_m_s"]
DATES = {
    "trips": ["started_at", "ended_at"],
    "zone_hour": ["hour", "record_updated_at"],
    "weather": ["hour"],
    "zones": None,
}


def normalize(series):
    return series.astype("string").str.normalize("NFKC").str.replace(r"\s+", " ", regex=True).str.strip().replace("", pd.NA)


def read_table(folder, name, suffix):
    table = pd.read_csv(folder / f"{name}_{suffix}.csv")
    for column in DATES[name] or ():
        table[column] = pd.to_datetime(table[column])
    return table


def with_reviewed_rows(clean, reviewed, reasons):
    recovered = reviewed.loc[reviewed.exclusion_reason.isin(reasons), clean.columns]
    return pd.concat([clean, recovered], ignore_index=True)


def prepare_zones(clean):
    zones = clean.assign(zone_id=normalize(clean.zone_id).str.upper())
    if zones.zone_id.isna().any() or zones.zone_id.duplicated().any():
        raise ValueError("Справочник зон содержит отсутствующий или конфликтующий ключ.")
    return zones


def prepare_zone_hours(clean, reviewed, superseded, duplicate_count, zones):
    restored = with_reviewed_rows(clean, reviewed, [
        "ERROR: empty_minutes_outside_hour", "REVIEW: possible_stock_sentinel_999",
    ])
    versions = pd.concat([restored, superseded], ignore_index=True)
    normalized = versions.assign(
        zone_id=normalize(versions.zone_id).str.upper(),
        experiment_group=normalize(versions.experiment_group).str.lower(),
    )
    unique = normalized.drop_duplicates()
    if unique.hour.isna().any() or not unique.zone_id.isin(zones).all():
        raise ValueError("В почасовой таблице есть неизвестная зона или отсутствует час.")
    latest = unique[unique.record_updated_at.eq(unique.groupby(KEY).record_updated_at.transform("max"))]
    if latest.duplicated(KEY).any() or len(latest) != unique[KEY].drop_duplicates().shape[0]:
        raise ValueError("Есть конфликт последних версий либо ключ без времени обновления.")
    dates = pd.date_range(latest.hour.min(), latest.hour.max(), freq="h")
    grid = pd.MultiIndex.from_product([dates, zones], names=KEY)
    hours = latest.assign(source_present=True).set_index(KEY).reindex(grid).reset_index()
    audit = {
        "zone_exact_duplicates": duplicate_count,
        "zone_earlier_versions": len(unique) - len(latest),
        "zone_restored_rows": len(restored) - len(clean),
        "zone_missing_rows": int(hours.source_present.isna().sum()),
    }

    hours["stock_999"] = hours.available_scooters_start.eq(999)
    hours["invalid_empty_minutes"] = hours.empty_minutes.notna() & ~hours.empty_minutes.between(0, 60)
    audit["zone_stock_999"] = int(hours.stock_999.sum())
    audit["zone_invalid_empty"] = int(hours.invalid_empty_minutes.sum())
    audit["zone_retained_requests"] = int(hours.loc[hours.stock_999 | hours.invalid_empty_minutes, "requests"].sum())
    hours.loc[hours.stock_999, "available_scooters_start"] = np.nan
    hours.loc[hours.invalid_empty_minutes, "empty_minutes"] = np.nan

    invalid_counts = hours[COUNTERS].notna() & (hours[COUNTERS].lt(0) | hours[COUNTERS].mod(1).ne(0))
    audit["zone_invalid_counters"] = int(invalid_counts.sum().sum())
    hours[COUNTERS] = hours[COUNTERS].mask(invalid_counts)
    violations = hours.price_offers.gt(hours.requests)
    audit["zone_offers_above_requests"] = int(violations.sum())
    hours.loc[violations, "price_offers"] = np.nan

    day = hours.hour.dt.normalize()
    by_day = hours.groupby(day).experiment_group
    if by_day.nunique().gt(1).any():
        raise ValueError("Схема восстановления режима требует одной известной метки в день.")
    hours["group_restored"] = hours.experiment_group.isna() & day.map(by_day.first()).notna()
    hours["experiment_group"] = hours.experiment_group.fillna(day.map(by_day.first()))
    factor = hours.experiment_group.map(RATE_FACTORS)
    expected_price = np.floor(hours.base_price_per_minute * factor * 100 + 0.5 + 1e-8) / 100
    checkable = hours.price_per_minute.notna() & expected_price.notna()
    matches = pd.Series(np.isclose(hours.price_per_minute, expected_price, atol=1e-8, rtol=0), index=hours.index)
    audit["rates_checked"] = int(checkable.sum())
    audit["rates_inconsistent"] = int((checkable & ~matches).sum())
    verified = (
        (hours.loc[checkable].assign(matches=matches[checkable]).groupby("experiment_group").matches.all())
        .reindex(RATE_FACTORS, fill_value=False)
    )
    hours["price_restored"] = hours.price_per_minute.isna() & expected_price.notna() & hours.experiment_group.map(verified).eq(True)
    hours.loc[hours.price_restored, "price_per_minute"] = expected_price[hours.price_restored]
    audit["groups_restored"] = int(hours.group_restored.sum())
    audit["rates_restored"] = int(hours.price_restored.sum())
    return hours, dates, audit


def prepare_weather(clean, reviewed, duplicate_count, dates):
    restored = with_reviewed_rows(clean, reviewed, [
        "ERROR: negative_precipitation", "ERROR: negative_wind_speed",
        "REVIEW: temperature_context_above_60",
    ])
    unique = restored.drop_duplicates()
    by_hour = unique.dropna(subset=["hour"]).groupby("hour")
    # Preserve agreeing fields if a future extraction has conflicting observations in one hour.
    weather = by_hour[WEATHER].first().mask(by_hour[WEATHER].nunique().gt(1)).reindex(dates)
    weather.index.name = "hour"
    weather["source_present"] = weather.index.isin(unique.hour)
    weather["suspect_temperature"] = weather.temperature_c.gt(60) | weather.temperature_c.lt(-273.15)
    weather["invalid_precipitation"] = weather.precipitation_mm.lt(0)
    weather["invalid_wind"] = weather.wind_m_s.lt(0)
    weather["temperature_c"] = weather.temperature_c.mask(weather.suspect_temperature)
    weather["precipitation_mm"] = weather.precipitation_mm.mask(weather.invalid_precipitation)
    weather["wind_m_s"] = weather.wind_m_s.mask(weather.invalid_wind)
    audit = {
        "weather_duplicates": duplicate_count,
        "weather_restored_rows": len(restored) - len(clean),
        "weather_missing_hours": int((~weather.source_present).sum()),
        "weather_suspect_temperature": int(weather.suspect_temperature.sum()),
        "weather_invalid_precipitation": int(weather.invalid_precipitation.sum()),
        "weather_invalid_wind": int(weather.invalid_wind.sum()),
        "weather_missing_values": weather[WEATHER].isna().sum().to_dict(),
    }
    return weather.reset_index(), audit


def prepare_trips(clean, reviewed, duplicate_count, hours, zones):
    restored = with_reviewed_rows(clean, reviewed, [
        "REVIEW: negative_revenue", "REVIEW: possible_kopecks",
    ])
    ids = ["trip_id", "origin_zone_id", "destination_zone_id"]
    trip_fields = [*ids, "started_at", "ended_at", "revenue_rub"]
    trips = restored.assign(**{col: normalize(restored[col]).str.upper() for col in ids})
    trips = trips.drop_duplicates(subset=trip_fields).copy()
    additional_duplicates = len(restored) - len(trips)
    trip_audit = {
        "trip_duplicates_earlier": duplicate_count,
        "trip_duplicates_added": additional_duplicates,
        "trip_duplicates_total": duplicate_count + additional_duplicates,
        "trip_restored_rows": len(restored) - len(clean),
    }
    actual_duration = (trips.ended_at - trips.started_at).dt.total_seconds() / 60
    conflicts = trips.trip_id.isna() | trips.trip_id.duplicated(keep=False)
    usable = actual_duration.gt(0) & trips.origin_zone_id.isin(zones) & trips.destination_zone_id.isin(zones)
    review = trips[conflicts | ~usable].copy()
    trips = trips[~(conflicts | ~usable)].copy()
    trips["hour"] = trips.started_at.dt.floor("h")
    rates = hours.set_index(KEY).price_per_minute
    trips = trips.join(rates, on=["hour", "origin_zone_id"], validate="many_to_one")

    trips["billable_minutes"] = np.ceil(actual_duration.loc[trips.index])
    minute_charge = trips.billable_minutes * trips.price_per_minute
    observed = trips.revenue_rub
    ordinary = observed.ge(0) & observed.lt(5000) & minute_charge.notna()
    start_fee = round(float((observed - minute_charge)[ordinary].median()), 2)
    trips["expected_tariff_rub"] = (minute_charge + start_fee).round(2)
    expected = trips.expected_tariff_rub
    matches = np.isclose(observed, expected, atol=0.005, rtol=0)
    possible_units = observed.ge(5000)
    units_match = possible_units & np.isclose(observed / 100, expected, atol=0.005, rtol=0)
    trips["revenue_verified_rub"] = observed.where(ordinary & matches)
    trips["revenue_units_scenario_rub"] = trips.revenue_verified_rub.mask(units_match, observed / 100)
    trips["revenue_status"] = np.select(
        [observed.isna(), observed.lt(0), units_match, ordinary & matches],
        ["missing", "negative", "possible_kopecks", "matches_tariff"],
        default="unverified",
    )
    trip_audit.update({
        "trip_id_conflicts": int(conflicts.sum()), "trip_review_rows": len(review),
        "trip_tariff_missing": int(trips.price_per_minute.isna().sum()),
        "trip_start_fee": start_fee, "trip_tariff_matches": int((ordinary & matches).sum()),
        "trip_missing_revenue": int(observed.isna().sum()),
        "trip_negative_revenue": int(observed.lt(0).sum()),
        "trip_negative_absolute_matches": int((observed.lt(0) & np.isclose(observed.abs(), expected, atol=0.005, rtol=0)).sum()),
        "trip_possible_kopecks": int(units_match.sum()),
        "trip_expected_for_missing": round(float(expected[observed.isna()].sum()), 2),
    })
    return trips, review, trip_audit


def attach_funnel(hours, trips):
    starts = trips.groupby(["hour", "origin_zone_id"]).agg(
        starts=("trip_id", "size"), revenue=("revenue_verified_rub", "sum"),
        revenue_scenario=("revenue_units_scenario_rub", "sum"),
    ).rename_axis(KEY)
    funnel = hours.join(starts, on=KEY, validate="one_to_one")
    funnel[["starts", "revenue", "revenue_scenario"]] = funnel[["starts", "revenue", "revenue_scenario"]].fillna(0)
    funnel["without_offer"] = funnel.requests - funnel.price_offers
    funnel["offered_without_start"] = funnel.price_offers - funnel.starts
    audit = {
        "funnel_unmatched_starts": len(trips) - int(funnel.starts.sum()),
        "funnel_starts_above_offers": int(funnel.starts.gt(funnel.price_offers).sum()),
    }
    return funnel, audit


def prepare(root=ROOT):
    folder = root / "analysis_tables"
    clean = {name: read_table(folder, name, "clean") for name in DATES}
    reviewed = {name: pd.concat([read_table(folder, name, label) for label in ("invalid", "review")])
                for name in ("trips", "zone_hour", "weather")}
    duplicates = {name: len(read_table(folder, name, "duplicates")) for name in reviewed}
    zones = prepare_zones(clean["zones"])
    hours, dates, audit = prepare_zone_hours(
        clean["zone_hour"], reviewed["zone_hour"], read_table(folder, "zone_hour", "superseded"),
        duplicates["zone_hour"], zones.zone_id,
    )
    weather, weather_audit = prepare_weather(clean["weather"], reviewed["weather"], duplicates["weather"], dates)
    trips, review, trip_audit = prepare_trips(clean["trips"], reviewed["trips"], duplicates["trips"], hours, zones.zone_id)
    funnel, funnel_audit = attach_funnel(hours, trips)
    return (
        {"zones": zones, "trips": trips, "trip_review": review, "weather": weather, "zone_hour": funnel},
        {**audit, **weather_audit, **trip_audit, **funnel_audit},
    )


def stock_balance(hours, trips):
    ends = trips.assign(hour=trips.ended_at.dt.floor("h")).groupby(["hour", "destination_zone_id"]).size().rename("ends")
    frame = hours.sort_values(KEY).join(ends.rename_axis(KEY), on=KEY, validate="one_to_one")
    frame["ends"] = frame.ends.fillna(0)
    city = frame.groupby("hour").agg(
        available=("available_scooters_start", "sum"), known_zones=("available_scooters_start", "count"),
        zones=("zone_id", "size"), starts=("starts", "sum"), ends=("ends", "sum"),
        moved_in=("operations_in", "sum"), moved_out=("operations_out", "sum"),
    )
    city["available"] = city.available.where(city.known_zones.eq(city.zones))
    city["observed_change"] = city.available.shift(-1) - city.available
    city["logged_change"] = city.ends - city.starts + city.moved_in - city.moved_out
    city["balance_residual"] = city.observed_change - city.logged_change
    return city


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="Write the final tables to this directory.")
    args = parser.parse_args()
    tables, audit = prepare()
    for name, table in tables.items():
        print(f"{name}: {len(table):,}")
    print(pd.Series(audit).to_string())
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        for name, table in tables.items():
            if name != "trip_review" or not table.empty:
                table.to_csv(args.out / f"{name}.csv", index=False)


if __name__ == "__main__":
    main()
