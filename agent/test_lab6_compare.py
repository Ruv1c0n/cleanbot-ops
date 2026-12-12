"""Тесты скрипта сравнения (лаб. 6, шаг 5) без модели: рубрика, сводка,
таблица, дозапуск результатов и путь одного агента — MCP-сервер заменён
объектом в памяти: подпроцесса, сети и ключа не нужно.
"""
import json
import sys
from types import SimpleNamespace

import pytest

import agent
import agent_mcp
import context
import lab6_compare as lc


@pytest.fixture
def ws(tmp_path, monkeypatch):
    """Изолированная песочница: два файла docs и никакой чужой истории."""
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "alpha.md").write_text(
        "# Альфа\n\nОшибка BRUSH_JAMMED означает заклинивание щётки.\n", encoding="utf-8")
    (docs / "beta.md").write_text("# Бета\n\nRESET выводит робота из ERROR в IDLE.\n",
                                  encoding="utf-8")
    monkeypatch.setattr(context, "WORKSPACE", tmp_path.resolve())
    return tmp_path


SPEC = {"q": "вопрос", "files": ["alpha.md", "beta.md"], "facts": [r"reset", r"idle", r"сух"]}


def fake_run(answer, calls, prompt, completion, spec=SPEC):
    return {"answer": answer, "seconds": 1.0, "score": lc.score(answer, spec),
            "usage": {"calls": calls, "prompt_tokens": prompt, "completion_tokens": completion,
                      "models": ["stub"], "by_role": {}},
            "state": {}, "console": ""}


def test_score_counts_facts_wanted_files_and_invented_sources(ws):
    """Рубрика: ключевые факты, файлы-источники из числа нужных (лишние файлы
    docs не считаются) и ссылки на файлы, которых нет в docs."""
    answer = ("Сделайте RESET [alpha.md]; робот вернётся в IDLE [beta.md], "
              "потом сухая уборка [gamma\u2011d.md].")
    s = lc.score(answer, SPEC)
    assert s["facts"] == s["facts_total"] == 3
    assert s["files_wanted"] == ["alpha.md", "beta.md"]
    assert s["foreign_files"] == ["gamma-d.md"]        # U+2011 нормализован
    assert lc.score("Перезагрузите робота.", SPEC)["facts"] == 0


def test_summarize_means_and_verdict_prefers_facts(ws):
    good = [fake_run("RESET IDLE [alpha.md]", 3, 900, 300),
            fake_run("RESET [beta.md]", 5, 1100, 500)]
    bad = [fake_run("Не знаю.", 9, 4000, 1000)]
    s, b = lc.summarize(good), lc.summarize(bad)
    assert (s["calls"], s["prompt"], s["facts"], s["files"]) == (4, 1000, 1.5, 1.0)
    assert b["facts_total"] == 3
    assert lc.verdict(b, s).startswith("**команда**: факты 1.5/3 и файлов 1 против 0 и 0")
    assert lc.verdict(s, b).startswith("**1 агент**")
    assert lc.verdict(s, s) == "паритет"


def test_table_follows_the_assignment_template():
    """Столбцы и строка «Итого» — по шаблону из методички; вызовы и токены
    (prompt + completion = сумма) в одной клетке."""
    rows = []
    for n, spec in enumerate(lc.QUESTIONS, 1):
        s = [fake_run("x", 3, 1000, 500, spec)]
        t = [fake_run("y", 6, 2000, 500, spec)] if n != 5 else []
        rows.append({"n": n, **spec, "single": s, "team": t,
                     "summary": {"single": lc.summarize(s),
                                 "team": lc.summarize(t) if t else None},
                     "verdict": lc.verdict(lc.summarize(s), lc.summarize(t)) if t else ""})
    lines = lc.table(rows).splitlines()
    assert lines[0] == ("| N | Вопрос | 1 агент: вызовы / токены (prompt + completion) | "
                        "команда: вызовы / токены | Чей ответ лучше |")
    assert lines[2].startswith("| 1 | " + lc.QUESTIONS[0]["q"] + " | 3 / 1000 + 500 = 1500 | "
                              "6 / 2000 + 500 = 2500 | ")
    assert lines[6].startswith("| 5 | ") and lines[6].endswith("| — | — |")
    assert lines[7].startswith("| | **Итого** | 15 / 5000 + 2500 = 7500 | "
                              "24 / 8000 + 2000 = 10000 | ")


def test_attempt_retries_model_failures_only(monkeypatch, capsys):
    """Авария модели (5xx, в том числе завёрнутая anyio в группу исключений)
    не результат системы: прогон повторяется. Другие ошибки и три аварии
    подряд — прогон пропускается, но пишется в model_failures."""
    import httpx
    import openai

    boom = openai.APIError(message="500 error parsing tool call",
                           request=httpx.Request("POST", "http://model"), body=None)
    monkeypatch.setattr(lc, "FAILURES", [])

    def flaky(question):
        if len(lc.FAILURES) < 2:
            raise ExceptionGroup("anyio", [boom])       # так исключение выходит из anyio.run
        return {"answer": question}

    assert lc.attempt(flaky, "вопрос") == {"answer": "вопрос"}
    assert [f["retry"] for f in lc.FAILURES] == [0, 1] and "повтор" in capsys.readouterr().err

    def dead(question):
        raise boom

    assert lc.attempt(dead, "вопрос") is None
    assert [f["retry"] for f in lc.FAILURES] == [0, 1, 0, 1, 2]   # три аварии подряд
    assert "прогон пропущен" in capsys.readouterr().err

    def broken(question):
        raise KeyError("баг скрипта — не авария модели")

    with pytest.raises(KeyError):
        lc.attempt(broken, "вопрос")


def test_runs_per_system_after_only():
    rows = [{"single": [1, 1], "team": [1]}, {"single": [], "team": [1]},
            {"single": [1], "team": [1, 1, 1]}]
    assert lc.runs_per_system(rows) == {"single": [1, 2], "team": [1, 3]}
    assert lc.runs_line(lc.runs_per_system(rows)) == "1 агент ×1, 2, команда ×1, 3"


def test_load_previous_keeps_only_the_same_team_configuration(tmp_path, capsys):
    path = tmp_path / "out.json"
    assert lc.load_previous(path, "rule", "single") == {}          # файла ещё нет
    row = {"n": 1, "single": [{"answer": "a"}], "team": [{"answer": "б"}]}
    path.write_text(json.dumps({"team_mode": "rule", "search": "single", "rows": [row]},
                               ensure_ascii=False), encoding="utf-8")
    assert lc.load_previous(path, "rule", "single") == {1: row}
    assert lc.load_previous(path, "rule", "parallel") == {}        # другая команда
    assert "rule / single" in capsys.readouterr().err              # файл перезаписывается


def test_main_only_team_keeps_earlier_single_runs(ws, tmp_path, monkeypatch):
    """--only team дозапускает команду в тот же файл: прогоны одного агента и
    вопросы вне --questions остаются от прошлого запуска (находка ревью: они
    затирались)."""
    out = tmp_path / "res" / "log"
    old = []
    for n, spec in enumerate(lc.QUESTIONS, 1):
        s = [fake_run(f"старый ответ {n}", 2, 200, 50, spec)]
        old.append({"n": n, **spec, "single": s, "team": [],
                    "summary": {"single": lc.summarize(s), "team": None}, "verdict": ""})
    out.parent.mkdir()
    out.with_suffix(".json").write_text(
        json.dumps({"team_mode": "rule", "search": "single",
                    "repeat": {"single": [1], "team": []},
                    "models": ["stub"], "rows": old}, ensure_ascii=False), encoding="utf-8")

    def no_single(question):
        raise AssertionError("--only team не должен звать одного агента")

    monkeypatch.setattr(lc, "run_single", no_single)
    monkeypatch.setattr(agent, "select_backend", lambda: None)
    monkeypatch.setattr(lc, "run_team",
                        lambda question, mode, search: fake_run("новый ответ", 4, 400, 100))
    monkeypatch.setattr(sys, "argv", ["lab6_compare.py", "--only", "team",
                                      "--questions", "2,4", "--repeat", "2", "--out", str(out)])
    lc.main()
    data = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    rows = {row["n"]: row for row in data["rows"]}
    assert sorted(rows) == [1, 2, 3, 4, 5]                       # вопросы 1, 3, 5 на месте
    assert [r["answer"] for r in rows[1]["single"]] == ["старый ответ 1"]
    assert len(rows[2]["team"]) == 2 and rows[2]["verdict"]      # обе системы — есть вердикт
    assert rows[3]["team"] == [] and rows[3]["verdict"] == ""
    assert len(rows[4]["team"]) == 2 and len(rows[4]["single"]) == 1
    assert data["repeat"] == {"single": [1], "team": [2]}
    assert "| 4 | " in out.with_suffix(".md").read_text(encoding="utf-8")


class FakeServer:
    """MCP-сервер без подпроцесса: два инструмента, как у docs_server."""

    def __init__(self, params):
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        pass

    async def list_tools(self):
        return SimpleNamespace(tools=[
            SimpleNamespace(name="search_docs", description="",
                            input_schema={"type": "object", "properties": {
                                "query": {"type": "string"}, "limit": {"type": "integer"}}}),
            SimpleNamespace(name="add_note", description="",
                            input_schema={"type": "object", "properties": {
                                "title": {"type": "string"}, "text": {"type": "string"}}})])

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        text = ("1. alpha.md (score=3.0): Ошибка BRUSH_JAMMED означает заклинивание щётки."
                if name == "search_docs" else "Заметка сохранена.")
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], is_error=False)


def test_run_single_refuses_only_writing_tools(ws, monkeypatch):
    """Один агент целиком на заглушке модели и сервера. Заглушка подтверждения
    отказывает только пишущему add_note — поиск должен дойти до сервера.
    Регрессия: безусловный отказ закрывал агенту и search_docs, и один агент
    оставался без документации (поймано по нулям в таблице живого прогона)."""
    script = [  # (инструмент, аргументы); None — итоговый ответ модели
        ("search_docs", {"query": "BRUSH_JAMMED", "limit": 3}),
        ("add_note", {"title": "заметка", "text": "текст"}),
        None,
    ]
    seen, real_confirm = [], agent_mcp.confirm_write

    def scripted(**kwargs):
        seen.append([m["content"] for m in kwargs["messages"] if m.get("role") == "tool"])
        step = len(seen) - 1
        message = SimpleNamespace(role="assistant", tool_calls=None)
        if script[step] is None:
            message.content = "Щётка заклинена [alpha.md]"
        else:
            name, arguments = script[step]
            message.content = None
            message.tool_calls = [SimpleNamespace(id=f"call{step}", function=SimpleNamespace(
                name=name, arguments=json.dumps(arguments)))]
        return SimpleNamespace(
            choices=[SimpleNamespace(finish_reason="stop", message=message)],
            usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20), model="stub")

    server = FakeServer(None)
    monkeypatch.setattr(agent_mcp, "chat", scripted)
    monkeypatch.setattr(lc, "Client", lambda params: server)
    result = lc.run_single("Что делать при BRUSH_JAMMED?")
    assert result["answer"] == "Щётка заклинена [alpha.md]"
    assert (result["usage"]["calls"], result["usage"]["prompt_tokens"],
            result["usage"]["completion_tokens"]) == (3, 300, 60)
    # модель увидела: поиск дошёл до сервера, запись — отказ
    assert server.calls[0] == ("search_docs", {"query": "BRUSH_JAMMED", "limit": 3})
    assert "заклинивание щётки" in seen[1][0]
    assert seen[2][1].startswith("ОТКАЗ: сравнительный прогон")
    assert ("add_note", script[1][1]) not in server.calls     # пишущий инструмент не выполнен
    # после прогона на месте то, что было до него; сессия не сохранена
    assert agent_mcp.chat is scripted and agent_mcp.confirm_write is real_confirm
    assert not list(ws.rglob("lab6-compare*"))


def test_run_single_restores_patches_after_a_crash(ws, monkeypatch):
    """Модель упала посреди прогона: обёртки всё равно сняты — следующий прогон
    (хоть команда, хоть один агент) не считает чужие вызовы."""
    real_confirm = agent_mcp.confirm_write

    def broken(**kwargs):
        raise RuntimeError("модель упала")

    monkeypatch.setattr(agent_mcp, "chat", broken)
    monkeypatch.setattr(lc, "Client", lambda params: FakeServer(None))
    with pytest.raises(RuntimeError, match="модель упала"):
        lc.run_single("вопрос")
    assert agent_mcp.chat is broken and agent_mcp.confirm_write is real_confirm
    assert agent_mcp.save_session.__name__ != "<lambda>"
