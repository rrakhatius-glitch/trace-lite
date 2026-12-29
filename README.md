# TRACE Lite

Система анализа банковских операций: находит подозрительные связи, показывает возможные маршруты средств и помогает провести расследование до отчёта. Работает на вашем компьютере в браузере.

**[Открыть демо в браузере](https://rrakhatius-glitch.github.io/trace-lite/demo/)** · [Презентация](https://rrakhatius-glitch.github.io/trace-lite/) · [Видео, 3 минуты](https://youtu.be/TotMor3bQVE) · [Слайды в PDF](presentation/TRACE_Lite.pdf)

![Обзор TRACE Lite](presentation/shots/overview.jpg)

## Запуск

Нужен Python 3.13.

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m trace_aml.web
```

На Linux и macOS вместо `.venv\Scripts\python` используйте `.venv/bin/python`. Приложение откроется на `http://127.0.0.1:8530` с конкурсным файлом `data/transactions.csv`. Свой CSV той же схемы можно открыть кнопкой «Загрузить CSV» или из командной строки:

```
.venv\Scripts\python -m trace_aml.web мой_файл.csv --port 8540 --cases папка_для_дел
```

Столбцы файла: `transaction_id, timestamp, sender_account, receiver_account, amount, channel, city, sender_account_age_days`.

## Что есть в приложении

| Раздел | Что делает | Код |
|---|---|---|
| Обзор | Показатели файла, график движения средств, очередь историй | `trace_aml/web`, `m03_quality.py` |
| Операции, Счета | Балл от 0 до 100 с формулой и проверками, фильтры, выгрузка `results.csv` | `trace_v9`, `scoring.py`, `m05_transaction.py`, `m06_account.py` |
| Сеть | Роли счетов, замкнутые цепочки, соседи на один и два перехода | `m08_network.py` |
| Маршруты | Возможный путь средств с границами суммы и другими вариантами | `m09_flow.py` |
| Признаки | Девять типологий с доводами за и против | `m10_scenarios.py` |
| Поведение | Изменение обычной суммы счёта | `m07_behavior.py` |
| Дела | Версии, доказательства, следующий вопрос, решение аналитика | `m12_evidence.py`, `m13_cases.py`, `m14_orchestrator.py` |
| Журнал и отчёты | История действий со связанными контрольными суммами, отчёты PDF и JSON | `case_log.py`, `m16_report.py` |
| Помощник | Ответы на вопросы со ссылками на операции и счета | `trace_aml/web/investigator.py` |

Сервер (`trace_aml/web/server.py`) написан на стандартной библиотеке Python и слушает только `127.0.0.1`. Экраны (`trace_aml/web/static`) написаны на обычном JavaScript без сборки. Экраны ничего не считают заново: все показатели приходят из модулей через `trace_aml/web/workspace.py`.

## Подключение Claude

Без ключа помощник подбирает ответ из результатов анализа по правилам. С ключом вопросы разбирает модель Claude: она вызывает десять инструментов чтения, а каждое утверждение перед показом сверяется с записями расчёта.

```
$env:ANTHROPIC_API_KEY = "ваш ключ"
.venv\Scripts\python -m trace_aml.web
```

- Ключ читается только из переменной среды, в файлы и браузер он не попадает.
- По умолчанию используется `claude-opus-5-6`; другую модель задаёт `TRACE_AI_MODEL`. Для `claude-opus-5-6` в организации должно быть включено хранение данных 30 дней.
- Номера счетов и операций передаются модели условными, файл целиком не отправляется.
- Помощник не может менять баллы, доказательства и дела.
- Подключение проверено тестами на имитации сервера API. Перед показом сделайте один запрос со своим ключом.

## Официальный результат

`results.csv` содержит два столбца, `transaction_id` и `risk_score`, и 1000 строк. Это утверждённая редакция 9, методология описана в `stage_c/METHODOLOGY_V9.md`, порядок проверки и защита файлов — в `docs/EDITION_9_GUIDE.md`.

```
(Get-FileHash results.csv -Algorithm SHA256).Hash
```

Должно получиться `80a5870691b8b260e8f5998a6d43f7f9e561ef5d3079aa57fc16c1616a6962d0`.

## Тесты

```
.venv\Scripts\python -m pip install -r requirements-dev.txt
$env:PYTHONPATH = ".;tests_aml"
.venv\Scripts\python -m pytest tests_aml/test_web_workspace.py tests_aml/test_web_investigator.py
.venv\Scripts\python -m pytest tests_aml tests_v9
```

Первая команда проверяет приложение, вторая — все модули.

## Как читать результаты

- Балл задаёт порядок проверки. Это не вероятность мошенничества и не доказательство вины.
- Маршрут показывает, что суммы и время сходятся. Прошли ли те же самые деньги, по выписке установить нельзя.
- Счёт — это номер, а не человек: сведений о владельцах в файле нет.
- Разметки в данных нет, поэтому точность не измерялась. Независимая слепая проверка ещё не выполнена.
- Данные синтетические.

## Презентация и ролик

Слайды: [presentation/TRACE_Lite.pdf](presentation/TRACE_Lite.pdf). Сценарий, инструкция для записи и сборка ролика: [presentation/video/README.md](presentation/video/README.md). Для пересборки нужны Node 22 или новее и Chrome.

## Лицензии шрифтов

IBM Plex и Onest распространяются по SIL Open Font License 1.1, тексты лежат в `trace_aml/web/static/fonts`.

## Сайт

Демо выполняет тот же код Python прямо в браузере, без сервера: файл с операциями не покидает компьютер, дела живут до закрытия вкладки. Собрать сайт: `python site/build.py`, готовые файлы лежат в ветке `gh-pages`.
