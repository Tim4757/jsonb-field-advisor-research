# Выбор полей JSON-документов для вынесения в отдельные столбцы на основе анализа нагрузки

Тимур Алмакаев · СПбГУ · 2026 · Научный руководитель Е. Г. Михайлова

[Курсовая работа](report/main.pdf) · [Исходный текст LaTeX](report/body.tex) · [Снимок OpenAlex](https://github.com/Tim4757/jsonb-field-advisor-research/releases/tag/openalex-20261007)

Прототип выбирает до трёх хранимых столбцов PostgreSQL из восьми JSON-путей. Он учитывает частоту шаблонов SQL, время чтения, размер таблицы и время четырёх операций записи. Пример запроса и его преобразования приведён в разделе 3 отчёта.

## Результаты

На 2 000 публикациях сравнивались 93 набора полей, четыре профиля и пять вариантов ограничений. На параметрах подбора жадный поиск совпал с минимумом в 19 из 20 сценариев, частотный в 18. При переносе на 49 987 публикаций поля фиксировались. Декабрьская серия повторяет только измерения записи для трёх схем.

| Материалы | Содержание |
| --- | --- |
| [Алгоритм](json_advisor/extended.py) | Отбор, перебор, проверка и масштабирование |
| [Разбор SQL](json_advisor/core.py) | Реестр полей и преобразование дерева запроса |
| [Сценарии](results/extended/scenarios.json) | Выбранные поля, ограничения и ускорения |
| [Сравнение индексов](results/index_control/results.json) | Времена, размеры и планы |
| [Повторные измерения](results/stability) | Три серии по 11 раундов с пересозданием таблиц |
| [Тесты](tests) | Проверки SQL, индексов и методов отбора |

## Проверка без базы

В корне проекта выполните `python -m json_advisor.check_stability` на Python 3.12. Проверка пересчитывает 396 времён операций в суммы медиан и сверяет итоговую таблицу с LaTeX. Для полной проверки скачайте [снимок из открытого релиза](https://github.com/Tim4757/jsonb-field-advisor-research/releases/tag/openalex-20261007) в data без распаковки. В архиве исходников GitHub этого файла нет. Метаданные OpenAlex распространяются по CC0. Точные параметры и SHA-256 находятся в [манифесте](data/manifest.json).

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
~~~

Перед проверкой скачайте файл openalex_works.jsonl.gz из указанного релиза и положите в data, не распаковывая. Через GitHub CLI это можно сделать из корня проекта.

~~~powershell
gh release download openalex-20261007 --repo Tim4757/jsonb-field-advisor-research --pattern openalex_works.jsonl.gz --dir data
~~~

Теперь выполните `python -m json_advisor.verify_submission`. Команда проверяет снимок, октябрьские измерения и сохранённый результат тестов. Для запуска самих тестов требуется отдельная база.

## Новый эксперимент

Пример для PowerShell и PostgreSQL 17.2. Используйте пустой исследовательский кластер. В схеме research пересоздаются экспериментальные таблицы. Введите новый пароль роли json_research при инициализации и повторите его для подключения.

~~~powershell
$bin = 'C:\Program Files\PostgreSQL\17\bin'
New-Item -ItemType Directory -Force work | Out-Null
& "$bin\initdb.exe" -D work/pg -U json_research -A scram-sha-256 -W -E UTF8 --locale=C
& "$bin\pg_ctl.exe" -D work/pg -l work/pg.log -o '-p 55487 -h 127.0.0.1' -w start
$env:JSON_ADVISOR_DSN='host=127.0.0.1 port=55487 user=json_research dbname=postgres'
$env:PGPASSWORD = [System.Net.NetworkCredential]::new('',(Read-Host 'Пароль' -AsSecureString)).Password
python -m json_advisor.bootstrap
python -m pytest -q
Rename-Item results/stability stability_december
python -m json_advisor.stability
~~~

Сопоставьте новые файлы block1.json … block3.json с каталогом stability_december. Для проверки таблицы отчёта верните в stability декабрьские файлы, предварительно сохранив новые под другим именем. Для повторения двух октябрьских серий предусмотрены отдельные пути.

~~~powershell
python -m json_advisor.extended --stage all --output results/reproduction/extended
python -m json_advisor.index_control --output results/reproduction/index_control
& "$bin\pg_ctl.exe" -D work/pg -m fast -w stop
Remove-Item Env:PGPASSWORD
~~~

Результаты зависят от стенда и состояния кэша. Время операций измеряется до ROLLBACK без стоимости COMMIT. Запросы заданы исследователем. Измерения относятся к одному клиенту.

## Сборка отчёта

В каталоге report выполните `tectonic main.tex` или запустите XeLaTeX дважды для каждого файла. Требуются Times New Roman, Arial и Consolas. Сохраните соседний каталог results с иллюстрациями. Основной текст находится в body.tex. При новых измерениях итоговые таблицы в LaTeX обновляются вручную.

Использован [шаблон матмеха СПбГУ](https://github.com/spbu-se/matmex-diploma-template/tree/4817f977f31c96b041a55dfed3e41cbd3e7f64a0) с адаптацией шрифтов и набора пакетов для Tectonic. Лицензия шаблона лежит в report/LICENSE.CC0.

## Прикладная веб-версия

[JSONB Advisor](https://github.com/Tim4757/jsonb-advisor) позволяет просмотреть сохранённый пример и измерить модельные GROUP BY на собственной локальной таблице. Его измерения отличаются от исследовательского протокола этого репозитория.
