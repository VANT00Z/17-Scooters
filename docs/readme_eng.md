# 17/Scooters

[🇷🇺](/README.md)

> Repository for the Data Analysis specialization project at **Yandex Lyceum**.

## Goal

Determine whether dynamic pricing can increase service revenue and improve scooter availability.

## Technologies

* **Python 3.12+** — primary programming language
* **Pandas** — data manipulation, cleaning, and tabular/descriptive analysis

## Project Links

- [Github](https://github.com)
- [Google drive](https://google.com)
- [Dashboard (DataLens)](https://datalens.yandex)

> If the online version of the dashboard is not working, see [README](/dashboard/README.md)

## Repository Structure

```text
..
├── analysis_tables/                         # Tables with analysis results
├── dashboard/                               # Dashboard files and configurations
├── data/                                    # All project data (tables)
│   ├── cleaned/                             # Cleaned data
│   ├── other/                               # Additional data
│   └── raw/                                 # Raw (unprocessed) data
├── docs/                                    # Project documentation
├── pycode/                                  # Python scripts and analysis notebooks
│   ├── data_preparation.ipynb               # Data preparation and cleaning
│   ├── descriptive_analysis.ipynb           # Exploratory/descriptive data analysis
│   ├── final_report_analysis.ipynb          # Analysis for the final report
│   ├── hypothesis_analysis.ipynb            # Product hypothesis testing
│   ├── hypothesis_shortage_analysis.ipynb   # Shortage hypothesis analysis
│   ├── main.ipynb                           # Main working notebook
│   ├── pricing_pilots.py                    # Pricing pilots calculation module
│   ├── rebalancing_pilot.py                 # Rebalancing pilot module
│   ├── report_pipeline.py                   # Report generation pipeline
│   └── return_bonus.py                      # Return bonus calculation module
├── report_tables/                           # Final tables for reports
├── .gitattributes
├── .gitignore
├── README.md
└── requirements.txt                         # Project dependencies
```

## How to Run

1. **Clone the repository:**
   ```bash
   git clone https://github.com
   ```

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Launch the [main (Jupyter) notebook](/pycode/main.ipynb):**
   ```bash
   jupyter notebook pycode/main.ipynb
   ```

### Or run the files step-by-step

The main execution flow in `pycode/` goes through the following files:

1. [data_preparation.ipynb](/pycode/data_preparation.ipynb) loads raw CSVs from `data/raw/`, cleans and organizes trips, weather, hourly zones, and the zone directory, then saves intermediate results to `data/cleaned/` and `data/other/`.
2. [descriptive_analysis.ipynb](/pycode/descriptive_analysis.ipynb) performs descriptive analysis on the raw tables, checks IQR bounds, duplicates, missing values, and currency discrepancies, and then generates verified tables in `analysis_tables/`.
3. [hypothesis_analysis.ipynb](/pycode/hypothesis_analysis.ipynb) loads the prepared tables and tests product hypotheses regarding dynamic pricing and scooter availability.
4. [hypothesis_shortage_analysis.ipynb](/pycode/hypothesis_shortage_analysis.ipynb) separately analyzes shortage recurrence and compiles data to inform decisions on a rebalancing pilot.
5. [final_report_analysis.ipynb](/pycode/final_report_analysis.ipynb) consolidates the results into the final analysis. It calls `report_pipeline.prepare()` and `report_pipeline.stock_balance()` to build final datasets, as well as functions from `pricing_pilots.py` to forecast availability and calculate tariff proposals.
6. Auxiliary executable modules can be run separately:
   - `python pycode/report_pipeline.py --out report_tables` — generates final tables from `analysis_tables/`;
   - `python pycode/pricing_pilots.py` — reproduces forecast calculations and pilot pricing rules;
   - `python pycode/rebalancing_pilot.py history --reserves 5 8 10 --loads 4 6 8` — evaluates rebalancing pilot feasibility;
   - `python pycode/return_bonus.py demo` — demonstrates return bonus calculation.

`main.ipynb` is a unified working notebook: it replicates data preparation, descriptive analysis, and the final calculation block, making it convenient for viewing the entire project sequentially from top to bottom.
