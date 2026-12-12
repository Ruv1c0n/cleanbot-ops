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
    python lab6_compare.py --questions 1,3 --only team
Результат: log_lab6_compare.json (все ответы, трассы, числа) и таблица
формата из методички — log_lab6_compare.md.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
import statistics
import sys
import time
from functools import partial
from pathlib import Path

import anyio
from mcp import Client

import agent
import agent_mcp
import multi_agent as ma
from agent_mcp import SERVER, SYSTEM_PROMPT_MCP, to_openai
from context import CONTEXT_BUDGET, STRATEGY, docs_dir

# Вопросы к docs, ответ на которые лежит в 2+ файлах. Рубрика: «files» —
# файлы, где лежит ответ (нужно >= 2); «facts» — регулярные выражения (по
# нижнему регистру ответа): сколько ключевых утверждений из docs названо.
QUESTIONS = [
    {"q": "Робот встал с ошибкой BRUSH_JAMMED во время влажной уборки. "
          "Как вернуть его в работу и что изменить в расписании?",
     "files": ["troubleshooting.md", "commands.md", "schedules.md", "protocol-rest.md"],
     "facts": [r"reset", r"idle", r"dry_sweep|сух", r"wet_mopping|влажн"]},
    {"q": "Как настроить запуск уборки каждый вторник в 09:30 и что произойдёт, "
          "если робот в этот момент будет заряжаться?",
     "files": ["schedules.md", "protocol-rest.md", "faq.md", "settings.md"],
     "facts": [r"put\s+`?/robots/\{id\}/schedules", r"dayofweek`?\s*[=:]\s*`?2|вторник",
               r"09:30", r"idle", r"пропущ|пропуск|не выполн", r"15\s*сек"]},
    {"q": "Нужно заменить план уборки робота. Как это сделать через API, какие "
          "ошибки возможны и когда новый план начнёт действовать?",
     "files": ["plan.md", "protocol-rest.md"],
     "facts": [r"put\s+`?/robots/\{id\}/plan", r"20\s*[×x*]\s*14", r"\b400\b", r"\b404\b",
               r"следующ\w*\s+(start|запуск)"]},
    {"q": "Как получить историю уборок робота за период через API и что случится "
          "с этой историей и расписаниями при перезапуске симулятора?",
     "files": ["sessions.md", "protocol-rest.md", "faq.md"],
     "facts": [r"get\s+`?/robots/\{id\}/sessions", r"\bfrom\b.*\bto\b", r"iso-?8601",
               r"startedat|старт", r"сбрасыва", r"заново", r"\b40\b|сорок"]},
    {"q": "Робот не выполняет команду PAUSE — отвечает отказом. По каким причинам "
          "это возможно и как узнать точную причину?",
     "files": ["commands.md", "protocol-rest.md", "settings.md", "troubleshooting.md"],
     "facts": [r"illegal_state", r"cleaning", r"paused|resume", r"/logs",
               r"requestid|reason|причин"]},
]

SESSION = "lab6-compare"          # id сессии одного агента (история не сохраняется)


def score(answer: str, spec: dict) -> dict:
    """Ответ по рубрике: названные факты, файлы-источники из числа нужных и
    ссылки на файлы, которых нет в docs (выдуманные источники)."""
    low = answer.lower()
    known = [p.name for p in docs_dir().glob("*.md")]
    cited = {name for name in known if name in low}
    return {"facts": sum(1 for pattern in spec["facts"] if re.search(pattern, low)),
            "facts_total": len(spec["facts"]),
            "files": sorted(cited),
            "files_wanted": [name for name in spec["files"] if name in cited],
            "foreign_files": sorted(set(re.findall(r"[\w\-]+\.md", low)) - set(known))}


# ---------- один агент (лаб. 5) ----------

def run_single(question: str) -> dict:
    """Один агент: ровно его цикл run_agent_mcp на свежей истории. Вызовы
    модели считает обёртка над agent_mcp.chat; сессия не пишется."""
    calls = []
    real_chat, real_save = agent_mcp.chat, agent_mcp.save_session

    def counting_chat(**kwargs):
        response = real_chat(**kwargs)
        usage = response.usage
        calls.append({"prompt": getattr(usage, "prompt_tokens", None) or 0,
                      "completion": getattr(usage, "completion_tokens", None) or 0,
                      "model": getattr(response, "model", None) or "?"})
        return response

    agent_mcp.chat, agent_mcp.save_session = counting_chat, (lambda *a, **k: None)

    async def go():
        async with Client(SERVER) as mcp:
            tools = [to_openai(t) for t in (await mcp.list_tools()).tools]
            messages = agent.load_session(SESSION, SYSTEM_PROMPT_MCP)
            messages.append({"role": "user", "content": question})
            return await agent_mcp.run_agent_mcp(
                mcp, messages, tools, SESSION, STRATEGY, CONTEXT_BUDGET)

    console, started = io.StringIO(), time.time()
    try:
        with contextlib.redirect_stdout(console):   # трасса шагов — в результат, не в консоль
            answer = anyio.run(go)
    finally:
        agent_mcp.chat, agent_mcp.save_session = real_chat, real_save
    return {"answer": answer, "console": console.getvalue(),
            "seconds": round(time.time() - started, 1),
            "usage": {"calls": len(calls),
                      "prompt_tokens": sum(c["prompt"] for c in calls),
                      "completion_tokens": sum(c["completion"] for c in calls),
                      "by_role": {"agent": {"calls": len(calls),
                                            "prompt": sum(c["prompt"] for c in calls),
                                            "completion": sum(c["completion"] for c in calls)}},
                      "models": sorted({c["model"] for c in calls})}}


# ---------- команда (лаб. 6) ----------

def run_team(question: str, mode: str) -> dict:
    console, started = io.StringIO(), time.time()
    verbose, ma.VERBOSE = ma.VERBOSE, False
    try:
        with contextlib.redirect_stdout(console):
            final = anyio.run(partial(ma.run_team, question, mode=mode))
    finally:
        ma.VERBOSE = verbose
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
            "files": mean([len(r["score"]["files_wanted"]) for r in runs])}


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
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Один агент (лаб. 5) против команды (лаб. 6)")
    parser.add_argument("--repeat", type=int, default=1, help="прогонов на систему на вопрос")
    parser.add_argument("--questions", default="1,2,3,4,5", help="номера вопросов через запятую")
    parser.add_argument("--only", choices=("single", "team"), default=None,
                        help="прогнать только одну систему (для дозапуска таблицы)")
    parser.add_argument("--team-mode", choices=("rule", "llm"), default="rule",
                        help="супервизор команды")
    parser.add_argument("--out", default="log_lab6_compare",
                        help="имя файлов результата без расширения (.json и .md)")
    args = parser.parse_args()

    agent.select_backend()
    wanted = {int(n) for n in args.questions.split(",")}
    rows = []
    for n, spec in enumerate(QUESTIONS, 1):
        if n not in wanted:
            continue
        row = {"n": n, **spec, "single": [], "team": []}
        for _ in range(args.repeat):
            if args.only != "team":
                run = run_single(spec["q"])
                run["score"] = score(run["answer"], spec)
                row["single"].append(run)
            if args.only != "single":
                run = run_team(spec["q"], args.team_mode)
                run["score"] = score(run["answer"], spec)
                row["team"].append(run)
        row["summary"] = {"single": summarize(row["single"]) if row["single"] else None,
                          "team": summarize(row["team"]) if row["team"] else None}
        row["verdict"] = (verdict(row["summary"]["single"], row["summary"]["team"])
                          if row["single"] and row["team"] else "")
        rows.append(row)
        print(f"вопрос {n}: один агент {len(row['single'])}, команда {len(row['team'])} прогонов",
              file=sys.stderr)

    models = sorted({m for row in rows for side in ("single", "team")
                     for run in row[side] for m in run["usage"]["models"]})
    Path(args.out + ".json").write_text(json.dumps(
        {"team_mode": args.team_mode, "repeat": args.repeat, "models": models, "rows": rows},
        ensure_ascii=False, indent=2), encoding="utf-8")
    Path(args.out + ".md").write_text(
        f"<!-- модели: {', '.join(models)}; супервизор команды: {args.team_mode}; "
        f"прогонов на систему: {args.repeat} -->\n" + table(rows) + "\n",
        encoding="utf-8")


if __name__ == "__main__":
    main()
