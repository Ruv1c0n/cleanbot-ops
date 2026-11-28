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

import sys
from pathlib import Path

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ResourceNotFoundError, ToolError
from mcp.types import ToolAnnotations

# На Windows stderr подпроцесса по умолчанию пишется в кодировке локали
# (cp1251), а кадры протокола SDK всегда пишет UTF-8. Клиенты собирают оба
# потока в один журнал — выравниваем stderr на UTF-8, чтобы логи читались.
if sys.stderr.encoding and sys.stderr.encoding.lower() not in ("utf-8", "utf8"):
    sys.stderr.reconfigure(encoding="utf-8")

# keyword-версия поиска из лаб. 3-4 живёт в context.py и уже делает всё
# нужное: клампинг limit 1-5, ранжирование со словоформами, рамку-конверт
# и вырезание строк-псевдоинструкций (sanitize_fragment). Сервер лишь
# оборачивает её в MCP-инструмент — логика не дублируется.
from context import docs_dir, search_docs as _keyword_search

# Сервер можно импортировать и без запуска: соединение открывается только в
# mcp.run(). Никакой сети при импорте нет — context.py чистый.
# dependencies нужно для `mcp dev`: он запускает сервер через
# `uv run --with mcp==<версия>`, где голый mcp тянет CLI без typer —
# `mcp run` падает до запуска нашего кода. Явная зависимость добавляет
# второй --with, и окружение uv становится рабочим.
mcp = MCPServer("docs", version="0.1.0", dependencies=["mcp[cli]>=2,<3"])

# Заметки инструмента add_note: единственная папка, куда он может писать.
NOTES_DIR = Path(__file__).parent / "workspace" / "notes"


def safe_path(base: Path, name: str) -> Path:
    """Разрешает name внутри папки base и запрещает выход за её пределы.

    (base / name).resolve() разворачивает '..' в реальный путь; проверка
    is_relative_to отсекает не только '../..' в имени, но и абсолютные пути
    (base / 'C:\\...' даст путь вне base). Нарушение — ToolError: модель
    получит результат с isError: true и понятным текстом.
    """
    resolved = (base / name).resolve()
    if not resolved.is_relative_to(base.resolve()):
        raise ToolError(
            f"путь {name!r} выходит за пределы папки {base.name}/ — доступ запрещён"
        )
    return resolved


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


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
def read_doc(name: str) -> str:
    """Читает один файл документации целиком, например protocol-rest.md.

    name — просто имя файла внутри docs/ (без путей). Возвращает текст файла,
    обрезанный до 4000 символов. Для поиска по словам внутри документов
    используй search_docs; для списка всех файлов — ресурс docs://index.
    """
    try:
        path = safe_path(docs_dir(), name)
        if not path.is_file():
            raise ToolError(
                f"файл {name!r} не найден в docs/; список файлов — ресурс docs://index"
            )
        return path.read_text(encoding="utf-8")[:4000]
    except ToolError:
        raise
    except (ValueError, OSError, UnicodeError) as e:
        # null-байт в name (ValueError), недопустимые для ФС символы/ошибки
        # диска (OSError), суррогаты (UnicodeError): SDK прячет причину
        # Unexpected-исключения от модели — даём внятный отказ сами
        raise ToolError(f"не удалось прочитать {name!r}: {e}") from e


# символы, запрещённые в именах файлов Windows, и резервные имена устройств
# (CON, NUL, COM1...): до них модель может дойти по инъекции из docs, а
# OSError от записи SDK оборачивает в безпричинный isError (находка ревью)
_FORBIDDEN_CHARS = '<>:"|?*'
_WINDOWS_DEVICES = {"con", "prn", "aux", "nul"} | {
    f"com{i}" for i in range(1, 10)} | {f"lpt{i}" for i in range(1, 10)}
_TITLE_MAX = 200


def _validate_note_title(title: str) -> None:
    """Отказ с понятным текстом на всё, что Windows не примет как имя файла."""
    if not title.strip():
        raise ToolError("title не может быть пустым")
    # разделители пути запрещены в самом имени: заметка — один файл в notes/,
    # а не дерево папок (safe_path ниже — второй рубеж на случай '../')
    if "/" in title or "\\" in title or title in (".", ".."):
        raise ToolError(
            f"title {title!r} должен быть именем файла без разделителей пути")
    bad = set(title) & set(_FORBIDDEN_CHARS)
    if bad:
        raise ToolError(
            f"title {title!r} содержит запрещённые в Windows символы: "
            f"{''.join(sorted(bad))}")
    if len(title) > _TITLE_MAX:
        raise ToolError(f"title длиннее {_TITLE_MAX} символов")
    # хвостовые точки/пробелы Windows отбрасывает молча — имя не совпадёт
    # с запрошенным; проверка длиннее — это и защита от «title = ".."»-хвостов
    if title != title.rstrip(". "):
        raise ToolError(f"title {title!r} не должен заканчиваться точкой или пробелом")
    if title.split(".")[0].lower() in _WINDOWS_DEVICES:
        raise ToolError(
            f"title {title!r} — резервное имя устройства Windows; выбери другое")


@mcp.tool(annotations=ToolAnnotations(destructive_hint=False))
def add_note(title: str, text: str) -> str:
    """Сохраняет заметку пользователя в workspace/notes/<title>.md.

    title — имя файла заметки без расширения и без разделителей пути;
    text — содержимое в markdown. Пишет ТОЛЬКО в папку notes/ (не в docs/ и
    не в код). Перезаписать существующую заметку нельзя: при совпадении
    имени вернёт ошибку — предложи пользователю другое имя.
    """
    _validate_note_title(title)
    NOTES_DIR.mkdir(exist_ok=True)
    try:
        path = safe_path(NOTES_DIR, title)
        note = path.with_suffix(".md")
        # open("x") создаёт файл атомарно: гонка двух клиентов с одним
        # title не перезапишет существующую заметку (exists()+write — TOCTOU)
        with note.open("x", encoding="utf-8") as f:
            f.write(text)
    except ToolError:
        raise
    except FileExistsError:
        raise ToolError(
            f"заметка {(NOTES_DIR / title).with_suffix('.md').name!r} "
            "уже существует; выбери другое имя")
    except (ValueError, OSError, UnicodeError) as e:
        raise ToolError(f"не удалось сохранить заметку {title!r}: {e}") from e
    return f"Заметка сохранена: workspace/notes/{note.name} ({len(text)} символов)"


# ---------- шаг 3: ресурсы и шаблон промпта ----------
# Ресурс — это ДАННЫЕ, которые клиент читает сам (по своей инициативе, как
# файл в файловой системе); инструмент — ДЕЙСТВИЕ, которое модель решает
# вызвать по ходу диалога. Поэтому «что лежит в docs/» — ресурс, а поиск
# по документам — инструмент.

@mcp.resource("docs://index", mime_type="text/markdown")
def docs_index() -> str:
    """Список файлов документации с первым заголовком каждого.

    Читай первым, чтобы знать, какие файлы есть, перед search_docs/read_doc.
    """
    lines = ["# Документация cleanbot-ops", ""]
    for path in sorted(docs_dir().glob("*.md")):
        title = ""
        # читаем построчно до первого заголовка, а не файл целиком:
        # индекс открывается на каждый list_resources
        with path.open(encoding="utf-8") as f:
            for line in f:
                if line.startswith("#"):
                    title = line.lstrip("#").strip()
                    break
        lines.append(f"- {path.name} — {title}")
    return "\n".join(lines)


@mcp.resource("docs://files/{name}", mime_type="text/markdown")
def doc_file(name: str) -> str:
    """Содержимое одного файла документации по имени (docs://files/faq.md)."""
    path = safe_path(docs_dir(), name)
    if not path.is_file():
        raise ResourceNotFoundError(f"файл {name!r} не найден в docs/; см. docs://index")
    return path.read_text(encoding="utf-8")


@mcp.prompt()
def answer_with_sources(question: str) -> str:
    """Ответ на вопрос строго по документации проекта, с указанием файлов."""
    return (
        f"Ответь на вопрос: {question}\n\n"
        "Сначала вызови инструмент search_docs (если ничего не нашлось — "
        "переформулируй запрос и попробуй ещё раз, можно по кодам ошибок и "
        "именам команд). Отвечай строго по найденным фрагментам, не по "
        "догадкам, и указывай источник в формате [файл]. Если ответа в "
        "найденном нет — так и скажи, что в документации ответа нет."
    )


# ---------- бонус: семантический поиск на индексе лаб. 4 ----------
# импорт рядом с единственным потребителем: базовые шаги 1-3 читаются
# отдельно от векторной обвязки
import rag as _rag  # noqa: E402


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
def search_docs_semantic(query: str, limit: int = 3) -> str:
    """Смысловой (векторный) поиск по документации проекта.

    Находит по смыслу, а не по словам: «забрать историю уборок» находит
    сессии. Работает медленнее keyword-поиска (нужен сервер эмбеддингов);
    для точных кодов ошибок и имён команд используй search_docs.
    limit — сколько фрагментов вернуть (1-5, по умолчанию 3).
    """
    try:
        # Индекс собирается при ПЕРВОМ вызове (лениво), а не при старте
        # сервера: сборка требует доступной модели эмбеддингов, и без неё
        # сервер бы вообще не подключался к клиентам. Последующие вызовы
        # получают cache hit по хэшу.
        _rag.load_or_build_index()
        return _rag.vector_search(query, limit=limit)
    except Exception as e:
        return f"ОШИБКА: {e}"


if __name__ == "__main__":
    mcp.run()
