"""Тесты скрипта сравнения (лаб. 6, шаг 5) без модели: рубрика, сводка,
таблица, дозапуск результатов и путь одного агента — MCP-сервер заменён
объектом в памяти: подпроцесса, сети и ключа не нужно.
"""
import contextlib
import io
import json
import re
import sys
from types import SimpleNamespace

import pytest

import agent
import agent_mcp
import context
import lab6_compare as lc
import multi_agent as ma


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
    monkeypatch.setattr(context, "SESSIONS_DIR", tmp_path / "sessions")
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
    assert [row["n"] for row in data["rows"]] == [1, 2, 3, 4, 5]   # по номерам, не 1, 3, 5, 2, 4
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
    seen, lengths, real_confirm = [], [], agent_mcp.confirm_write
    sessions = ws / "sessions"                  # чужая история под тем же id сессии
    sessions.mkdir()
    (sessions / "lab6-compare.json").write_text(
        json.dumps([{"role": "user", "content": "СТАРАЯ ИСТОРИЯ"}]), encoding="utf-8")

    def scripted(**kwargs):
        lengths.append(len(kwargs["messages"]))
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
    # в usage — сами запросы: сообщения каждого вызова (растущая история) и
    # имена инструментов; system не дублируется, история растёт на ход
    reqs = result["usage"]["requests"]
    assert [len(r["messages"]) for r in reqs] == [2, 4, 6]
    assert reqs[0]["messages"][0]["role"] == "system"
    assert reqs[0]["messages"][1]["content"] == "Что делать при BRUSH_JAMMED?"
    assert reqs[1]["messages"][-1]["role"] == "tool"
    assert reqs[0]["tools"] == ["search_docs", "add_note"]
    # модель увидела: поиск дошёл до сервера, запись — отказ
    assert server.calls[0] == ("search_docs", {"query": "BRUSH_JAMMED", "limit": 3})
    assert "заклинивание щётки" in seen[1][0]
    assert seen[2][1].startswith("ОТКАЗ: сравнительный прогон")
    assert ("add_note", script[1][1]) not in server.calls     # пишущий инструмент не выполнен
    # история каждый раз свежая: system + вопрос, без чужой сессии из sessions/
    assert lengths == [2, 4, 6] and "СТАРАЯ ИСТОРИЯ" not in json.dumps(seen)
    # после прогона на месте то, что было до него; сессия не сохранена
    assert agent_mcp.chat is scripted and agent_mcp.confirm_write is real_confirm
    assert [p.name for p in sessions.iterdir()] == ["lab6-compare.json"]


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


def test_rubric_never_matches_its_own_question():
    """Ответ, который лишь пересказывает вопрос, не получает ни одного очка:
    ни один шаблон рубрики не совпадает с текстом самого вопроса (находка
    ревью: «влажн», «09:30» и «причин» давали очко задаром)."""
    for spec in lc.QUESTIONS:
        question = ma.normalize(spec["q"]).lower()
        assert [p for p in spec["facts"] if re.search(p, question)] == [], spec["q"]
        assert lc.score(spec["q"], spec)["facts"] == 0

    def hits(text):
        low = ma.normalize(text).lower()
        return [bool(re.search(p, low)) for p in spec["facts"]]

    spec = lc.QUESTIONS[1]                      # поле time со значением — факт, «в 09:30» — нет
    assert hits('"dayOfWeek": 2, "time": "09:30"') == [False, True, True, False, False, False]
    spec = lc.QUESTIONS[2]                      # в пути {id} или реальный id (cleanbot-01)
    assert hits("PUT /robots/cleanbot\u201101/plan") == [True, False, False, False, False]
    assert hits("PUT /robots/plan") == [False] * 5


def test_verdict_breaks_a_tie_on_facts_by_files(ws):
    """Фактов поровну — выигрывает тот, у кого больше файлов-источников."""
    one = lc.summarize([fake_run("RESET [alpha.md]", 2, 100, 50)])
    two = lc.summarize([fake_run("RESET [alpha.md] [beta.md]", 2, 100, 50)])
    assert one["facts"] == two["facts"] == 1
    assert lc.verdict(one, two).startswith("**команда**: факты 1/3 и файлов 2 против 1 и 1")
    assert lc.verdict(two, one).startswith("**1 агент**: факты 1/3 и файлов 2 против 1 и 1")


def test_rescore_recomputes_scores_from_saved_answers(ws, tmp_path, monkeypatch):
    """Рубрика уточнена после прогона: оценки, сводки и вердикты пересчитываются
    по сохранённым ответам (модель не нужна), ответы и токены не меняются,
    вопросы идут по номерам."""
    out = tmp_path / "log"
    out.with_suffix(".json").write_text(json.dumps(
        {"team_mode": "llm", "search": "parallel", "model_failures": [{"retry": 0}],
         "rows": [{"n": 2, **lc.QUESTIONS[1], "single": [], "team": []},
                  {"n": 1, **lc.QUESTIONS[0], "single": [],
                   "team": [fake_run("ответ", 4, 300, 100)]}]},
        ensure_ascii=False), encoding="utf-8")
    real = lc.score
    monkeypatch.setattr(lc, "score", lambda answer, spec: {
        **real(answer, spec), "facts": 99, "facts_total": 100})
    monkeypatch.setattr(sys, "argv",
                        ["lab6_compare.py", "--rescore", str(out.with_suffix(".json"))])
    lc.main()
    data = json.loads(out.with_suffix(".json").read_text(encoding="utf-8"))
    assert [row["n"] for row in data["rows"]] == [1, 2]            # по номерам
    row = data["rows"][0]
    assert row["team"][0]["answer"] == "ответ" and row["team"][0]["score"]["facts"] == 99
    assert row["team"][0]["usage"]["calls"] == 4 and row["verdict"] == ""
    assert row["summary"]["single"] is None and row["summary"]["team"]["facts_total"] == 100
    assert (data["team_mode"], data["search"], data["model_failures"]) == (
        "llm", "parallel", [{"retry": 0}])
    assert "| 1 | " in out.with_suffix(".md").read_text(encoding="utf-8")


def test_tables_show_runs_stopped_by_the_step_limit(ws):
    """Прогоны одного агента, оборванные лимитом шагов, видны в обеих таблицах:
    ответа нет, оценка 0 — без пометки это выглядело бы просто плохим ответом."""
    spec = lc.QUESTIONS[0]
    stopped = fake_run(lc.STEP_LIMIT + ", задача не завершена.", 8, 2000, 300, spec)
    assert lc.limited([stopped, fake_run("RESET [alpha.md]", 3, 300, 50, spec)]) == 1
    single, team = [stopped], [fake_run("RESET [alpha.md]", 4, 400, 100, spec)]
    a, b = lc.summarize(single), lc.summarize(team)
    row = {"n": 1, **spec, "single": single, "team": team, "summary": {"single": a, "team": b},
           "verdict": lc.verdict(a, b)}
    assert lc.table([row]).splitlines()[-1] == ("Один агент не уложился в лимит шагов в 1 из 1 "
                                                "прогонов — ответа нет, оценка 0.")
    wide = lc.wide_table([{"team_mode": "rule", "search": "single", "rows": [row]}])
    assert "лимит шагов 1/1" in wide


def test_wide_table_merges_variants(ws, tmp_path, monkeypatch):
    """--merge: один агент из первого файла и каждая конфигурация команды
    (supervisor × поиск) на тех же вопросах, с итогами по столбцам."""
    paths = []
    for name, mode, search, with_single in (("a", "rule", "single", True),
                                            ("b", "rule", "parallel", False),
                                            ("c", "llm", "single", False)):
        rows = []
        for n, spec in enumerate(lc.QUESTIONS, 1):
            single = [fake_run("RESET [alpha.md]", 3, 1000, 250, spec)] if with_single else []
            team = [fake_run("IDLE [beta.md]", 5, 1500, 500, spec),
                    fake_run("IDLE [beta.md]", 5, 1500, 500, spec)]
            team[0]["state"] = {"review": {"ok": False}}      # один черновик не одобран
            s = lc.summarize(single) if single else None
            t = lc.summarize(team)
            rows.append({"n": n, **spec, "single": single, "team": team,
                         "summary": {"single": s, "team": t},
                         "verdict": lc.verdict(s, t) if single else ""})
        path = tmp_path / f"{name}.json"
        path.write_text(json.dumps(
            {"team_mode": mode, "search": search, "models": ["stub"],
             "repeat": lc.runs_per_system(rows), "rows": rows}, ensure_ascii=False),
            encoding="utf-8")
        paths.append(str(path))
    monkeypatch.setattr(sys, "argv", ["lab6_compare.py", "--merge", *paths,
                                      "--out", str(tmp_path / "variants")])
    lc.main()
    lines = (tmp_path / "variants.md").read_text(encoding="utf-8").splitlines()
    assert lines[0] == "<!-- модели: stub; прогонов: 1 агент ×1, команда ×2 -->"
    assert lines[1] == ("| N | Вопрос | 1 агент (лаб. 5) | команда: правило / 1 запрос | "
                        "команда: правило / 2–3 запроса | команда: LLM / 1 запрос |")
    assert ("| 3 | " + lc.QUESTIONS[2]["q"] + " | 3 выз. / 1250 ток.; факты 0/5; файлы 0 | "
            "5 выз. / 2000 ток.; факты 0/5; файлы 0; не одобрено 1/2 | "
            "5 выз. / 2000 ток.; факты 0/5; файлы 0; не одобрено 1/2 | "
            "5 выз. / 2000 ток.; факты 0/5; файлы 0; не одобрено 1/2 |") in lines[5]
    assert lines[-1].endswith("| **15 / 6250**; 1; 0 | **25 / 10000**; 2; 0 | "
                              "**25 / 10000**; 2; 0 | **25 / 10000**; 2; 0 |")


def test_run_team_wrapper_restores_module_state(ws, monkeypatch):
    """Обёртка команды: на время прогона ставятся тихий режим и researcher
    параллельного поиска и снимаются после него — даже если прогон упал;
    usage в результате — именно этого прогона."""
    monkeypatch.setattr(ma, "VERBOSE", True)
    seen = []

    async def fake(question, mode=None, **kwargs):
        seen.append((ma.WORKERS["researcher"], ma.VERBOSE))
        ma.USAGE.reset()
        ma.USAGE.add("writer", "stub", 10, 5)
        return {"draft": "ответ [alpha.md]", "log": []}

    monkeypatch.setattr(ma, "run_team", fake)
    before = dict(ma.WORKERS)
    run = lc.run_team("вопрос", "rule", "parallel")
    assert run["answer"] == "ответ [alpha.md]" and run["usage"]["calls"] == 1
    assert seen == [(ma.researcher_parallel, False)] and ma.WORKERS == before

    async def broken(question, mode=None, **kwargs):
        raise RuntimeError("граф упал")

    monkeypatch.setattr(ma, "run_team", broken)
    with contextlib.redirect_stdout(io.StringIO()), pytest.raises(RuntimeError, match="упал"):
        lc.run_team("вопрос", "rule")
    assert ma.WORKERS == before and ma.VERBOSE is True
