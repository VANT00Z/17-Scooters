# 17/Scooters

[🇺🇸](/docs/readme_eng.md)

> Репозиторий для проекта по специализации «Анализ данных» в **Яндекс Лицее**.

## Цель

Выяснить может ли динамическое ценообразование увеличить выручку сервиса и улучшить доступность самокатов.

## Технологии

* **Python 3.12+** — основной язык программирования
* **Pandas** — манипулирование данными, их очистка и табличный,описательный анализ

## Ссылки проекта

- [Github](https://github.com/VANT00Z/17-Scooters)
- [Google drive](https://drive.google.com/drive/folders/1FcxnwVKjC09CXefed9fIne4r1uqw4YUZ?usp=sharing)
- [Dashboard (DataLens)](https://datalens.yandex/j11nb8wfztm42?_share_link=public)

> Если не работает онлайн версия дашборда см. [README](/dashboard/README.md)

## Структура репозитория

```text
..
├── analysis_tables/                         # Таблицы с результатами анализа
├── dashboard/                               # Файлы и конфигурации дашборда
├── data/                                    # Все данные (таблицы) проекта
│   ├── cleaned/                             # Очищенные данные
│   ├── other/                               # Дополнительные данные
│   └── raw/                                 # Сырые (необработанные) данные
├── docs/                                    # Документация проекта
├── pycode/                                  # Python-коды и ноутбуки анализа
│   ├── data_preparation.ipynb               # Подготовка и очистка данных
│   ├── descriptive_analysis.ipynb           # Описательный анализ данных
│   ├── final_report_analysis.ipynb          # Анализ для финального отчета
│   ├── hypothesis_analysis.ipynb            # Проверка продуктовых гипотез
│   ├── hypothesis_shortage_analysis.ipynb   # Анализ гипотез дефицита
│   ├── main.ipynb                           # Основной рабочий ноутбук
│   ├── pricing_pilots.py                    # Модуль расчетов пилотов ценообразования
│   ├── rebalancing_pilot.py                 # Модуль пилота ребалансировки
│   ├── report_pipeline.py                   # Пайплайн формирования отчетов
│   └── return_bonus.py                      # Модуль расчета бонусов за возврат
├── report_tables/                           # Итоговые таблицы для отчетов
├── .gitattributes
├── .gitignore
├── README.md
└── requirements.txt                         # Зависимости проекта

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

3. **Запустите [исполнительный (jupyter) файл](/pycode/main.ipynb):**
   ```bash
   jupyter notebook pycode/main.ipynb
   ```

### Или выполните поэтапный запуск файлов

Основной поток запуска в `pycode/` проходит через следующие файлы:

1. [data_preparation.ipynb](/pycode/data_preparation.ipynb) загружает исходные CSV из `data/raw/`, очищает и систематизирует поездки, погоду, часовые зоны и справочник зон, после чего записывает промежуточные результаты в `data/cleaned/` и `data/other/`.
2. [descriptive_analysis.ipynb](/pycode/descriptive_analysis.ipynb) выполняет описательный анализ исходных таблиц, проверяет IQR-границы, дубликаты, пропуски и валютные несоответствия, а затем формирует проверенные таблицы в `analysis_tables/`.
3. [hypothesis_analysis.ipynb](/pycode/hypothesis_analysis.ipynb) загружает подготовленные таблицы и проверяет продуктовые гипотезы о динамическом ценообразовании и доступности самокатов.
4. [hypothesis_shortage_analysis.ipynb](/pycode/hypothesis_shortage_analysis.ipynb) отдельно анализирует повторяемость дефицита и формирует данные для решения о пилоте ребалансировки.
5. [final_report_analysis.ipynb](/pycode/final_report_analysis.ipynb) сводит результаты в итоговый анализ. Оно вызывает `report_pipeline.prepare()` и `report_pipeline.stock_balance()` для построения финальных выборок, а также функции из `pricing_pilots.py` для прогноза доступности и расчёта тарифных предложений.
6. Вспомогательные исполняемые модули запускаются отдельно:
   - `python pycode/report_pipeline.py --out report_tables` — формирует финальные таблицы из `analysis_tables/`;
   - `python pycode/pricing_pilots.py` — воспроизводит расчёт прогнозов и пилотных ценовых правил;
   - `python pycode/rebalancing_pilot.py history --reserves 5 8 10 --loads 4 6 8` — оценивает возможности пилота ребалансировки;
   - `python pycode/return_bonus.py demo` — демонстрирует расчёт бонуса за возврат.

`main.ipynb` является объединённым рабочим ноутбуком: он повторяет подготовку данных, описательный анализ и финальный расчётный блок, поэтому удобен для последовательного просмотра всего проекта сверху вниз.
