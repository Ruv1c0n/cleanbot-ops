<div align="center">

# cleanbot-ops

Android console for industrial cleaning robot fleets — live telemetry, remote commands, schedules &amp; stats. Kotlin • Jetpack Compose • Ktor • WebSocket. Includes a digital-twin simulator.

## Операционная консоль для парка промышленных клининговых роботов

![Kotlin](https://img.shields.io/badge/Kotlin-1.9-7F52FF)
![Jetpack Compose](https://img.shields.io/badge/Jetpack_Compose-UI-4285F4)
![Ktor](https://img.shields.io/badge/Ktor-server_/_client-087FA5)
![License](https://img.shields.io/badge/license-MIT-green)

Живая телеметрия · Удалённые команды · Расписания · История уборок

</div>

---

## 📖 О проекте

Идея выросла из реальной эксплуатации промышленных клининговых роботов: оператору нужно единое окно, в котором видно состояние каждой машины в парке и откуда можно отдать команду или поправить расписание — не подходя к роботу и не открывая панель на месте.

**cleanbot-ops** — MVP такой консоли: Android-приложение с телеметрией в реальном времени, удалённым управлением, расписаниями, историей сессий и инженерным меню.

Вместо реального железа в репозиторий входит **симулятор — цифровой двойник робота**: Ktor-сервер, моделирующий поведение машины конечным автоматом и раздающий телеметрию по WebSocket. Разработка и тестирование клиентских приложений на цифровом двойнике — стандартная индустриальная практика; интерфейс обмена спроектирован так, чтобы вместо симулятора можно было подставить реальный источник данных.

> Проект выполнен в рамках курса **«Современные технологии в программировании»**.

## ✨ Возможности

| Модуль | Что умеет |
| ------ | --------- |
| **Парк роботов** | список машин: состояние, заряд, бейдж ошибок |
| **Дашборд робота** | состояние, заряд, прогресс уборки, конкретизация ошибок |
| **Команды** | запустить уборку · пауза · продолжить · прервать (с возвратом на станцию) · вернуть домой |
| **Расписания** | просмотр и редактирование расписания уборок; в назначенное время симулятор стартует уборку сам |
| **Сессии и статистика** | история уборок за период, агрегированная статистика, график |
| **Карта и планы** | план помещения, зоны уборки, позиция робота; предпросмотр плана на карте |
| **Редактор планов** | зоны плана тапами по сетке |
| **Офлайн-кэш** | телеметрия и сессии хранятся локально (Room), доступны без сети |
| **Онбординг** | пошаговое знакомство при первом запуске: что это, как подключиться к симулятору, что умеет |
| **Настройки приложения** | адрес сервера доступен в любой момент (в том числе офлайн): валидация, статус соединения, переподключение; адрес сохраняется между запусками |
| **Инженерное меню** | настройки робота (имя робота), журнал событий |
| **Push-уведомления** | уведомления об ошибках роботов |
| **Темы** | тёмная и светлая темы, Material You dynamic color (Android 12+) |

## 🖼 Скриншоты

Живой прогон: симулятор + приложение на эмуляторе (Pixel 10 Pro XL, API 37). Кадры — в [`docs/screenshots/`](docs/screenshots).

<table>
  <tr>
    <td align="center"><img src="docs/screenshots/01-fleet.png" width="260" alt="Парк роботов"/><br><sub><b>Парк роботов</b> — состояния и заряд</sub></td>
    <td align="center"><img src="docs/screenshots/02-dashboard.png" width="260" alt="Дашборд"/><br><sub><b>Дашборд</b> — уборка в реальном времени</sub></td>
    <td align="center"><img src="docs/screenshots/03-map.png" width="260" alt="Карта"/><br><sub><b>Карта</b> — план, зоны, позиция робота</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/04-plan-preview.png" width="260" alt="Предпросмотр плана"/><br><sub><b>Предпросмотр плана</b> — маршрут перед стартом</sub></td>
    <td align="center"><img src="docs/screenshots/05-plan-editor.png" width="260" alt="Редактор планов"/><br><sub><b>Редактор планов</b> — зоны тапами по сетке</sub></td>
    <td align="center"><img src="docs/screenshots/06-schedule.png" width="260" alt="Расписание"/><br><sub><b>Расписание</b> — автозапуск уборок</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/07-sessions.png" width="260" alt="Сессии"/><br><sub><b>Сессии</b> — история уборок</sub></td>
    <td align="center"><img src="docs/screenshots/08-stats.png" width="260" alt="Статистика"/><br><sub><b>Статистика</b> — агрегаты и график по дням</sub></td>
    <td align="center"><img src="docs/screenshots/09-engineering.png" width="260" alt="Инженерное меню"/><br><sub><b>Инженерное меню</b> — настройки и журнал</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/10-notification.png" width="260" alt="Push-уведомление"/><br><sub><b>Push-уведомление</b> — авария робота</sub></td>
    <td align="center"><img src="docs/screenshots/11-error-state.png" width="260" alt="Конкретизация ошибки"/><br><sub><b>Ошибка</b> — конкретизация и сброс</sub></td>
    <td align="center"><img src="docs/screenshots/12-dark-theme.png" width="260" alt="Тёмная тема"/><br><sub><b>Тёмная тема</b> — Material You, dynamic color</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/13-offline.png" width="260" alt="Оффлайн-стейт"/><br><sub><b>Оффлайн-стейт</b> — понятное состояние и «Повторить»</sub></td>
    <td align="center"><img src="docs/screenshots/14-onboarding.png" width="260" alt="Онбординг"/><br><sub><b>Онбординг</b> — 3 шага при первом запуске</sub></td>
    <td align="center"><img src="docs/screenshots/15-onboarding-connect.png" width="260" alt="Онбординг: подключение"/><br><sub><b>Подключение</b> — адрес симулятора на шаге 2</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/17-offline-settings.png" width="260" alt="Офлайн и настройки"/><br><sub><b>Офлайн</b> — «Повторить» и «Настройки» в один тап</sub></td>
    <td align="center"><img src="docs/screenshots/18-settings.png" width="260" alt="Настройки"/><br><sub><b>Настройки</b> — адрес сервера, статус, переподключение</sub></td>
    <td></td>
  </tr>
</table>

## 🏗 Архитектура

```text
┌─────────────────────────┐                           ┌──────────────────────────┐
│      app (Android)      │   WebSocket (телеметрия)  │     simulator (Ktor)     │
│                         │ ◄───────────────────────  │                          │
│  Jetpack Compose        │                           │  конечный автомат (FSM)  │
│  MVVM + StateFlow       │   REST (команды, CRUD)    │  телеметрия ~1 Гц        │
│  Ktor WS-клиент         │ ───────────────────────►  │  REST API                │
└─────────────────────────┘                           └──────────────────────────┘
```

```text
cleanbot-ops/
├── app/          # Android-клиент: Compose + MVVM + Ktor-клиент
├── simulator/    # Ktor-сервер: FSM роботов, телеметрия, REST, журнал
├── docs/         # спецификация протокола обмена
└── README.md
```

### Поведение робота — конечный автомат

Каждый робот в симуляторе — детерминированная машина состояний. Команда, недопустимая в текущем состоянии, отклоняется с кодом `ILLEGAL_STATE` — как и на реальном устройстве.

| Текущее состояние | Событие | Следующее состояние |
| ----------------- | ------- | ------------------- |
| `IDLE` | `start` | `CLEANING` |
| `IDLE` | `return_home` | `RETURNING` |
| `CLEANING` | `pause` | `PAUSED` |
| `PAUSED` | `resume` | `CLEANING` |
| `CLEANING` / `PAUSED` | `abort` / `return_home` | `RETURNING` |
| `RETURNING` | `docked` | `CHARGING` |
| `CHARGING` | `battery_full` | `IDLE` |
| любое, кроме `ERROR` | `fault` | `ERROR` |
| `ERROR` | `reset` | `IDLE` |

## 🔌 Протокол обмена

Полная спецификация — [`docs/protocol.md`](docs/protocol.md).

**Телеметрия** (WebSocket, пуш ~раз в секунду, по всем роботам):

```json
{
  "robotId": "cleanbot-02",
  "timestamp": "2026-09-05T14:32:11Z",
  "state": "CLEANING",
  "battery": 63,
  "progress": 0.42,
  "position": { "x": 12, "y": 4 },
  "error": null
}
```

**Команда** (REST, `POST /robots/{id}/commands`):

```json
{ "command": "PAUSE", "requestId": "b1c2d3e4" }
```

Ответ: `{ "accepted": true, "requestId": "b1c2d3e4" }` либо `{ "accepted": false, "reason": "ILLEGAL_STATE" }`.

**Коды ошибок робота:** `STUCK`, `BRUSH_JAMMED`, `TANK_FULL`, `SENSOR_FAULT`, `LOW_BATTERY`.

## 🚀 Запуск

**Требования:** JDK 17+, актуальная Android Studio, Android SDK.

```bash
# 1) Симулятор (порт по умолчанию 8080, переопределяется переменной SIMULATOR_PORT)
./gradlew :simulator:run

# 2) Приложение — открыть корень репозитория в Android Studio → Run
#    либо из консоли:
./gradlew :app:installDebug
```

Если порт 8080 занят (например, Docker Desktop), задайте другой:

```bash
SIMULATOR_PORT=8081 ./gradlew :simulator:run
```

и укажите этот порт в адресе симулятора в инженерном меню приложения.

**Адрес симулятора** задаётся в инженерном меню приложения:

| Где запускается приложение | Адрес симулятора |
| -------------------------- | ---------------- |
| Android-эмулятор | `ws://10.0.2.2:8080` (`10.0.2.2` — loopback хост-машины) |
| Физическое устройство | `ws://<IP-компьютера-в-той-же-сети>:8080` |

## 🤖 Лабораторная 3: агент с контекстом и памятью

CLI-агент (`agent/agent.py`) поверх OpenAI-совместимого API: инструменты (`list_files`,
`read_file`, `write_file`, `search_docs`, `add_task`, `list_tasks`), персистентные сессии,
бюджет контекста с усечением (trim) или суммаризацией старого хвоста, поиск по документации
проекта и fallback на онлайн-модель, если локальная Ollama недоступна.

**Запуск с нуля:**

```bash
cd agent
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt   # Linux/macOS: .venv/bin/pip
cp .env.example .env                            # заполнить ключи

# локальная модель через Ollama (по умолчанию):
ollama serve                                    # в отдельном терминале
ollama pull gpt-oss:latest

PYTHONIOENCODING=utf-8 .venv/Scripts/python agent.py --session mysession
```

**Флаги:**

| Флаг | Что делает | По умолчанию |
| ---- | ---------- | ------------ |
| `--session <id>` | история диалога хранится в `agent/sessions/<id>.json` (переживает перезапуск) | `default` |
| `--strategy trim\|summarize` | что делать со старым хвостом при превышении бюджета: удалять целиком или сжимать в «память диалога» | `trim` |
| `--budget N` | бюджет контекста в «условных токенах» (`len/4` по сообщениям + tools) | `6000` |

**Структура:**

- `agent/sessions/` — файлы сессий `<id>.json` (в git не попадают);
- `agent/workspace/` — песочница агента: `docs/` — корпус для `search_docs`, `tasks.json` — список задач;
- `agent/LAB3.md` — отчёт по лабораторной (шаги, логи прогонов, наблюдения);
- `agent/log_*.txt` — вшитые в отчёт логи сквозных прогонов;
- переменные окружения: `BASE_URL`, `API_KEY`, `MODEL` — основная модель; `FALLBACK_BASE_URL`,
  `FALLBACK_API_KEY`, `FALLBACK_MODEL` — запасная онлайн-модель (см. `.env.example`).

Выход из агента — `exit`. Тесты контекстной логики: `cd agent && .venv/Scripts/python -m pytest test_agent.py`.

## 🔌 Лабораторная 5: MCP-сервер инструментов

Инструменты документации вынесены в отдельный **MCP-сервер** `agent/docs_server.py`
(официальный SDK `mcp` 2.x, транспорт stdio). Один и тот же сервер подключается к двум
клиентам: стороннему агенту OpenCode и собственному агенту из лаб. 2–4 (`agent/agent_mcp.py`).

**Что на сервере:**

| Тип | Имя | Что делает |
| --- | --- | ---------- |
| Инструмент (чтение) | `search_docs(query, limit=3)` | keyword-поиск по `workspace/docs/` (логика лаб. 3–4, рамка-конверт и санитайзер на месте) |
| Инструмент (чтение) | `read_doc(name)` | текст одного файла документации (до 4000 символов) |
| Инструмент (запись) | `add_note(title, text)` | заметка в `workspace/notes/`, за пределы папки не пишет |
| Ресурс | `docs://index` | список файлов docs с первым заголовком каждого |
| Шаблон ресурса | `docs://files/{name}` | содержимое одного файла |
| Промпт | `answer_with_sources(question)` | шаблон «сначала search_docs, ответ строго по найденному с [файл]» |

Выход инструмента за пределы своей папки (пути вида `../../…`) отклоняется с `isError: true`.

**Проверка сервера без модели** (MCP Inspector):

```bash
npx @modelcontextprotocol/inspector --cli <python> agent/docs_server.py --method tools/list
npx @modelcontextprotocol/inspector --cli <python> agent/docs_server.py --method tools/call --tool-name search_docs --tool-arg query=ILLEGAL_STATE
```

Веб-интерфейс: `mcp dev agent/docs_server.py` (нужен [uv](https://docs.astral.sh/uv/)).

**Подключение к OpenCode** (локальный stdio-сервер, пути — абсолютные: OpenCode запускает
сервер из своей рабочей папки, поэтому личные пути в git не коммитятся):

```bash
opencode mcp add docs -- <абсолютный путь к python> <абсолютный путь к agent/docs_server.py>
# например: opencode mcp add docs -- C:/Python314/python.exe D:/source/uni/clean-bot-ops/cleanbot-ops/agent/docs_server.py
```

Команда пишет сервер в `~/.config/opencode/opencode.json` (или в проектный `opencode.json`,
если опустить `--global`). В конфиге стоит явно выключить Code Mode, чтобы модель видела
инструменты напрямую, а не через JS-раннер:

```jsonc
{
  "mcp": {
    "servers": {
      "docs": {
        "type": "local",
        "command": ["<python>", "<...>/agent/docs_server.py"],
        "codemode": false
      }
    }
  }
}
```

После этого: `opencode mcp list` — статус connected; внутри OpenCode — `/mcps`. Права на
вызовы инструментов настраиваются в секции `permissions` (V2-формат, последнее совпавшее
правило побеждает — см. [документацию
OpenCode](https://opencode.ai/docs/permissions/)); по умолчанию там разрешено всё, поэтому
для пишущего инструмента стоит явно запросить подтверждение:

```jsonc
{
  "permissions": [
    { "action": "docs_add_note", "resource": "*", "effect": "ask" }
  ]
}
```

**Свой агент как MCP-клиент** — тот же цикл из лаб. 2–4 (сессии, бюджет контекста, лимит
шагов), но список инструментов берётся с MCP-сервера через `tools/list`, а вызовы идут через
`tools/call`:

```bash
cd agent
PYTHONIOENCODING=utf-8 python agent_mcp.py --session mcp1
```

Отчёт по лабораторной: [agent/LAB5.md](agent/LAB5.md).

## 👥 Лабораторная 6: команда агентов (supervisor + researcher + writer + critic)

Граф мультиагентной системы на LangGraph 1.x — `agent/multi_agent.py`:
researcher ищет факты через `search_docs` MCP-сервера из лаб. 5, writer пишет
ответ по заметкам, critic проверяет черновик (строгий JSON; проверка источников
падает закрыто и без модели), каждый воркер возвращается к supervisor. Порядок
задаёт правило (`MAX_ROUNDS`, `recursion_limit`) или LLM-супервизор, решающий
JSON-ом по сводке состояния (`--supervisor llm` / `SUPERVISOR_MODE=llm`,
бюджет `MAX_LLM_STEPS`, запрет одного воркера дважды подряд). Текст между
агентами передаётся в рамках-конверте — граница доверия, как выдача поиска.

```bash
cd agent
PYTHONIOENCODING=utf-8 python multi_agent.py "Как вывести робота из ошибки?"
PYTHONIOENCODING=utf-8 python multi_agent.py "..." --supervisor llm      # решает модель
PYTHONIOENCODING=utf-8 python multi_agent.py "..." --loop                # без LangGraph
PYTHONIOENCODING=utf-8 python lab6_compare.py --repeat 3                 # сравнение с агентом лаб. 5
PYTHONIOENCODING=utf-8 python lab6_experiments.py                        # шаг 6: зацикливание, испорченный телефон, инъекция
python -m pytest test_multi_agent.py test_lab6_compare.py -q             # 112 тестов на заглушке, без сети
```

Отчёт с мерками и экспериментами: [agent/LAB6.md](agent/LAB6.md).

## 🗺 Roadmap

### 1 Этап

- [x] Список роботов: состояние, заряд, бейдж ошибок
- [x] Дашборд робота: прогресс, конкретизация ошибок
- [x] Команды: start / pause / resume / abort / return_home / reset
- [x] Просмотр и редактирование расписаний
- [x] Инженерное меню: настройки, журнал событий
- [x] История сессий уборок

### 2 Этап

- [x] Статистика за период + график
- [x] Просмотр карты: план, зоны плана, позиция робота
- [x] Предпросмотр плана уборки на карте

### 3 Этап

- [x] Редактор планов (зоны тапами по сетке)
- [x] Офлайн-кэш телеметрии и сессий (Room)
- [x] Push-уведомления об ошибках

## ⚠️ Известные ограничения

- Симулятор хранит данные **в памяти**: перезапуск сбрасывает расписания и историю (она заново генерируется за последний месяц).
- Один пользователь, без авторизации и ролей — осознанное ограничение MVP.
- Вся телеметрия синтетическая: это цифровой двойник, а не реальные данные.

## 📄 Лицензия

Код распространяется по лицензии [MIT](LICENSE).
