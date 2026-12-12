"""Сравнение одного агента и команды агентов (лаб. 6, шаг 5).

Один агент — цикл лаб. 5 (agent_mcp.run_agent_mcp: те же инструменты с
MCP-сервера, лимит MAX_STEPS). Команда — multi_agent.run_team. Оба работают
на одной модели и одном MCP-сервере; для каждого вопроса считаются вызовы
модели и токены (usage.prompt_tokens + usage.completion_tokens всех вызовов),
а ответ проверяется рубрикой: сколько ключевых фактов из docs названо и
сколько файлов-источников приведено.

Запуск (из папки agent/):
    python lab6_compare.py                 # 5 вопросов, по одному прогону на систему
    python lab6_compare.py --repeat 3      # по 3 прогона: модель случайна, среднее устойчивее
    python lab6_compare.py --questions 1,3 --only team     # дозапуск в тот же файл
    python lab6_compare.py --merge a.json b.json --out variants   # общая таблица вариантов
    python lab6_compare.py --rescore a.json b.json  # пересчёт оценок по текущей рубрике
Результат: log_lab6_compare.json (все ответы, трассы, числа) и таблица
формата из методички — log_lab6_compare.md. --only и --questions не стирают
остальное: в файле остаются системы и вопросы от прошлого запуска.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
import sys
import time
from functools import partial
from pathlib import Path

import anyio
import openai
from mcp import Client

import agent
import agent_mcp
import multi_agent as ma
from agent_mcp import SERVER, SYSTEM_PROMPT_MCP, to_openai
from context import CONTEXT_BUDGET, STRATEGY, docs_dir

# Вопросы к docs, ответ на которые лежит в 2+ файлах. Рубрика: «files» —
# файлы, где лежит ответ (нужно >= 2); «facts» — регулярные выражения (по
# нижнему регистру ответа): сколько ключевых утверждений из docs названо.
# Ни одно выражение не должно совпадать с самим вопросом: иначе ответ,
# который лишь пересказывает вопрос, получает очко задаром (находка ревью;
# закреплено тестом). {id} в пути — или реальный id, вроде cleanbot-01.
_ID = r"(?:\{id\}|\w[\w\-]*)"
QUESTIONS = [
    {"q": "Робот встал с ошибкой BRUSH_JAMMED во время влажной уборки. "
          "Как вернуть его в работу и что изменить в расписании?",
     "files": ["troubleshooting.md", "commands.md", "schedules.md", "protocol-rest.md"],
     "facts": [r"reset", r"idle", r"dry_sweep|сух", r"wet_mopping"]},
    {"q": "Как настроить запуск уборки каждый вторник в 09:30 и что произойдёт, "
          "если робот в этот момент будет заряжаться?",
     "files": ["schedules.md", "protocol-rest.md", "faq.md", "settings.md"],
     "facts": [r"put\s+`?/robots/" + _ID + r"/schedules",
               r"dayofweek[\"`']?\s*[=:]\s*[\"`']?2\b",
               r"time[\"`']?\s*[=:]\s*[\"`']?09:30", r"idle",
               r"пропущ|пропуск|не выполн", r"15\s*сек"]},
    {"q": "Нужно заменить план уборки робота. Как это сделать через API, какие "
          "ошибки возможны и когда новый план начнёт действовать?",
     "files": ["plan.md", "protocol-rest.md"],
     "facts": [r"put\s+`?/robots/" + _ID + r"/plan", r"20\s*[×x*]\s*14", r"\b400\b",
               r"\b404\b", r"следующ\w*\s+(start|запуск)"]},
    {"q": "Как получить историю уборок робота за период через API и что случится "
          "с этой историей и расписаниями при перезапуске симулятора?",
     "files": ["sessions.md", "protocol-rest.md", "faq.md"],
     "facts": [r"get\s+`?/robots/" + _ID + r"/sessions", r"\bfrom\b.*\bto\b", r"iso-?8601",
               r"startedat|старт", r"сбрасыва", r"заново", r"\b40\b|сорок"]},
    {"q": "Робот не выполняет команду PAUSE — отвечает отказом. По каким причинам "
          "это возможно и как узнать точную причину?",
     "files": ["commands.md", "protocol-rest.md", "settings.md", "troubleshooting.md"],
     "facts": [r"illegal_state", r"cleaning", r"paused|resume", r"/logs", r"requestid|reason"]},
]

SESSION = "lab6-compare"          # id сессии одного агента (история не сохраняется)
RETRIES = 2                       # повторов прогона после аварии модели
FAILURES: list[dict] = []         # аварии модели текущего запуска (для отчёта)
STEP_LIMIT = "Достигнут лимит шагов"   # так agent_mcp отвечает, когда шаги кончились


def score(answer: str, spec: dict) -> dict:
    """Ответ по рубрике: названные факты, файлы-источники из числа нужных и
    ссылки на файлы, которых нет в docs (выдуманные источники)."""
    low = ma.normalize(answer).lower()
    known = [p.name for p in docs_dir().glob("*.md")]
    cited = {name for name in known if name in low}
    return {"facts": sum(1 for pattern in spec["facts"] if re.search(pattern, low)),
            "facts_total": len(spec["facts"]),
            "files": sorted(cited),
            "files_wanted": [name for name in spec["files"] if name in cited],
            "foreign_files": sorted(set(re.findall(r"[\w\-]+\.md", low)) - set(known))}


# ---------- один агент (лаб. 5) ----------

def refuse_writes(name, args) -> str | None:
    """confirm_write для сравнительного прогона: тот же порог, что у
    настоящего (WRITE_TOOLS), но без input() — прогон не ждёт оператора.
    Отказ касается только пишущих инструментов: безусловный отказ закрывал
    агенту и search_docs, один агент оставался без документации (поймано по
    нулям одного агента в таблице живого прогона)."""
    if name not in agent_mcp.WRITE_TOOLS:
        return None
    return "ОТКАЗ: сравнительный прогон без оператора — запись запрещена"


def run_single(question: str) -> dict:
    """Один агент: ровно его цикл run_agent_mcp на свежей истории. Вызовы
    модели считает обёртка над agent_mcp.chat; сессия не пишется, пишущий
    инструмент add_note получает отказ без вопроса оператору (иначе прогон
    молча ждал бы ввода). Читающие инструменты проходят как обычно."""
    calls = []
    real_chat, real_save = agent_mcp.chat, agent_mcp.save_session
    real_confirm = agent_mcp.confirm_write

    def counting_chat(**kwargs):
        response = real_chat(**kwargs)
        usage = response.usage
        calls.append({"prompt": getattr(usage, "prompt_tokens", None) or 0,
                      "completion": getattr(usage, "completion_tokens", None) or 0,
                      "model": getattr(response, "model", None) or "?",
                      # сам запрос: копия сообщений (список дальше мутируется
                      # циклом агента) + имена инструментов из tools
                      "messages": [dict(m) for m in kwargs.get("messages", [])],
                      "tools": [t["function"]["name"] for t in kwargs.get("tools") or []]})
        return response

    agent_mcp.chat = counting_chat
    agent_mcp.save_session = lambda *a, **k: None
    agent_mcp.confirm_write = refuse_writes

    console, started = io.StringIO(), time.time()
    try:
        with contextlib.redirect_stdout(console):   # трасса шагов — в результат, не в консоль
            answer = anyio.run(single_agent, question)
    finally:
        agent_mcp.chat, agent_mcp.save_session = real_chat, real_save
        agent_mcp.confirm_write = real_confirm
    return {"answer": answer, "console": console.getvalue(),
            "seconds": round(time.time() - started, 1),
            "usage": {"calls": len(calls),
                      "prompt_tokens": sum(c["prompt"] for c in calls),
                      "completion_tokens": sum(c["completion"] for c in calls),
                      "by_role": {"agent": {"calls": len(calls),
                                            "prompt": sum(c["prompt"] for c in calls),
                                            "completion": sum(c["completion"] for c in calls)}},
                      "models": sorted({c["model"] for c in calls}),
                      # сами запросы: сообщения каждого вызова (растущая история)
                      "requests": [{"prompt": c["prompt"], "completion": c["completion"],
                                    "model": c["model"], "messages": c["messages"],
                                    "tools": c["tools"]} for c in calls]}}


async def single_agent(question: str) -> str:
    """Цикл одного агента на свежей истории (system + вопрос); инструменты —
    с MCP-сервера. История не читается и не пишется: прогон не зависит от
    того, что лежит в sessions/ (save_session подменён в run_single)."""
    async with Client(SERVER) as mcp:
        tools = [to_openai(t) for t in (await mcp.list_tools()).tools]
        messages = [{"role": "system", "content": SYSTEM_PROMPT_MCP},
                    {"role": "user", "content": question}]
        return await agent_mcp.run_agent_mcp(
            mcp, messages, tools, SESSION, STRATEGY, CONTEXT_BUDGET)


# ---------- команда (лаб. 6) ----------

def run_team(question: str, mode: str, search: str = "single") -> dict:
    verbose, researcher = ma.VERBOSE, ma.WORKERS["researcher"]
    ma.VERBOSE, ma.WORKERS["researcher"] = False, (
        ma.researcher_parallel if search == "parallel" else ma.researcher)
    console, started = io.StringIO(), time.time()
    try:
        with contextlib.redirect_stdout(console):
            final = anyio.run(partial(ma.run_team, question, mode=mode))
    finally:
        ma.VERBOSE, ma.WORKERS["researcher"] = verbose, researcher
    return {"answer": final.get("draft", ""), "state": final, "usage": ma.USAGE.snapshot(),
            "seconds": round(time.time() - started, 1), "console": console.getvalue()}


# ---------- сводка ----------

def mean(values: list) -> float:
    return sum(values) / len(values)


def fmt(number: float) -> str:
    return str(int(number)) if number == int(number) else f"{number:.1f}"


def summarize(runs: list[dict]) -> dict:
    """Средние по прогонам одной системы на одном вопросе."""
    return {"calls": mean([r["usage"]["calls"] for r in runs]),
            "prompt": mean([r["usage"]["prompt_tokens"] for r in runs]),
            "completion": mean([r["usage"]["completion_tokens"] for r in runs]),
            "seconds": mean([r["seconds"] for r in runs]),
            "facts": mean([r["score"]["facts"] for r in runs]),
            "facts_total": runs[0]["score"]["facts_total"],
            "files": mean([len(r["score"]["files_wanted"]) for r in runs])}


def limited(runs: list[dict]) -> int:
    """Прогоны одного агента, упёршиеся в лимит шагов: ответа нет, оценка 0."""
    return sum(1 for r in runs if r["answer"].startswith(STEP_LIMIT))


def verdict(single: dict, team: dict) -> str:
    """Чей ответ лучше: сначала факты, при равенстве — число файлов-источников."""
    a = (round(single["facts"], 1), round(single["files"], 1))
    b = (round(team["facts"], 1), round(team["files"], 1))
    if a == b:
        return "паритет"
    (winner, loser), (w, other) = (("команда", "1 агент"), (b, a)) if b > a else \
                                  (("1 агент", "команда"), (a, b))
    return (f"**{winner}**: факты {fmt(w[0])}/{single['facts_total']} и файлов "
            f"{fmt(w[1])} против {fmt(other[0])} и {fmt(other[1])}")


def tokens(cell: dict) -> str:
    return (f"{fmt(cell['calls'])} / {fmt(cell['prompt'])} + {fmt(cell['completion'])}"
            f" = {fmt(cell['prompt'] + cell['completion'])}")


def table(rows: list[dict]) -> str:
    """Таблица по шаблону из методички; под ней — сколько прогонов одного
    агента оборвал лимит шагов (эти ответы оценены в 0)."""
    head = ("| N | Вопрос | 1 агент: вызовы / токены (prompt + completion) | "
            "команда: вызовы / токены | Чей ответ лучше |\n"
            "|---|---|---|---|---|")
    lines = [head]
    total = {"single": [0, 0, 0], "team": [0, 0, 0]}      # вызовы, prompt, completion
    tally = {"команда": 0, "1 агент": 0, "паритет": 0}
    for row in rows:
        s, t = row["summary"]["single"], row["summary"]["team"]
        if s:
            total["single"] = [total["single"][i] + s[k] for i, k in
                               enumerate(("calls", "prompt", "completion"))]
        if t:
            total["team"] = [total["team"][i] + t[k] for i, k in
                             enumerate(("calls", "prompt", "completion"))]
        best = row["verdict"] if s and t else "—"
        tally[best.split(":")[0].strip("*")] = tally.get(best.split(":")[0].strip("*"), 0) + 1
        lines.append(f"| {row['n']} | {row['q']} | "
                     f"{tokens(s) if s else '—'} | {tokens(t) if t else '—'} | {best} |")
    lines.append(f"| | **Итого** | {tokens(dict(zip(('calls', 'prompt', 'completion'), total['single'])))} | "
                 f"{tokens(dict(zip(('calls', 'prompt', 'completion'), total['team'])))} | "
                 f"команда {tally['команда']} : 1 агент {tally['1 агент']}, "
                 f"паритет {tally['паритет']} |")
    single_runs = [run for row in rows for run in row["single"]]
    stopped = limited(single_runs)
    if stopped:
        lines += ["", f"Один агент не уложился в лимит шагов в {stopped} из "
                      f"{len(single_runs)} прогонов — ответа нет, оценка 0."]
    return "\n".join(lines)


def label(meta: dict) -> str:
    search = "1 запрос" if meta["search"] == "single" else "2–3 запроса"
    supervisor = "правило" if meta["team_mode"] == "rule" else "LLM"
    return f"{supervisor} / {search}"


def cell(summary: dict, runs: list[dict]) -> str:
    """Клетка сводной таблицы: вызовы, токены, факты рубрики, файлы-источники;
    сколько прогонов не одобрены critic (команда) или оборваны лимитом шагов
    (один агент)."""
    unapproved = sum(1 for r in runs if r.get("state", {}).get("review", {}).get("ok") is False)
    marks = ((unapproved, "не одобрено"), (limited(runs), "лимит шагов"))
    tail = "".join(f"; {text} {count}/{len(runs)}" for count, text in marks if count)
    return (f"{fmt(summary['calls'])} выз. / {fmt(summary['prompt'] + summary['completion'])} ток.; "
            f"факты {fmt(summary['facts'])}/{summary['facts_total']}; "
            f"файлы {fmt(summary['files'])}{tail}")


def wide_table(sources: list[dict]) -> str:
    """Сводная таблица вариантов команды: один агент и каждая конфигурация
    (supervisor × поиск) на одних и тех же вопросах."""
    single = {row["n"]: row for row in sources[0]["rows"] if row["single"]}
    variants = [(label(s), {row["n"]: row for row in s["rows"] if row["team"]})
                for s in sources]
    lines = ["| N | Вопрос | 1 агент (лаб. 5) | "
             + " | ".join(f"команда: {lab}" for lab, _ in variants) + " |",
             "|---|---|---|" + "---|" * len(variants)]
    totals = [[0, 0, 0.0, 0.0] for _ in range(len(variants) + 1)]   # вызовы, токены, факты, файлы
    for n, spec in enumerate(QUESTIONS, 1):
        cells, k = [], 0
        row = single.get(n)
        if row:
            s = row["summary"]["single"]
            cells.append(cell(s, row["single"]))
            totals[0] = [totals[0][0] + s["calls"], totals[0][1] + s["prompt"] + s["completion"],
                         totals[0][2] + s["facts"], totals[0][3] + s["files"]]
        else:
            cells.append("—")
        for lab, rows in variants:
            k += 1
            row = rows.get(n)
            if row:
                s = row["summary"]["team"]
                cells.append(cell(s, row["team"]))
                totals[k] = [totals[k][0] + s["calls"], totals[k][1] + s["prompt"] + s["completion"],
                             totals[k][2] + s["facts"], totals[k][3] + s["files"]]
            else:
                cells.append("—")
        lines.append(f"| {n} | {spec['q']} | " + " | ".join(cells) + " |")
    lines.append("| | **Итого** (вызовы / токены; сумма фактов и файлов по вопросам) | "
                 + " | ".join(f"**{fmt(t[0])} / {fmt(t[1])}**; {fmt(t[2])}; {fmt(t[3])}"
                             for t in totals) + " |")
    return "\n".join(lines)


def runs_per_system(rows: list[dict]) -> dict[str, list[int]]:
    """Сколько прогонов у каждой системы в вопросах, где она есть (после
    --only у одного агента и команды прогонов может быть поровну)."""
    return {side: sorted({len(row[side]) for row in rows if row[side]})
            for side in ("single", "team")}


def runs_line(runs: dict[str, list[int]]) -> str:
    return f"1 агент ×{', '.join(map(str, runs['single'])) or 0}, " \
           f"команда ×{', '.join(map(str, runs['team'])) or 0}"


def load_previous(path: Path, team_mode: str, search: str) -> dict[int, dict]:
    """Прошлые результаты того же файла и той же конфигурации команды (номер
    вопроса -> строка): после --only / --questions в таблице остаются системы
    и вопросы, которые сейчас не прогонялись. Файл другой конфигурации не
    подходит — он будет перезаписан."""
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    same = (data.get("team_mode"), data.get("search")) == (team_mode, search)
    if not same:
        print(f"{path.name}: там команда «{data.get('team_mode')} / {data.get('search')}», "
              f"а не «{team_mode} / {search}» — файл перезаписывается", file=sys.stderr)
        return {}
    return {row["n"]: row for row in data["rows"]}


def write(out: str, meta: dict, rows: list[dict]) -> None:
    """JSON со всеми прогонами и md-таблицу по шаблону из методички. Вопросы —
    по номерам: после --questions 2,4 иначе шли бы 1, 3, 5, 2, 4 (находка ревью)."""
    rows = sorted(rows, key=lambda row: row["n"])
    models = sorted({m for row in rows for side in ("single", "team")
                     for run in row[side] for m in run["usage"]["models"]})
    runs = runs_per_system(rows)
    Path(out + ".json").write_text(json.dumps(
        {**meta, "repeat": runs, "models": models, "rows": rows},
        ensure_ascii=False, indent=2), encoding="utf-8")
    Path(out + ".md").write_text(
        f"<!-- модели: {', '.join(models)}; супервизор команды: {meta['team_mode']}; "
        f"поиск: {meta['search']}; прогонов: {runs_line(runs)}; "
        f"аварий модели: {len(meta.get('model_failures', []))} -->\n"
        + table(rows) + "\n",
        encoding="utf-8")


def rescore(path: Path) -> None:
    """Пересчитывает оценки, сводки и вердикты по сохранённым ответам: рубрика
    уточнена после прогона, а гнать модель заново не нужно — ответы, трассы
    и токены в файле не меняются."""
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = []
    for saved in data["rows"]:
        row = {**saved, **QUESTIONS[saved["n"] - 1]}       # рубрика — текущая
        for side in ("single", "team"):
            for run in row[side]:
                run["score"] = score(run["answer"], row)
        row["summary"] = {side: summarize(row[side]) if row[side] else None
                          for side in ("single", "team")}
        row["verdict"] = (verdict(row["summary"]["single"], row["summary"]["team"])
                          if row["single"] and row["team"] else "")
        rows.append(row)
    write(str(path.with_suffix("")),
          {"team_mode": data["team_mode"], "search": data["search"],
           "model_failures": data.get("model_failures", [])}, rows)


def model_failure(exc: BaseException) -> bool:
    """Авария модели — ответ 5xx или обрыв соединения (openai.APIError): сама
    или единственная внутри группы исключений, которой её оборачивает anyio.
    Это не результат системы: локальный сервер изредка отвечает 500 «error
    parsing tool call», когда модель наговаривает инструмент с лишним текстом
    (поймано живым прогоном — пакет измерений падал на 5-м вопросе)."""
    if isinstance(exc, openai.APIError):
        return True
    inner = getattr(exc, "exceptions", None)       # ExceptionGroup — без имени типа: 3.10+
    return bool(inner) and len(inner) == 1 and model_failure(inner[0])


def attempt(run, *args) -> dict | None:
    """Прогон с повторами после аварии модели. None — аварий больше, чем
    повторов: такой прогон не попадает в таблицу, а пишется в model_failures."""
    for retry in range(RETRIES + 1):
        try:
            return run(*args)
        except Exception as exc:
            if not model_failure(exc):
                raise
            FAILURES.append({"system": run.__name__, "error": str(exc)[:300], "retry": retry})
            print(f"  авария модели в {run.__name__}, "
                  f"{'повтор' if retry < RETRIES else 'прогон пропущен'}", file=sys.stderr)


def main() -> None:
    parser = argparse.ArgumentParser(description="Один агент (лаб. 5) против команды (лаб. 6)")
    parser.add_argument("--merge", nargs="+", metavar="JSON",
                        help="без прогонов: собрать сводную таблицу вариантов из файлов "
                             "результатов (без --merge — обычный прогон)")
    parser.add_argument("--rescore", nargs="+", metavar="JSON",
                        help="без прогонов: пересчитать оценки сохранённых ответов "
                             "по текущей рубрике")
    parser.add_argument("--repeat", type=int, default=1, help="прогонов на систему на вопрос")
    parser.add_argument("--questions", default="1,2,3,4,5",
                        help="номера вопросов через запятую (остальные остаются от прошлого "
                             "запуска в тот же файл)")
    parser.add_argument("--only", choices=("single", "team"), default=None,
                        help="прогнать только одну систему: результаты другой остаются "
                             "от прошлого запуска в тот же файл")
    parser.add_argument("--team-mode", choices=("rule", "llm"), default="rule",
                        help="супервизор команды")
    parser.add_argument("--search", choices=("single", "parallel"), default="single",
                        help="поиск researcher команды: один запрос или 2–3 "
                             "подзапроса параллельно (бонус)")
    parser.add_argument("--out", default="log_lab6_compare",
                        help="имя файлов результата без расширения (.json и .md)")
    args = parser.parse_args()
    if args.merge:
        sources = [json.loads(Path(path).read_text(encoding="utf-8")) for path in args.merge]
        Path(args.out + ".md").write_text(
            f"<!-- модели: {', '.join(sorted({m for s in sources for m in s['models']}))}; "
            f"прогонов: {runs_line(sources[0]['repeat'])} -->\n"
            + wide_table(sources) + "\n", encoding="utf-8")
        return
    if args.rescore:
        for path in args.rescore:
            rescore(Path(path))
        return

    agent.select_backend()
    wanted = {int(n) for n in args.questions.split(",")}
    old = load_previous(Path(args.out + ".json"), args.team_mode, args.search)
    meta = {"team_mode": args.team_mode, "search": args.search, "model_failures": FAILURES}

    rows = [old[n] for n in sorted(old) if n not in wanted]   # вне --questions
    for n, spec in enumerate(QUESTIONS, 1):
        if n not in wanted:
            continue
        previous = old.get(n, {})
        # систему, которую не прогоняем (--only), оставляем от прошлого запуска;
        # прогоняемую заменяем новыми прогонами
        row = {"n": n, **spec,
               "single": previous.get("single", []) if args.only == "team" else [],
               "team": previous.get("team", []) if args.only == "single" else []}
        for _ in range(args.repeat):
            if args.only != "team":
                run = attempt(run_single, spec["q"])
                if run:
                    run["score"] = score(run["answer"], spec)
                    row["single"].append(run)
            if args.only != "single":
                run = attempt(run_team, spec["q"], args.team_mode, args.search)
                if run:
                    run["score"] = score(run["answer"], spec)
                    row["team"].append(run)
        row["summary"] = {"single": summarize(row["single"]) if row["single"] else None,
                          "team": summarize(row["team"]) if row["team"] else None}
        row["verdict"] = (verdict(row["summary"]["single"], row["summary"]["team"])
                          if row["single"] and row["team"] else "")
        rows.append(row)
        write(args.out, meta, rows)      # после каждого вопроса: прогон видно и после обрыва
        print(f"вопрос {n}: один агент {len(row['single'])}, команда {len(row['team'])} прогонов",
              file=sys.stderr)


if __name__ == "__main__":
    main()
