"""Проверка трёх погодных гипотез на данных 17-Scooters."""
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.stats import t

HERE = Path(__file__).resolve().parent

def prepare():
    # Используем только поля, нужные для сравнения спроса.
    tables = HERE.parents[1] / 'report_tables'
    if (tables/'zone_hour.csv').exists():
        z = pd.read_csv(tables/'zone_hour.csv',parse_dates=['hour'])
        z['leisure'] = z.requests.where(z.zone_id.isin(['Z06','Z08']),0)
        city = z.groupby('hour').agg(requests=('requests','sum'),leisure=('leisure','sum'),
            offers=('price_offers','sum'),tariff=('experiment_group','first'))
        w = pd.read_csv(tables/'weather.csv',parse_dates=['hour']).set_index('hour')
        return city.join(w[['temperature_c','precipitation_mm','wind_m_s']],validate='1:1').reset_index()
    raw = HERE.parents[1] / 'data/raw'
    if not raw.exists():
        return pd.read_csv(HERE/'weather_hours.csv', parse_dates=['hour'])
    z = pd.read_csv(raw/'zone_hour.csv', parse_dates=['hour','record_updated_at'])
    z['zone_id'] = z.zone_id.str.strip().str.upper()
    z = z.drop_duplicates().sort_values('record_updated_at').drop_duplicates(['hour','zone_id'], keep='last')
    assert z.groupby('hour').size().eq(8).all() and len(z)==21504
    tariff = z.experiment_group.str.strip().str.lower()
    days = z.hour.dt.date
    assert tariff.groupby(days).nunique().eq(1).all()
    z['tariff'] = tariff.groupby(days).transform('first')
    z['leisure'] = z.requests.where(z.zone_id.isin(['Z06','Z08']),0)
    city = z.groupby('hour').agg(requests=('requests','sum'),leisure=('leisure','sum'),
        offers=('price_offers','sum'),tariff=('tariff','first'))
    w = pd.read_csv(raw/'weather.csv',parse_dates=['hour']).drop_duplicates().set_index('hour')
    w.loc[w.temperature_c>60,'temperature_c']=np.nan
    for col in ['precipitation_mm','wind_m_s']:
        w.loc[w[col]<0,col]=np.nan
    a = city.join(w,validate='1:1').reset_index()
    assert a.requests.sum()==197185 and a.hour.diff().dropna().eq(pd.Timedelta(hours=1)).all()
    a.to_csv(HERE/'weather_hours.csv',index=False)
    return a

def compare(a):
    a=a.copy()
    a['other']=a.requests-a.leisure
    a['clock']=a.hour.dt.hour
    a['weekend']=(a.hour.dt.dayofweek>=5).astype(int)
    a['week']=(a.hour-a.hour.min()).dt.days//7
    a['block']=a.week//4
    mm=a.precipitation_mm
    previous=mm.shift(1)
    a['state']=np.select([mm.ge(1),mm.gt(0),mm.eq(0)&previous.gt(0),mm.eq(0)&previous.eq(0)],
                         ['rain_1plus','rain_light','after','dry'],default='unknown')
    keys=['clock','weekend','block','tariff']
    cols=['requests','leisure','other']
    ref=a[a.state=='dry'].groupby(keys)[cols].mean().add_prefix('ref_')
    return a.join(ref,on=keys,validate='m:1')

def effects(a):
    # Отношение сумм даёт больший вес часам с высоким обычным спросом.
    keep=a[a.state.isin(['rain_light','rain_1plus','after'])].dropna(subset=['ref_requests'])
    low=keep[keep.state=='rain_light']
    high=keep[keep.state=='rain_1plus']
    after=keep[keep.state=='after']
    rain=keep[keep.state!='after']
    def change(g,col='requests'):
        return 100*(g[col].sum()/g['ref_'+col].sum()-1)
    return np.array([change(low),change(high),change(high)-change(low),change(after),
                     change(rain,'leisure'),change(rain,'other'),change(rain,'leisure')-change(rain,'other')])

def estimate(a):
    # Удаляем по неделе и заново строим сухой ориентир в каждом повторе.
    weeks=a.week.unique()
    vals=effects(a)
    runs=[]
    for week in weeks:
        b=a[a.week!=week].drop(columns=['ref_requests','ref_leisure','ref_other'])
        ref=b[b.state=='dry'].groupby(['clock','weekend','block','tariff'])[['requests','leisure','other']].mean()
        runs.append(effects(b.join(ref.add_prefix('ref_'),on=ref.index.names)))
    se=np.std(runs,axis=0)*np.sqrt(len(weeks)-1)
    bound=t.ppf(.975,len(weeks)-1)*se
    p=2*t.sf(abs(vals/se),len(weeks)-1)
    out=pd.DataFrame({'metric':['light_pct','heavy_pct','H1_diff_pp','H2_after_pct','leisure_pct','other_pct','H3_diff_pp'],
                      'estimate':vals,'low':vals-bound,'high':vals+bound,'p_approx':p})
    out['p_adjusted']=np.where(out.metric.str.startswith('H'),np.minimum(p*3,1),np.nan)
    out.to_csv(HERE/'results.csv',index=False)
    return out

if __name__=='__main__':
    data=compare(prepare())
    print(data.groupby('state').ref_requests.agg(['size','count']))
    print(estimate(data).round(4).to_string(index=False))

