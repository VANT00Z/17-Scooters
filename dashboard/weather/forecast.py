"""H4. Three Poisson demand regressions, one shared chronological test."""
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.linear_model import PoissonRegressor
from sklearn.preprocessing import OneHotEncoder

HERE = Path(__file__).resolve().parent
CUTOFF = pd.Timestamp("2025-06-30")
MODELS = ("calendar", "past_rain", "oracle_rain")

def source():
    tables = HERE.parents[1] / "report_tables"
    file = HERE / "forecast_input.csv"
    if not (tables / "zone_hour.csv").exists():
        return pd.read_csv(file,parse_dates=["hour"])
    z = pd.read_csv(tables/"zone_hour.csv", usecols=["zone_id","hour","requests"],parse_dates=["hour"])
    w = pd.read_csv(tables/"weather.csv", usecols=["hour","precipitation_mm"],parse_dates=["hour"])
    x = z.merge(w, on="hour", validate="m:1").sort_values(["zone_id","hour"]).reset_index(drop=True)
    x.to_csv(file,index=False)
    return x

def predict():
    x = source().sort_values(["zone_id","hour"]).reset_index(drop=True)
    assert len(x)==21504 and x.requests.sum()==197185
    assert x.groupby("zone_id").hour.diff().dropna().eq(pd.Timedelta(hours=1)).all()
    # Target hour t. Decision at t-1. The hour t-3 ended at t-2.
    x["past_mm"] = x.groupby("zone_id").precipitation_mm.shift(3)
    x["dow"] = x.hour.dt.dayofweek
    x["slot"] = x.zone_id+"_"+x.hour.dt.hour.astype(str)+"_"+(x.dow>=5).astype(str)
    # The last 3 hours are held out of training to allow for reporting delays.
    train = (x.hour < CUTOFF-pd.Timedelta(hours=3)) & x.past_mm.notna() & x.precipitation_mm.notna()
    test = x.hour>=CUTOFF
    for name,rain in zip(MODELS,[None,"past_mm","precipitation_mm"]):
        cols=["slot","dow"]
        if rain:
            x["rain_band"]=np.select([x[rain]>=1,x[rain]>0],["high","light"],default="dry")
            cols=cols+["rain_band"]
        encoder=OneHotEncoder(handle_unknown="ignore")
        features=encoder.fit_transform(x.loc[train,cols])
        model=PoissonRegressor(solver="newton-cholesky",alpha=0.00001,max_iter=100,tol=1e-8)
        model.fit(features,x.loc[train,"requests"])
        x.loc[test,name]=model.predict(encoder.transform(x.loc[test,cols]))
        if rain:
            # Unknown weather is never interpreted as an observed dry hour.
            missing=test & x[rain].isna()
            x.loc[missing,name]=x.loc[missing,"calendar"]
    out=x.loc[test,["hour","zone_id","requests","precipitation_mm","past_mm",*MODELS]].copy()
    assert len(out)==10752 and out[list(MODELS)].notna().all().all()
    out.to_csv(HERE/"predictions.csv",index=False)
    print("Обучение:",train.sum(),"Тест:",len(out))
    return out

def evaluate(out):
    rows=[]
    for label,sub in [("all",out),("rain",out[out.precipitation_mm>0]),("dry",out[out.precipitation_mm==0])]:
        # Resample dates jointly across models and zones, holding the fitted models fixed.
        days=sub.hour.dt.normalize()
        counts=sub.groupby(days).size().to_numpy()
        rng=np.random.default_rng(17)
        take=rng.integers(len(counts),size=(10000,len(counts)))
        for model in MODELS:
            error=sub[model]-sub.requests
            delta=error.abs()-(sub.calendar-sub.requests).abs()
            sums=delta.groupby(days).sum().to_numpy()
            low,high=np.quantile(sums[take].sum(axis=1)/counts[take].sum(axis=1),[.025,.975])
            rows.append([label,model,len(counts),sub.hour.nunique(),len(sub),error.abs().mean(),
                         np.sqrt((error**2).mean()),delta.mean(),low,high])
    scores=pd.DataFrame(rows,columns="sample model days hours n mae rmse delta_mae ci_low ci_high".split())
    scores.to_csv(HERE/"forecast_scores.csv",index=False)
    return scores

if __name__=="__main__":
    print(evaluate(predict()).round(5).to_string(index=False))
