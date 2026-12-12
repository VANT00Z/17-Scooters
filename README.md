# 17/Scooters

[🇺🇸](/docs/readme_eng.md)

> Репозиторий для проекта по специализации «Анализ данных» в **Яндекс Лицее**.

## Цель

Выяснить может ли динамическое ценообразование увеличить выручку сервиса и улучшить доступность самокатов.

## Технологии

* **Python 3.15** — основной язык программирования
* **Pandas** — манипулирование данными, их очистка и табличный,описательный анализ

## Структура репозитория

```text
..
├── data/               # Все данные(таблицы) проекта
│   ├── cleaned/        # Очищенные данные
│   ├── other/          # Дополнительные данные
│   └── raw/            # Сырые (необработанные) данные
├── docs/               # Документация проекта
├── pycode/             # Python коды
├── .gitattributes
├── .gitignore
├── README.md
└── requirements.txt    # Зависимости проекта
```

## Как запустить

1. **Склонируйте репозиторий:**
   ```bash
   git clone https://github.com/VANT00Z/17-Scooters
   ```

2. **Установите зависимости:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Запустите [итоговый ноутбук](pycode/final_report_analysis.ipynb).**
   ```bash
   jupyter notebook pycode/final_report_analysis.ipynb
   ```

Ноутбук берёт за основу готовую очистку из `analysis_tables`. Скрипт применяет точечные правки по K17 и использует результат для воронки, прогноза и тарифных расчётов. Выполните ячейки сверху вниз. Проверенные результаты уже сохранены в ноутбуке. Итоговые CSV лежат в `report_tables`. Их можно пересобрать командой:

```bash
python pycode/report_pipeline.py --out ./report_tables
```

[Итоговый отчёт Word](docs/17-Scooters-report.docx) · [Код подготовки данных](pycode/report_pipeline.py)

### Ранние версии и прототипы

`analysis_tables` содержит ранее подготовленные таблицы и журналы проверки. `main.ipynb`, `data_preparation.ipynb`, `descriptive_analysis.ipynb`, `hypothesis_analysis.ipynb` и `test.ipynb` отражают этапы, которые привели к итоговому расчёту. Актуальные цифры отчёта берутся из итогового ноутбука. [Ранний отчёт](docs/analysis_report.md) · [Прототипы тарифных правил](docs/pricing_pilots.md)
