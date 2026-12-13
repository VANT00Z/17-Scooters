"""Rebuild from codex/for-review. Run python dashboard/build.py in the repository."""
import sys
import json
from pathlib import Path
from statistics import NormalDist
import pandas as pd
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0,str(ROOT/'pycode'))
from pricing_pilots import (HISTORY_CUTOFF, BASE_GROUPS, fit_availability, forecast_availability,
    evaluate_forecast, calibrate_bonus, replay_bonuses, station_quotes)
from weather.analysis import compare,estimate

def read(name,dates):
    return pd.read_csv(ROOT/'report_tables'/(name+'.csv'),parse_dates=dates)

def panel():
    z=read('zone_hour',['hour'])
    weather=read('weather',['hour'])
    t=read('trips',['started_at','ended_at'])
    ends=t.groupby([t.ended_at.dt.floor('h'),t.destination_zone_id]).size().rename_axis(['hour','zone_id'])
    z=z.join(ends.rename('ends'),on=['hour','zone_id'],validate='1:1')
    z.ends=z.ends.fillna(0)
    z=z.merge(read('zones',None)[['zone_id','zone_name']],on='zone_id',validate='m:1')
    z=z.merge(weather[['hour','temperature_c','precipitation_mm','wind_m_s']],on='hour',validate='m:1')
    z['date']=z.hour.dt.normalize()
    z['clock_hour']=z.hour.dt.hour
    z['weekend']=z.hour.dt.dayofweek>=5
    z['rain']=np.select([z.precipitation_mm.isna(),z.precipitation_mm.gt(0)],['unknown','wet'],default='dry')
    assert len(z)==21504 and z.requests.sum()==197185 and z.without_offer.sum()==28670
    assert z.starts.sum()==len(t)==112826 and abs(z.revenue.sum()-18761654.13)<.001
    assert z.groupby('date').experiment_group.nunique().eq(1).all()
    return z,weather

# Same specification as section 6 of final_report_analysis.ipynb.
def pricing(z,weather):
    day_weather = weather.assign(
        date=weather.hour.dt.normalize(),
        rain_hour=weather.precipitation_mm.gt(0).where(weather.precipitation_mm.notna()).astype(float),
    ).groupby("date").agg(temperature=("temperature_c", "mean"), wet_hours=("rain_hour", "sum"))
    
    def price_daily(frame):
        d = frame.groupby("date").agg(
            group=("experiment_group", "first"), hours=("hour", "size"), requests=("requests", "sum"),
            offers=("price_offers", "sum"), starts=("starts", "sum"), gap=("without_offer", "sum"),
            revenue=("revenue", "sum"), revenue_scenario=("revenue_scenario", "sum"),
            empty_min=("empty_minutes", "mean"),
        ).join(day_weather)
        d["rub_per_hour"] = d.revenue / d.hours
        d["scenario_rub_per_hour"] = d.revenue_scenario / d.hours
        d["starts_per_100_offers"] = 100 * d.starts / d.offers
        d["unoffered_pct"] = 100 * d.gap / d.requests
        return d[d.group.isin(["control", "discount", "surcharge"])]
    
    def estimated_changes(daily, metrics):
        week = daily.index.to_period("W-SUN")
        x = np.column_stack([
            np.ones(len(daily)), daily.group.eq("discount"), daily.group.eq("surcharge"),
            pd.get_dummies(daily.index.day_of_week, drop_first=True, dtype=float),
            pd.get_dummies(week, drop_first=True, dtype=float),
            daily[["temperature", "wet_hours"]].to_numpy(dtype=float),
        ]).astype(float)
        y = daily[metrics].to_numpy(dtype=float)
        b, _, rank, _ = np.linalg.lstsq(x, y, rcond=None)
        if rank != x.shape[1]:
            raise ValueError("Недостаточно данных для различения тарифных режимов.")
        r = y - x @ b
        inv = np.linalg.inv(x.T @ x)
        g = week.nunique()
        adjust = g / (g - 1) * (len(daily) - 1) / (len(daily) - x.shape[1])
        q = NormalDist().inv_cdf(.975)
        df = g - 1
        critical = q + (q**3 + q) / (4 * df) + (5*q**5 + 16*q**3 + 3*q) / (96*df**2)
        rows = []
        for i, metric in enumerate(metrics):
            scores = pd.DataFrame(x * r[:, [i]]).groupby(week).sum().to_numpy()
            covariance = adjust * inv @ scores.T @ scores @ inv
            for j, mode in enumerate(["discount", "surcharge"], 1):
                margin = critical * np.sqrt(covariance[j, j])
                rows.append((metric, mode, b[j, i], b[j, i] - margin, b[j, i] + margin))
        return pd.DataFrame(rows, columns=["metric", "mode", "change", "lower", "upper"]).set_index(["metric", "mode"])
    
    metrics = ["rub_per_hour", "starts_per_100_offers", "unoffered_pct", "empty_min", "scenario_rub_per_hour"]
    daily = price_daily(z)
    city_price = estimated_changes(daily, metrics)
    return city_price.reset_index()

def predictions(z):
    train=z[z.hour<HISTORY_CUTOFF]
    keys=['zone_id','clock_hour','weekend']
    z=z.join(train.groupby(keys).requests.mean().rename('forecast'),on=keys)
    z=z.join(train.groupby('zone_id').requests.mean().rename('simple'),on='zone_id')
    z.loc[z.hour<HISTORY_CUTOFF,['forecast','simple']]=np.nan
    fleet=z.rename(columns={'available_scooters_start':'ready','experiment_group':'group'})
    early=fleet[(fleet.hour<HISTORY_CUTOFF)&fleet.group.isin(BASE_GROUPS)]
    late=fleet[(fleet.hour>=HISTORY_CUTOFF)&fleet.group.eq('control')]
    model=fit_availability(early)
    pred=forecast_availability(late,*model)
    metrics=evaluate_forecast(pred,late)
    print(metrics)
    tiers=calibrate_bonus(forecast_availability(early,*model))
    bonus=replay_bonuses(pred,tiers)
    station=station_quotes(pred)
    # Index the score by target hour. Both sides must be in the control holdout.
    cols=['zone_id','arrival','forecast_ready','ready','risk','usual_risk']
    scored=pred[cols].rename(columns={'arrival':'hour','ready':'baseline'})
    z=z.merge(scored,on=['zone_id','hour'],how='left',validate='1:1')
    valid=z.experiment_group.eq('control') & z[['available_scooters_start','empty_minutes','forecast_ready',
        'baseline','risk','usual_risk']].notna().all(axis=1)
    z.loc[~valid,['forecast_ready','baseline','risk','usual_risk']]=np.nan
    assert valid.sum()==metrics['observations']==4267
    assert round((z.forecast_ready-z.available_scooters_start).abs().mean(),4)==2.1066
    assert round((z.forecast-z.requests).abs().mean(),3)==2.790
    assert bonus.active.sum()==18 and len(bonus)==64 and station.percent.gt(0).sum()==14
    return z,bonus,station

def weather_checks(z):
    city=z.assign(leisure=z.requests.where(z.zone_id.isin(['Z06','Z08']),0)).groupby('hour',as_index=False).agg(
        requests=('requests','sum'),leisure=('leisure','sum'),offers=('price_offers','sum'),
        tariff=('experiment_group','first'),temperature_c=('temperature_c','first'),
        precipitation_mm=('precipitation_mm','first'),wind_m_s=('wind_m_s','first'))
    a=compare(city)
    saved=pd.read_csv(HERE/'weather/results.csv')
    actual=estimate(a)
    np.testing.assert_allclose(actual.estimate,saved.estimate,atol=.0001)
    a=a.assign(week=a.hour.dt.to_period('W-SUN'))
    k=['week','weekend','clock','tariff']
    b=a[a.precipitation_mm.gt(0)].join(a[a.precipitation_mm.eq(0)].groupby(k).requests.mean().rename('normal'),on=k).dropna(subset=['normal'])
    assert len(b)==85 and round(100*(b.requests.sum()/b.normal.sum()-1),1)==-39.1
    # Compute a comparison for each zone so the dashboard can slice by location.
    z=z.merge(a[['hour','state','block']],on='hour',validate='m:1')
    k=['zone_id','weekend','block','clock_hour','experiment_group']
    return z.join(z[z.state=='dry'].groupby(k).requests.mean().rename('reference'),on=k)

def records(df):
    return df.to_json(orient='values',force_ascii=False,double_precision=10)

def build():
    z,w=panel()
    prices=pricing(z,w)
    print(prices.round(2))
    z,bonus,station=predictions(z)
    z=weather_checks(z)
    from weather.forecast import predict, evaluate, MODELS
    test=predict()
    evaluate(test)
    z=z.merge(test[['hour','zone_id',*MODELS]],on=['hour','zone_id'],how='left',validate='1:1')
    z['date']=z.date.dt.strftime('%Y-%m-%d')
    z['weekend']=z.weekend.astype(int)
    z['split']=np.where(z.forecast.notna(),'test','train')
    fields=('date zone_id clock_hour weekend experiment_group rain requests price_offers starts revenue empty_minutes '
            'available_scooters_start temperature_c precipitation_mm wind_m_s forecast forecast_ready split ends '
            'zone_name simple baseline risk usual_risk state reference operations_in operations_out calendar past_rain oracle_rain').split()
    bonus['day']=bonus.hour.dt.strftime('%Y-%m-%d')
    station['day']=station.hour.dt.strftime('%Y-%m-%d')
    payload={'DATA_HERE':z[fields],'PRICE_HERE':prices,
        'BONUS_HERE':bonus[['day','pickup_zone','return_zone','active','variable_bonus_percent']],
        'STATION_HERE':station[['day','clock_hour','percent']]}
    layout=(HERE/'layout.html').read_text(encoding='utf8')
    for key,frame in payload.items():
        layout=layout.replace(key,records(frame))
    (HERE/'Scooters.html').write_text(layout,encoding='utf8')
if __name__=='__main__':
    build()
