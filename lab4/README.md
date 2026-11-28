# Лабораторная работа № 4. Вариант 6
## Робастный непараметрический анализ по Тьюки (IQR) на базе Apache Kafka и Python

Распределённая потоковая аналитика телеметрии в реальном времени: генератор
событий публикует JSON-телеметрию в топик `metrics.stream` брокера Apache Kafka,
клиентское приложение на PySide6 читает поток в отдельном потоке исполнения и
непрерывно вычисляет робастные статистики по Тьюки в скользящем окне.

## Архитектура

```
┌──────────────────────── Windows Server 2022 ─────────────────────────┐
│  Apache Kafka (инсталляция лаб. №3, C:\Kafka, служба ApacheKafka)     │
│  топик metrics.stream, 1 партиция                                    │
│        ▲                                                             │
│        │ Producer (JSON, 10 сообщ/с)                                │
│  backend/stream_generator.py                                         │
└────────┼─────────────────────────────────────────────────────────────┘
         │ PLAINTEXT TCP 9092
┌────────▼─────────────────────────────────────────────────────────────┐
│ Arch Linux — lab4_analytics (фронтенд, PySide6)                      │
│                                                                      │
│  KafkaStreamWorker          StreamSnapshot          MetricsDashboard │
│  (фоновый поток)    ──►     (снимок буфера)   ──►   Window (UI-поток) │
│  KafkaConsumer,             deque(maxlen) +          QTimer 150 мс:  │
│  consumer_timeout_ms=1000   threading.Lock           • график        │
│                                                      • боксплот     │
│  analytics_engine: скользящая медиана W=31,          • карточки      │
│  квартили Q1/Q2/Q3, IQR, границы Тьюки,              • индикатор     │
│  маска выбросов                                        аварии       │
└──────────────────────────────────────────────────────────────────────┘
```

Разделение потоков исполнения обязательное (см. контрольный вопрос №4): блокирующий
`poll()` брокера выполняется в фоновом потоке `KafkaStreamWorker`, а отрисовка —
в главном потоке Qt по таймеру, поэтому интерфейс не «замирает».

## Состав проекта

```
lab4/
├── backend/                  # бекенд: генератор потока событий (сервер)
│   ├── config.py             # брокер, топик, интервал, вероятность аномалий
│   ├── stream_generator.py   # Producer: непрерывная публикация телеметрии
│   └── requirements.txt
└── lab4_analytics/           # фронтенд: аналитический клиент (Arch Linux)
    ├── config.py             # брокер, топик, group.id, окно W, тайминги UI
    ├── consumer_worker.py    # поток чтения Kafka + потокобезопасный буфер
    ├── analytics_engine.py   # математика варианта 6 (чистые функции numpy)
    ├── main_ui.py            # окно PySide6 + встроенный matplotlib
    └── requirements.txt
```

## Математический аппарат (вариант 6)

По скользящему окну последних `W = 31` отсчётов (расчёт начинается при `N ≥ W`):

| Величина | Формула |
| --- | --- |
| Скользящая медиана (сглаживание) | `med_t = median(x[t-W+1 .. t])` |
| Квартили | `Q1` (25%), `Q2 = med` (50%), `Q3` (75%) |
| Интерквартильный размах | `IQR = Q3 − Q1` |
| Границы Тьюки | `lower = Q1 − 1.5·IQR`, `upper = Q3 + 1.5·IQR` |
| Выброс | `x_t < lower` или `x_t > upper` |

Всё считается векторизованно в numpy (`sliding_window_view` + `median`/`quantile`
по осям). На графике строится не только текущее окно, но и «бегущий» коридор
границ по всей видимой истории, поэтому выбросы подсвечиваются в момент своего
появления. Боксплот (`whis=1.5` — усы Тьюки) перерисовывается каждые 150 мс.

Требования к UI из методички выполнены так: шапка — статус подключения, адрес
брокера, окно W, задержка доставки и частота потока; панель метрик — текущее
значение, медиана, квартили, IQR, обе границы, счётчик выбросов; график — сырой
сигнал, медианная кривая, коридор нормы и маркеры выбросов контрастного цвета;
индикатор аварии — цветной бейдж «НОРМА / АНОМАЛИЯ» по последней точке.

## Требования

* Python **3.12** (проверено на 3.12.16; библиотека `kafka-python` 2.0.2 на
  3.12 не работает — используется форк `kafka-python-ng`, как рекомендует методичка);
* Apache Kafka из лабораторной №3 (Windows Server 2022, `C:\Kafka`, служба
  `ApacheKafka`, режим KRaft);
* сервер и клиент должны быть синхронизированы по NTP — задержка доставки
  считается как разность часов `t_получения − timestamp_сообщения`.

---

## Развёртывание сервера (Windows Server 2022: брокер + бекенд)

Все команды PowerShell выполняются **от имени Администратора**.

### 1. Сетевой доступ к брокеру (если в лаб. №3 брокер остался на localhost)

```powershell
ipconfig
# Запишите IPv4-адрес сервера, например 192.168.1.105
```

В `C:\Kafka\config\kraft\server.properties` проверьте слушатели (контроллер
остаётся на localhost, брокер принимает внешние подключения):

```properties
listeners=PLAINTEXT://0.0.0.0:9092,CONTROLLER://localhost:9093
advertised.listeners=PLAINTEXT://192.168.1.105:9092
```

Откройте порт и перезапустите службу:

```powershell
New-NetFirewallRule -DisplayName "Kafka-Broker-9092" -Direction Inbound -LocalPort 9092 -Protocol TCP -Action Allow -Profile Any
Restart-Service ApacheKafka
```

### 2. Топик metrics.stream (одна партиция — для режима вещания fan-out)

```powershell
Set-Location "C:\Kafka"
.\bin\windows\kafka-topics.bat --bootstrap-server localhost:9092 --create --topic metrics.stream --partitions 1 --replication-factor 1
.\bin\windows\kafka-topics.bat --bootstrap-server localhost:9092 --list
```

### 4. Бекенд — генератор потока

Скопируйте каталог `backend` на сервер, например в `C:\Lab4\backend`, затем:

```powershell
Set-Location "C:\Lab4\backend"
py -3.12 -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt
```

В `config.py` бекенда укажите брокера. Так как генератор работает на той же
машине, что и брокер, остаётся `localhost:9092`. Запуск:

```powershell
.\.venv\Scripts\python.exe stream_generator.py
```

Проверка, что события реально публикуются (в отдельном окне PowerShell):

```powershell
Set-Location "C:\Kafka"
.\bin\windows\kafka-console-consumer.bat --bootstrap-server localhost:9092 --topic metrics.stream --max-messages 5
```

Автозапуск генератора после перезагрузки (по желанию, вместо ручного запуска):

```powershell
$action = New-ScheduledTaskAction -Execute "C:\Lab4\backend\.venv\Scripts\python.exe" -Argument "stream_generator.py" -WorkingDirectory "C:\Lab4\backend"
$trigger = New-ScheduledTaskTrigger -AtStartup
Register-ScheduledTask -TaskName "Lab4-StreamGenerator" -Action $action -Trigger $trigger -RunLevel Highest
```

---

## Развёртывание клиента (Arch Linux)

Системный Python в Arch новее 3.12, поэтому ставим CPython 3.12 через `uv`
(пакет есть в официальных репозиториях). Альтернативы — AUR-пакет `python312`
или `pyenv`.

```bash
sudo pacman -Syu
sudo pacman -S --needed uv
uv python install 3.12
```

Системные библиотеки для PySide6 (на десктопе обычно уже есть):

```bash
sudo pacman -S --needed libglvnd libxkbcommon libxcb fontconfig
```

Приложение (каталог `lab4_analytics`), например в `~/lab4/lab4_analytics`:

```bash
cd ~/lab4/lab4_analytics
uv venv --python 3.12 .venv          # окружение именно на 3.12
source .venv/bin/activate
uv pip install -r requirements.txt
python --version                     # Python 3.12.x
```

В `config.py` клиента укажите IP-адрес сервера из шага 1:

```python
BOOTSTRAP_SERVERS = ["192.168.1.105:9092"]
```

Проверка доступности брокера и запуск:

```bash
nc -zv 192.168.1.105 9092            # должно быть: succeeded!
python main_ui.py
```

Синхронизация времени (задержка считается межмашинно):

```bash
sudo timedatectl set-ntp true
```

Примечание для Wayland: если окно не отрисовывается, запустите с
`QT_QPA_PLATFORM=xcb python main_ui.py`.

---

## Автономный режим (одна машина)

Брокер, генератор и клиент запускаются на `localhost:9092` — значения
`BOOTSTRAP_SERVERS` в обоих `config.py` уже соответствуют автономному режиму
по умолчанию. Порядок: брокер → `backend/stream_generator.py` →
`lab4_analytics/main_ui.py`.

## Распределённый режим бригады

Каждый клиент бригады получает полный поток независимо (Publish-Subscribe /
fan-out), потому что смещения фиксируются **на группу потребителей**: пока
`group.id` у клиентов разные, каждый читает все сообщения топика с одной
партицией. По методичке используйте `group-variant-N`; для варианта 6 в
`config.py` уже задано `group-variant-6`.

## Конфигурационные параметры

`backend/config.py`:

| Параметр | По умолчанию | Смысл |
| --- | --- | --- |
| `BOOTSTRAP_SERVERS` | `["localhost:9092"]` | адрес брокера |
| `TOPIC_NAME` | `"metrics.stream"` | топик публикации |
| `DEVICE_ID` | `"sensor_kraft_01"` | идентификатор источника |
| `MESSAGE_INTERVAL_SECONDS` | `0.1` | период событий (10 Гц) |
| `ANOMALY_PROBABILITY` | `0.02` | вероятность спорадического выброса |

`lab4_analytics/config.py`:

| Параметр | По умолчанию | Смысл |
| --- | --- | --- |
| `BOOTSTRAP_SERVERS` | `["localhost:9092"]` | адрес брокера (в бригаде — IP сервера) |
| `TOPIC_NAME` | `"metrics.stream"` | топик чтения |
| `CONSUMER_GROUP_ID` | `"group-variant-6"` | группа потребителя |
| `VALUE_FIELD` | `"value_primary"` | анализируемое поле сообщения |
| `SLIDING_WINDOW_SIZE` | `31` | окно W медианного фильтра и квартилей |
| `CONSUMER_BUFFER_SIZE` | `500` | ёмкость кольцевого буфера точек |
| `PLOT_HISTORY_SIZE` | `200` | сколько последних точек отрисовывается |
| `LATENCY_HISTORY_SIZE` | `20` | окно усреднения задержки |
| `UI_REFRESH_INTERVAL_MS` | `150` | период перерисовки интерфейса |

## Проверенные версии

Python 3.12.16; kafka-python-ng 2.2.3; numpy 2.5.5; matplotlib 3.11.2;
PySide6 6.12.0. Математическое ядро проверено автотестами против эталонных
формул; интерфейс — отрисовкой во всех состояниях (накопление данных,
норма, аномалия).
