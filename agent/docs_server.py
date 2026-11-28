"""MCP-сервер инструментов документации проекта (лаб. 5).

Выносит инструменты агента из лаб. 2-4 в отдельный MCP-сервер: агент и
сторонние клиенты (OpenCode, MCP Inspector) получают их через протокол MCP
(tools/list, tools/call), а не через общий модуль TOOL_IMPLS.

Транспорт по умолчанию — stdio. Важно: stdout в этом транспорте — канал
JSON-RPC, поэтому никаких print() здесь быть не должно; диагностика — через
logging, который SDK направляет в stderr.

Запуск: python agent/docs_server.py (клиенты запускают сервер как подпроцесс).
"""
from __future__ import annotations

from mcp.server import MCPServer
from mcp.types import ToolAnnotations

# keyword-версия поиска из лаб. 3-4 живёт в context.py и уже делает всё
# нужное: клампинг limit 1-5, ранжирование со словоформами, рамку-конверт
# и вырезание строк-псевдоинструкций (sanitize_fragment). Сервер лишь
# оборачивает её в MCP-инструмент — логика не дублируется.
from context import search_docs as _keyword_search

# Сервер можно импортировать и без запуска: соединение открывается только в
# mcp.run(). Никакой сети при импорте нет — context.py чистый.
mcp = MCPServer("docs", version="0.1.0")


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
def search_docs(query: str, limit: int = 3) -> str:
    """Keyword-поиск по документации проекта cleanbot-ops (файлы *.md).

    Ищет по точным словам и словоформам; лучше всего работает по кодам
    ошибок и названиям команд (ILLEGAL_STATE, START, RESET) и именам
    эндпоинтов. limit — сколько фрагментов вернуть (1-5, по умолчанию 3).
    Возвращает фрагменты с именем файла и текстом в рамке данных; по-русски
    отвечай только по найденному и указывай источник как [файл].
    """
    try:
        return _keyword_search(query, limit=limit)
    except (ValueError, TypeError, OSError) as e:
        # ошибки запроса возвращаются модели текстом ОШИБКА: ... — как в
        # лаб. 2-4: модель видит причину и может переформулировать запрос
        return f"ОШИБКА: {e}"


if __name__ == "__main__":
    mcp.run()
