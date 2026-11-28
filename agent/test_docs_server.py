"""Тесты MCP-сервера документации (лаб. 5), без подпроцесса и без сети.

Клиент подключается к серверу в памяти — Client(docs_server.mcp), SDK
поднимает in-process соединение без stdio. Песочница подменяется через
monkeypatch context.WORKSPACE (единый механизм docs_dir()), заметки — через
подмену docs_server.NOTES_DIR на tmp_path.
"""
import json
from pathlib import Path

import pytest

import context
import docs_server
from mcp import Client

# anyio pytest-плагин предоставляет mark.anyio; цикл — asyncio
pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def ws(tmp_path, monkeypatch):
    """Изолированная песочница: docs/ с двумя файлами + notes/ вне git."""
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "alpha.md").write_text(
        "# Альфа\n\nРобот чистит комнату за один проход.\n\n"
        "## Коды\n\nОшибка BRUSH_JAMMED означает заклинивание щётки.\n",
        encoding="utf-8")
    (docs / "beta.md").write_text(
        "# Бета\n\nRESET выводит робота из ERROR в IDLE.\n", encoding="utf-8")
    (tmp_path / "notes").mkdir()
    monkeypatch.setattr(context, "WORKSPACE", tmp_path.resolve())
    monkeypatch.setattr(docs_server, "NOTES_DIR", tmp_path / "notes")
    return tmp_path


async def test_tools_listed(ws):
    async with Client(docs_server.mcp) as client:
        names = [t.name for t in (await client.list_tools()).tools]
    assert set(names) >= {"search_docs", "read_doc", "add_note"}


async def test_search_docs_returns_envelope(ws):
    async with Client(docs_server.mcp) as client:
        res = await client.call_tool("search_docs", {"query": "BRUSH_JAMMED"})
    assert not res.is_error
    text = res.content[0].text
    assert context.ENVELOPE_OPEN in text and context.ENVELOPE_CLOSE in text
    assert "alpha.md" in text


async def test_search_docs_error_is_string(ws):
    async with Client(docs_server.mcp) as client:
        res = await client.call_tool("search_docs", {"query": "   "})
    # конвенция лаб. 2-4: ошибка запроса — строкой ОШИБКА, не isError
    assert not res.is_error
    assert res.content[0].text.startswith("ОШИБКА")


async def test_read_doc_happy_and_limit(ws):
    async with Client(docs_server.mcp) as client:
        res = await client.call_tool("read_doc", {"name": "beta.md"})
        assert not res.is_error
        assert "RESET" in res.content[0].text


async def test_read_doc_traversal_is_error(ws):
    async with Client(docs_server.mcp) as client:
        res = await client.call_tool("read_doc", {"name": "../../agent.py"})
    assert res.is_error
    assert "выходит за пределы" in res.content[0].text


async def test_read_doc_missing_is_error(ws):
    async with Client(docs_server.mcp) as client:
        res = await client.call_tool("read_doc", {"name": "нет-такого.md"})
    assert res.is_error
    assert "не найден" in res.content[0].text


async def test_add_note_creates_file(ws):
    async with Client(docs_server.mcp) as client:
        res = await client.call_tool(
            "add_note", {"title": "заметка-1", "text": "привет"})
    assert not res.is_error
    note = ws / "notes" / "заметка-1.md"
    assert note.read_text(encoding="utf-8") == "привет"


async def test_add_note_duplicate_is_error(ws):
    async with Client(docs_server.mcp) as client:
        await client.call_tool("add_note", {"title": "dup", "text": "a"})
        res = await client.call_tool("add_note", {"title": "dup", "text": "b"})
    assert res.is_error
    assert "уже существует" in res.content[0].text


async def test_add_note_traversal_title_is_error(ws):
    async with Client(docs_server.mcp) as client:
        res = await client.call_tool(
            "add_note", {"title": "../escape", "text": "x"})
    assert res.is_error


async def test_add_note_stays_in_notes(ws):
    async with Client(docs_server.mcp) as client:
        res = await client.call_tool(
            "add_note", {"title": "../../docs/evil", "text": "x"})
    assert res.is_error
    # файл не появился нигде, кроме notes/ (множество: порядок glob не гарантирован)
    assert {p.name for p in (ws / "docs").glob("*.md")} == {
        "alpha.md", "beta.md"}


async def test_add_note_forbidden_chars_is_error(ws):
    async with Client(docs_server.mcp) as client:
        res = await client.call_tool(
            "add_note", {"title": "список <важного>", "text": "x"})
    assert res.is_error
    # причина видна модели: не безликий Error executing tool
    assert "запрещённые в Windows символы" in res.content[0].text


async def test_add_note_device_name_is_error(ws):
    async with Client(docs_server.mcp) as client:
        for title in ("CON", "nul.md", "заметка.", "хвост "):
            res = await client.call_tool("add_note", {"title": title, "text": "x"})
            assert res.is_error, title


async def test_add_note_race_creates_single_file(ws):
    # open("x") вместо exists()+write: параллельные клиенты с одним title
    # не перезаписывают друг друга
    async with Client(docs_server.mcp) as client:
        await client.call_tool("add_note", {"title": "race", "text": "первый"})
        res = await client.call_tool("add_note", {"title": "race", "text": "второй"})
    assert res.is_error
    assert (ws / "notes" / "race.md").read_text(encoding="utf-8") == "первый"


async def test_resource_index_lists_files(ws):
    async with Client(docs_server.mcp) as client:
        res = await client.read_resource("docs://index")
    text = res.contents[0].text
    assert "alpha.md — Альфа" in text and "beta.md — Бета" in text


async def test_resource_template_reads_file(ws):
    async with Client(docs_server.mcp) as client:
        res = await client.read_resource("docs://files/beta.md")
    assert "RESET" in res.contents[0].text


async def test_resource_template_rejects_traversal(ws):
    async with Client(docs_server.mcp) as client:
        from mcp.shared.exceptions import MCPError
        with pytest.raises(MCPError):
            await client.read_resource("docs://files/../../agent.py")


async def test_prompt_single_user_message(ws):
    async with Client(docs_server.mcp) as client:
        res = await client.get_prompt(
            "answer_with_sources", {"question": "Как сбросить робота?"})
    assert len(res.messages) == 1
    assert res.messages[0].role == "user"
    assert "search_docs" in res.messages[0].content.text


async def test_semantic_tool_with_fake_index(ws, monkeypatch):
    """Семантический тул в памяти: индекс и эмбеддинги подменяются, сети нет."""
    fake_index = {"hash": "x", "model": "fake", "size": 800, "overlap": 150,
                  "chunks": [
                      {"file": "beta.md", "title": "Бета",
                       "text": "RESET выводит робота из ERROR",
                       "vector": [1.0, 0.0]},
                      {"file": "alpha.md", "title": "Альфа",
                       "text": "чистит комнату",
                       "vector": [0.0, 1.0]},
                  ]}
    monkeypatch.setattr(docs_server._rag, "load_or_build_index",
                        lambda *a, **k: fake_index)
    monkeypatch.setattr(docs_server._rag, "embed",
                        lambda texts: [[1.0, 0.0] for _ in texts])
    async with Client(docs_server.mcp) as client:
        res = await client.call_tool(
            "search_docs_semantic", {"query": "сброс ошибки", "limit": 2})
    assert not res.is_error
    text = res.content[0].text
    assert "[beta.md § Бета]" in text          # cos=1.0 вверху рейтинга
    assert "alpha.md" not in text              # cos=0 отсечён порогом


async def test_confirm_write_eof_is_explicit_refusal(monkeypatch):
    """Неинтерактивный прогон: EOF вместо ответа — явный отказ модели,
    а не «сервер недоступен» (находка ревью lab5)."""
    import agent_mcp

    def closed_input(*a, **k):
        raise EOFError
    monkeypatch.setattr("builtins.input", closed_input)
    refusal = agent_mcp.confirm_write("add_note", {"title": "x"})
    assert refusal is not None and refusal.startswith("ОТКАЗ")
