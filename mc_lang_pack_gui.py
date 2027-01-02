#!/usr/bin/env python3
"""Qt Quick (Vulkan / OpenGL) desktop GUI for mc_lang_pack.

The GUI is a thin, thread-safe layer over mc_lang_pack.py: extraction, a
Monaco Editor (the editor behind VS Code) embedded through Qt WebEngine,
resource-pack build and watch.
"""

from __future__ import annotations

import ctypes
import functools
import hashlib
import http.server
import json
import os
import queue
import sys
import threading
import time
import weakref
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QObject,
    Property,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication, QIcon, QPalette
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow, QSGRendererInterface
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWebEngineQuick import QtWebEngineQuick

import mc_lang_pack as mlp

# In a PyInstaller bundle resources live under sys._MEIPASS (the _internal
# folder in onedir builds); in a source checkout they sit next to this file.
if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    HERE = Path(sys._MEIPASS)
else:
    HERE = Path(__file__).resolve().parent
QML_DIR = HERE / "qml"
MONACO_DIR = HERE / "monaco"
ICON_PATH = HERE / "assets" / "icon.svg"
SETTINGS_FILENAME = "gui_settings.json"
RENDERER_ENV = "MC_LANG_PACK_RENDERER"
APP_TITLE = "mc_lang_pack — редактор переводов модов Minecraft"

KNOWN_JARS = {
    "ru_ru", "uk_ua", "be_by", "kk_kz", "en_us", "de_de", "fr_fr", "es_es",
    "it_it", "pt_br", "pl_pl", "tr_tr", "zh_cn", "ja_jp", "ko_kr",
}


def _default_mods_dir() -> str:
    for candidate in mlp.candidate_mods_dirs():
        if candidate.is_dir():
            return str(candidate)
    return str(HERE / "mods")


def default_settings() -> dict[str, Any]:
    return {
        "modsDir": _default_mods_dir(),
        "translationsPath": str(HERE / mlp.DEFAULT_TRANSLATIONS),
        "sourceLang": mlp.DEFAULT_SOURCE,
        "prune": False,
        "skipTranslated": True,
        "lang": mlp.DEFAULT_TARGET_LANG,
        "mcVersion": "1.21.1",
        "packFormat": "",
        "outZip": "",
        "copyTo": "",
        "packName": mlp.DEFAULT_PACK_NAME,
        "description": "",
        "strict": False,
        "watchInterval": 1.0,
        "renderer": "auto",
    }


def _sanitize_settings(raw: dict[str, Any]) -> dict[str, Any]:
    defaults = default_settings()
    result = dict(defaults)
    if not isinstance(raw, dict):
        return result
    str_keys = (
        "modsDir", "translationsPath", "sourceLang", "lang", "mcVersion",
        "packFormat", "outZip", "copyTo", "packName", "description", "renderer",
    )
    bool_keys = ("prune", "skipTranslated", "strict")
    for key in str_keys:
        value = raw.get(key)
        if isinstance(value, str) and len(value) <= 4096:
            result[key] = value
    for key in bool_keys:
        if isinstance(raw.get(key), bool):
            result[key] = raw[key]

    interval = raw.get("watchInterval")
    if isinstance(interval, (int, float)) and not isinstance(interval, bool):
        result["watchInterval"] = max(0.2, min(60.0, float(interval)))

    if result["renderer"] not in ("auto", "vulkan", "opengl"):
        result["renderer"] = "auto"
    if not result["lang"].strip():
        result["lang"] = mlp.DEFAULT_TARGET_LANG
    if not result["sourceLang"].strip():
        result["sourceLang"] = mlp.DEFAULT_SOURCE
    if not result["packName"].strip():
        result["packName"] = mlp.DEFAULT_PACK_NAME
    if not result["modsDir"].strip():
        result["modsDir"] = defaults["modsDir"]
    if not result["translationsPath"].strip():
        result["translationsPath"] = defaults["translationsPath"]
    return result


def settings_path() -> Path:
    return mlp.app_config_dir() / SETTINGS_FILENAME


def load_settings() -> dict[str, Any]:
    try:
        raw = json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        raw = {}
    return _sanitize_settings(raw)


def save_settings(data: dict[str, Any]) -> dict[str, Any]:
    cleaned = _sanitize_settings(data)
    try:
        mlp.atomic_write_text(
            settings_path(),
            json.dumps(cleaned, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        )
    except (OSError, mlp.PackError):
        pass
    return cleaned


def detect_vulkan_available() -> bool:
    """Cheap ctypes probe: is a Vulkan loader and at least one device present?"""
    if sys.platform.startswith("win"):
        names = ["vulkan-1.dll"]
    elif sys.platform == "darwin":
        names = ["libvulkan.dylib", "libvulkan.1.dylib", "/usr/local/lib/libvulkan.dylib"]
    else:
        names = ["libvulkan.so.1", "libvulkan.so"]
    lib = None
    for name in names:
        try:
            lib = ctypes.CDLL(name)
            break
        except OSError:
            continue
    if lib is None:
        return False

    class VkApplicationInfo(ctypes.Structure):
        _fields_ = [
            ("sType", ctypes.c_uint32),
            ("pNext", ctypes.c_void_p),
            ("pApplicationName", ctypes.c_char_p),
            ("applicationVersion", ctypes.c_uint32),
            ("pEngineName", ctypes.c_char_p),
            ("engineVersion", ctypes.c_uint32),
            ("apiVersion", ctypes.c_uint32),
        ]

    class VkInstanceCreateInfo(ctypes.Structure):
        _fields_ = [
            ("sType", ctypes.c_uint32),
            ("pNext", ctypes.c_void_p),
            ("flags", ctypes.c_uint32),
            ("pApplicationInfo", ctypes.POINTER(VkApplicationInfo)),
            ("enabledLayerCount", ctypes.c_uint32),
            ("ppEnabledLayerNames", ctypes.c_void_p),
            ("enabledExtensionCount", ctypes.c_uint32),
            ("ppEnabledExtensionNames", ctypes.c_void_p),
        ]

    try:
        create_instance = lib.vkCreateInstance
        create_instance.argtypes = [
            ctypes.POINTER(VkInstanceCreateInfo),
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        create_instance.restype = ctypes.c_int32
        destroy_instance = lib.vkDestroyInstance
        destroy_instance.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        destroy_instance.restype = None
        enum_devices = lib.vkEnumeratePhysicalDevices
        enum_devices.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.c_void_p,
        ]
        enum_devices.restype = ctypes.c_int32
    except AttributeError:
        return False

    app_info = VkApplicationInfo(
        sType=0,
        pNext=None,
        pApplicationName=b"mc_lang_pack",
        applicationVersion=1,
        pEngineName=b"mc_lang_pack",
        engineVersion=1,
        apiVersion=(1 << 22) | (1 << 12),  # Vulkan 1.1
    )
    create_info = VkInstanceCreateInfo(
        sType=1,
        pNext=None,
        flags=0,
        pApplicationInfo=ctypes.pointer(app_info),
        enabledLayerCount=0,
        ppEnabledLayerNames=None,
        enabledExtensionCount=0,
        ppEnabledExtensionNames=None,
    )
    instance = ctypes.c_void_p()
    try:
        if create_instance(ctypes.byref(create_info), None, ctypes.byref(instance)) != 0:
            return False
        count = ctypes.c_uint32(0)
        if enum_devices(instance, ctypes.byref(count), None) != 0:
            return False
        return count.value > 0
    finally:
        if instance.value:
            try:
                destroy_instance(instance, None)
            except Exception:
                pass


def resolve_renderer(
    cli_renderer: str | None,
    settings: dict[str, Any],
    *,
    vulkan_probe=detect_vulkan_available,
) -> tuple[str, str]:
    """Return (saved_choice, actual_backend) where actual is 'vulkan' or 'opengl'."""
    choice = (
        cli_renderer
        or os.environ.get(RENDERER_ENV)
        or settings.get("renderer")
        or "auto"
    ).strip().lower()
    if choice not in ("auto", "vulkan", "opengl"):
        choice = "auto"
    if choice == "auto":
        try:
            actual = "vulkan" if vulkan_probe() else "opengl"
        except Exception:
            actual = "opengl"
    else:
        actual = choice
    return choice, actual


def _classify_log(text: str) -> str:
    low = text.strip().lower()
    if low.startswith(("ошибка", "не удалось", "неверный", "внутренняя ошибка")):
        return "error"
    if low.startswith(("предупреждение", "остановлено", "внимание")):
        return "warn"
    if low.startswith((
        "готово", "ресурспак собран", "файл перевода сохранён",
        "извлечение завершено", "скопировано",
    )):
        return "success"
    return "info"


def _friendly_error(exc: BaseException) -> str:
    if isinstance(exc, mlp.PackError):
        return str(exc)
    if isinstance(exc, OSError):
        return f"Ошибка ввода-вывода: {exc}"
    return f"Внутренняя ошибка: {type(exc).__name__}: {exc}"


def _gui_clipboard():
    """Return the QClipboard only when a real QGuiApplication exists."""
    app = QGuiApplication.instance()
    if not isinstance(app, QGuiApplication):
        return None
    try:
        return app.clipboard()
    except Exception:
        return None


def _opt_str(opts: dict[str, Any], key: str, default: str = "") -> str:
    value = opts.get(key, default)
    if value is None:
        return default
    return str(value)


def _req_str(opts: dict[str, Any], key: str, label: str) -> str:
    value = _opt_str(opts, key).strip()
    if not value:
        raise mlp.PackError(f"Укажи: {label}")
    return value


def _opt_bool(opts: dict[str, Any], key: str, default: bool = False) -> bool:
    value = opts.get(key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _opt_float(
    opts: dict[str, Any],
    key: str,
    default: float,
    lo: float | None = None,
    hi: float | None = None,
) -> float:
    value = opts.get(key, default)
    try:
        if isinstance(value, bool):
            raise ValueError
        result = float(value)
    except (TypeError, ValueError):
        result = default
    if lo is not None:
        result = max(lo, result)
    if hi is not None:
        result = min(hi, result)
    return result


class _MonacoAssetHandler(http.server.SimpleHTTPRequestHandler):
    """Serve the bundled Monaco assets to Qt WebEngine on loopback only."""

    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript; charset=utf-8",
        ".mjs": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".html": "text/html; charset=utf-8",
        ".svg": "image/svg+xml",
        ".ttf": "font/ttf",
        ".woff": "font/woff",
        ".woff2": "font/woff2",
    }

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        if os.environ.get("MC_LANG_PACK_DEBUG"):
            super().log_message(format, *args)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.split("?", 1)[0] == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        super().do_GET()

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()


class MonacoAssetServer:
    """Tiny loopback HTTP server for static Monaco files.

    Qt WebEngine needs a real HTTP origin for ES modules and workers; file://
    blocks module workers. Serving only the bundled static assets on a random
    127.0.0.1 port keeps the editor fully offline.
    """

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self._server: http.server.ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.url = ""

    def start(self) -> str:
        if not (self.root / "index.html").is_file() or not (self.root / "vs" / "loader.js").is_file():
            raise mlp.PackError(
                f"Ресурсы редактора Monaco не найдены в {self.root}. "
                "Переустанови приложение или зависимости."
            )
        handler = functools.partial(_MonacoAssetHandler, directory=str(self.root))
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        server.daemon_threads = True
        port = server.server_address[1]
        self._server = server
        self.url = f"http://127.0.0.1:{port}/index.html"
        self._thread = threading.Thread(
            target=server.serve_forever,
            kwargs={"poll_interval": 0.2},
            daemon=True,
            name="mc-lang-pack-monaco-http",
        )
        self._thread.start()
        return self.url

    def stop(self) -> None:
        server = self._server
        self._server = None
        self._thread = None
        if server is not None:
            try:
                server.shutdown()
            except Exception:
                pass
            try:
                server.server_close()
            except Exception:
                pass


class MonacoBridge(QObject):
    """QWebChannel bridge between Monaco (JavaScript) and QML/Python."""

    webReady = Signal()
    stateChanged = Signal(bool, bool, int, int, int, int, str)
    cursorChanged = Signal(int, int)
    documentPushed = Signal(str, str)
    saveRequested = Signal(str)
    commandRequested = Signal(str)
    infoMessage = Signal(str)
    errorReported = Signal(str)
    savedConfirmed = Signal()

    @Slot()
    def markWebReady(self) -> None:
        self.webReady.emit()

    @Slot(bool, bool, int, int, int, int, str)
    def reportState(
        self,
        dirty: bool,
        valid: bool,
        total: int,
        translated: int,
        pending: int,
        namespaces: int,
        error: str,
    ) -> None:
        self.stateChanged.emit(
            dirty, valid, total, translated, pending, namespaces, error
        )

    @Slot(int, int)
    def reportCursor(self, line: int, column: int) -> None:
        self.cursorChanged.emit(line, column)

    @Slot(str, str)
    def pushDocument(self, path: str, text: str) -> None:
        self.documentPushed.emit(path, text)

    @Slot(str)
    def requestSave(self, text: str) -> None:
        self.saveRequested.emit(text)

    @Slot(str)
    def sendCommand(self, command: str) -> None:
        self.commandRequested.emit(command)

    @Slot(str)
    def reportInfo(self, message: str) -> None:
        self.infoMessage.emit(message)

    @Slot(str)
    def reportError(self, message: str) -> None:
        self.errorReported.emit(message)

    @Slot()
    def confirmSaved(self) -> None:
        self.savedConfirmed.emit()

    @Slot(str)
    def copyToClipboard(self, text: str) -> None:
        clipboard = _gui_clipboard()
        if clipboard is not None:
            clipboard.setText(str(text or ""))

    @Slot(result=str)
    def clipboardText(self) -> str:
        clipboard = _gui_clipboard()
        return clipboard.text() if clipboard is not None else ""


class Backend(QObject):
    logLine = Signal(str, str)
    busyChanged = Signal()
    statsChanged = Signal()
    extractFinished = Signal("QVariantMap")
    buildFinished = Signal("QVariantMap")
    operationFailed = Signal(str, str)
    watchStateChanged = Signal(bool, str)

    def __init__(
        self,
        *,
        renderer_label: str = "OpenGL",
        renderer_choice: str = "auto",
        actual_renderer: str = "opengl",
        settings: dict[str, Any] | None = None,
        monaco_url: str = "",
    ) -> None:
        super().__init__()
        self._settings = _sanitize_settings(settings or load_settings())
        self._renderer_label = renderer_label
        self._renderer_choice = renderer_choice
        self._actual_renderer = actual_renderer
        self._monaco_url = monaco_url
        self._events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._busy_kind = ""
        self._watch_stop = threading.Event()
        self._watch_thread: threading.Thread | None = None
        self._stats_cache: dict[str, Any] = {}
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        # Connect through a weak reference so the timer does not keep the
        # QObject in a Python reference cycle. Otherwise cyclic GC may destroy
        # an old Backend from a worker thread (observed as a Windows crash).
        backend_ref = weakref.ref(self)

        def _poll_backend() -> None:
            instance = backend_ref()
            if instance is not None:
                instance._poll_events()

        self._timer.timeout.connect(_poll_backend)
        self._timer.start()

    # ------------------------------------------------------------------
    # Properties and simple slots
    # ------------------------------------------------------------------

    @Property(bool, notify=busyChanged)
    def busy(self) -> bool:
        return bool(self._busy_kind)

    @Property(str, notify=busyChanged)
    def busyKind(self) -> str:
        return self._busy_kind

    @Property(str, constant=True)
    def appVersion(self) -> str:
        return mlp.APP_VERSION

    @Property(str, constant=True)
    def rendererLabel(self) -> str:
        return self._renderer_label

    @Property(str, constant=True)
    def rendererChoice(self) -> str:
        return self._renderer_choice

    @Property(str, constant=True)
    def actualRenderer(self) -> str:
        return self._actual_renderer

    @Property(str, constant=True)
    def monacoUrl(self) -> str:
        return self._monaco_url

    @Slot(result="QVariantMap")
    def getSettings(self) -> dict[str, Any]:
        return dict(self._settings)

    @Slot("QVariantMap", result="QVariantMap")
    def saveSettings(self, data: dict[str, Any]) -> dict[str, Any]:
        merged = dict(self._settings)
        merged.update(data if isinstance(data, dict) else {})
        self._settings = save_settings(merged)
        return dict(self._settings)

    @Slot("QUrl", result=str)
    def urlToPath(self, url: QUrl) -> str:
        return url.toLocalFile()

    @Slot(str)
    def openFolder(self, path: str) -> None:
        if not path:
            return
        target = Path(path).expanduser()
        if target.is_file() or (not target.exists() and target.suffix):
            target = target.parent
        if not target.is_dir():
            self._main_log(f"Папка не найдена: {target}", "warn")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    @Slot(str)
    def logMessage(self, text: str) -> None:
        self._main_log(text, "info")

    @Slot(str)
    def copyToClipboard(self, text: str) -> None:
        clipboard = _gui_clipboard()
        if clipboard is not None:
            clipboard.setText(str(text or ""))

    @Slot(result=str)
    def clipboardText(self) -> str:
        clipboard = _gui_clipboard()
        return clipboard.text() if clipboard is not None else ""

    # ------------------------------------------------------------------
    # Event pump (worker threads -> main thread)
    # ------------------------------------------------------------------

    def _main_log(self, text: str, level: str | None = None) -> None:
        self.logLine.emit(str(text), level or _classify_log(str(text)))

    def _worker_log(self, text: str, level: str | None = None) -> None:
        self._events.put(("log", (str(text), level or _classify_log(str(text)))))

    def _poll_events(self) -> None:
        for _ in range(500):
            try:
                kind, payload = self._events.get_nowait()
            except queue.Empty:
                break
            self._dispatch(kind, payload)

    def _set_busy(self, kind: str) -> None:
        if self._busy_kind != kind:
            self._busy_kind = kind
            self.busyChanged.emit()

    def _dispatch(self, kind: str, payload: Any) -> None:
        if kind == "log":
            text, level = payload
            self.logLine.emit(text, level)
        elif kind == "stats_changed":
            self.statsChanged.emit()
        elif kind == "extract_done":
            self._set_busy("")
            self._stats_cache = {}
            self.extractFinished.emit(payload)
            self.statsChanged.emit()
        elif kind == "extract_error":
            self._set_busy("")
            self.operationFailed.emit("extract", payload)
        elif kind == "build_done":
            if payload.get("source") == "main":
                self._set_busy("")
            self.buildFinished.emit(payload)
        elif kind == "build_error":
            source = payload.get("source", "main") if isinstance(payload, dict) else "main"
            message = payload.get("message", "") if isinstance(payload, dict) else str(payload)
            if source == "main":
                self._set_busy("")
                self.operationFailed.emit("build", message)
            else:
                self.logLine.emit(f"Ошибка автосборки: {message}", "error")
        elif kind == "watch_state":
            enabled, message = payload
            self.watchStateChanged.emit(enabled, message)
        else:
            self.logLine.emit(f"Неизвестное событие: {kind}", "warn")

    # ------------------------------------------------------------------
    # Stats
    # ------------------------------------------------------------------

    def _compute_stats(self, path_str: str) -> dict[str, Any]:
        empty = {
            "exists": False, "path": path_str, "total": 0, "translated": 0,
            "pending": 0, "namespaces": 0, "progress": 0.0, "error": "", "mtime": 0,
        }
        if not path_str.strip():
            empty["error"] = "Файл перевода не указан"
            return empty
        path = Path(path_str).expanduser()
        try:
            st = path.stat()
        except FileNotFoundError:
            empty["error"] = "Файл перевода ещё не создан — выполни извлечение"
            return empty
        except OSError as exc:
            empty["error"] = f"Не удалось прочитать файл: {exc}"
            return empty
        mtime = st.st_mtime_ns
        if (
            self._stats_cache.get("path") == str(path)
            and self._stats_cache.get("mtime") == mtime
            and self._stats_cache.get("size") == st.st_size
        ):
            return dict(self._stats_cache["data"])
        try:
            data = mlp.load_translations(path)
        except Exception as exc:
            empty["exists"] = True
            empty["mtime"] = mtime
            empty["error"] = _friendly_error(exc)
            self._stats_cache = {"path": str(path), "mtime": mtime, "size": st.st_size, "data": empty}
            return dict(empty)
        total = translated = pending = 0
        for entries in data.values():
            for item in entries.values():
                total += 1
                if item["translation"].strip():
                    translated += 1
                elif item["source"].strip():
                    pending += 1
        result = {
            "exists": True,
            "path": str(path),
            "total": total,
            "translated": translated,
            "pending": pending,
            "namespaces": len(data),
            "progress": (translated / total) if total else 0.0,
            "error": "",
            "mtime": mtime,
        }
        self._stats_cache = {"path": str(path), "mtime": mtime, "size": st.st_size, "data": result}
        return dict(result)

    @Slot(str, result="QVariantMap")
    def stats(self, path: str) -> dict[str, Any]:
        return self._compute_stats(path)

    # ------------------------------------------------------------------
    # Editor file access
    # ------------------------------------------------------------------

    @Slot(str, result="QVariantMap")
    def readEditorFile(self, path_str: str) -> dict[str, Any]:
        path_text = str(path_str or "")
        result: dict[str, Any] = {
            "ok": False, "exists": False, "path": path_text, "text": "",
            "error": "", "mtime": 0, "size": 0,
        }
        if not path_text.strip():
            result["error"] = "Файл перевода не указан"
            return result
        path = Path(path_text).expanduser()
        result["path"] = str(path)
        try:
            st = path.stat()
        except FileNotFoundError:
            result["error"] = "Файл перевода ещё не создан — выполни извлечение строк."
            return result
        except OSError as exc:
            result["error"] = f"Не удалось прочитать файл: {exc}"
            return result
        if not path.is_file():
            result["error"] = f"Это не файл: {path}"
            return result
        try:
            text = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            result["error"] = "Файл перевода не в кодировке UTF-8"
            return result
        except OSError as exc:
            result["error"] = f"Не удалось прочитать файл: {exc}"
            return result
        result.update(ok=True, exists=True, text=text, mtime=st.st_mtime_ns, size=st.st_size)
        return result

    @Slot(str, str, result="QVariantMap")
    def saveEditorFile(self, path_str: str, text: str) -> dict[str, Any]:
        path_text = str(path_str or "")
        result: dict[str, Any] = {
            "ok": False, "path": path_text, "error": "", "mtime": 0, "size": 0,
            "total": 0, "translated": 0, "pending": 0, "namespaces": 0,
        }
        if not path_text.strip():
            result["error"] = "Файл перевода не указан"
            return result
        path = Path(path_text).expanduser()
        result["path"] = str(path)
        try:
            data = mlp.parse_translations_text(str(text), path)
        except mlp.PackError as exc:
            result["error"] = str(exc)
            return result
        try:
            mlp.atomic_write_text(path, str(text))
            st = path.stat()
        except (OSError, mlp.PackError) as exc:
            result["error"] = f"Не удалось сохранить файл: {exc}"
            return result
        total = translated = pending = 0
        for entries in data.values():
            for item in entries.values():
                total += 1
                if item["translation"].strip():
                    translated += 1
                elif item["source"].strip():
                    pending += 1
        result.update(
            ok=True, mtime=st.st_mtime_ns, size=st.st_size, total=total,
            translated=translated, pending=pending, namespaces=len(data),
        )
        self._stats_cache = {}
        self._main_log(f"Файл перевода сохранён: {path} ({translated}/{total} переведено)", "success")
        self.statsChanged.emit()
        return result

    # ------------------------------------------------------------------
    # Compact format for neural networks (editor helpers)
    # ------------------------------------------------------------------

    @Slot(str, bool, result="QVariantMap")
    def compactFromJson(self, json_text: str, pending_only: bool) -> dict[str, Any]:
        result: dict[str, Any] = {
            "ok": False, "text": "", "error": "",
            "entries": 0, "total": 0, "namespaces": 0,
        }
        try:
            data = mlp.parse_translations_text(str(json_text or ""), "<редактор>")
            text = mlp.dump_compact(data, pending_only=bool(pending_only))
            result.update(
                ok=True,
                text=text,
                entries=mlp.compact_entry_count(data, pending_only=bool(pending_only)),
                total=mlp.compact_entry_count(data),
                namespaces=len(data),
            )
        except Exception as exc:
            result["error"] = _friendly_error(exc)
        return result

    @Slot(str, str, bool, result="QVariantMap")
    def jsonFromCompact(
        self, base_json: str, compact_text: str, replace: bool
    ) -> dict[str, Any]:
        result: dict[str, Any] = {
            "ok": False, "text": "", "error": "",
            "total": 0, "namespaces": 0, "added": 0, "updated": 0,
            "unchanged": 0, "kept": 0, "replaced": bool(replace),
        }
        try:
            output_text, data, stats = mlp.generate_from_compact(
                str(compact_text or ""),
                str(base_json or ""),
                replace=bool(replace),
                path="<редактор>",
            )
            if stats is None:
                total = mlp.compact_entry_count(data)
                namespaces = len(data)
                added = total
                updated = unchanged = kept = 0
            else:
                total = stats.total
                namespaces = stats.namespaces
                added = stats.added
                updated = stats.updated
                unchanged = stats.unchanged
                kept = stats.kept
            result.update(
                ok=True, text=output_text, total=total, namespaces=namespaces,
                added=added, updated=updated, unchanged=unchanged, kept=kept,
            )
        except Exception as exc:
            result["error"] = _friendly_error(exc)
        return result

    def _start_worker(self, kind: str, target, *args) -> bool:
        if self._busy_kind:
            self._main_log("Дождись завершения текущей операции.", "warn")
            return False
        self._set_busy(kind)
        thread = threading.Thread(
            target=target, args=args, daemon=True, name=f"mc-lang-pack-{kind}"
        )
        thread.start()
        return True

    # ------------------------------------------------------------------
    # Extract
    # ------------------------------------------------------------------

    @Slot("QVariantMap")
    def extract(self, opts: dict[str, Any]) -> None:
        self._start_worker("extract", self._worker_extract, dict(opts or {}))

    def _worker_extract(self, opts: dict[str, Any]) -> None:
        try:
            mods_dir = Path(_req_str(opts, "modsDir", "папка с модами")).expanduser()
            out_path = Path(_req_str(opts, "translationsPath", "файл перевода")).expanduser()
            sources = mlp.parse_sources(_opt_str(opts, "sourceLang", mlp.DEFAULT_SOURCE) or mlp.DEFAULT_SOURCE)
            prune = _opt_bool(opts, "prune", False)
            target_lang = _opt_str(opts, "targetLang", mlp.DEFAULT_TARGET_LANG) or mlp.DEFAULT_TARGET_LANG
            skip_translated = _opt_bool(opts, "skipTranslated", True)
            self._worker_log(f"Извлечение строк: {mods_dir} -> {out_path}")
            stats, changed = mlp.extract_mods(
                mods_dir, out_path, sources, prune=prune,
                warn=lambda message: self._worker_log(message, "warn"),
                target_lang=target_lang,
                skip_translated=skip_translated,
            )
            self._worker_log(
                f"Просмотрено jar-файлов: {stats.jars_total}; с нужными lang-файлами: "
                f"{stats.jars_with_lang}"
            )
            if stats.skipped_translated:
                self._worker_log(
                    f"Пропущено строк с готовым переводом в jar ({target_lang}): "
                    f"{stats.skipped_translated}"
                )
            self._worker_log(
                f"Нужно перевести строк: {stats.total_keys} (новых: {stats.new_keys}); "
                f"сохранено существующих переводов: {stats.preserved_translations}"
            )
            if stats.removed_translated:
                self._worker_log(
                    f"Удалено из файла строк с готовым переводом в jar: "
                    f"{stats.removed_translated}"
                )
            if stats.kept_translated:
                self._worker_log(
                    f"Сохранено твоих переводов для строк с готовым переводом в jar: "
                    f"{stats.kept_translated} (удалить их можно галочкой "
                    "«Удалять устаревшие ключи»)."
                )
            if stats.obsolete_kept:
                self._worker_log(
                    f"Ключей, которых больше нет в модах, сохранено: {stats.obsolete_kept} "
                    "(удалить их можно галочкой «Удалять устаревшие ключи»)."
                )
            if prune and stats.removed:
                self._worker_log(f"Удалено устаревших ключей: {stats.removed}")
            self._worker_log(f"Файл перевода: {out_path}")
            if stats.errors:
                self._worker_log(f"Предупреждение: ошибок чтения файлов: {stats.errors}", "warn")
            if stats.conflicts:
                self._worker_log(
                    f"Предупреждение: конфликтов одинаковых ключей с разным текстом: "
                    f"{len(stats.conflicts)} (оставлен первый по алфавиту jar)",
                    "warn",
                )
                for conflict in stats.conflicts[:10]:
                    self._worker_log(f"  - {conflict}", "warn")
            if changed:
                self._worker_log(
                    f"Предупреждение: исходный английский текст изменился у {len(changed)} "
                    "ключ(ей); переводы сохранены, но их стоит проверить.",
                    "warn",
                )
                for namespace, key, old_source, new_source in changed[:10]:
                    self._worker_log(
                        f"  - {namespace}/{key}: {mlp._short(old_source)!r} -> "
                        f"{mlp._short(new_source)!r}",
                        "warn",
                    )
            self._worker_log(
                f"Извлечение завершено: нужно перевести {stats.total_keys} строк, "
                f"новых {stats.new_keys}.",
                "success",
            )
            self._events.put((
                "extract_done",
                {
                    "jarsTotal": stats.jars_total,
                    "jarsWithLang": stats.jars_with_lang,
                    "totalKeys": stats.total_keys,
                    "newKeys": stats.new_keys,
                    "preserved": stats.preserved_translations,
                    "skippedTranslated": stats.skipped_translated,
                    "removedTranslated": stats.removed_translated,
                    "keptTranslated": stats.kept_translated,
                    "targetLang": target_lang,
                    "obsoleteKept": stats.obsolete_kept,
                    "removed": stats.removed,
                    "errors": stats.errors,
                    "conflicts": len(stats.conflicts),
                    "changed": len(changed),
                    "outPath": str(out_path),
                },
            ))
        except Exception as exc:
            self._events.put(("extract_error", _friendly_error(exc)))

    # ------------------------------------------------------------------
    # Build and watch
    # ------------------------------------------------------------------

    @Slot("QVariantMap")
    def build(self, opts: dict[str, Any]) -> None:
        self._start_worker("build", self._worker_build, dict(opts or {}), "main")

    def _worker_build(self, opts: dict[str, Any], source: str) -> None:
        try:
            translations_path = Path(
                _req_str(opts, "translationsPath", "файл перевода")
            ).expanduser()
            lang = _opt_str(opts, "lang", mlp.DEFAULT_TARGET_LANG).strip() or mlp.DEFAULT_TARGET_LANG
            out_str = _opt_str(opts, "outZip", "").strip()
            out_path = Path(out_str).expanduser() if out_str else None
            copy_str = _opt_str(opts, "copyTo", "").strip()
            copy_to = Path(copy_str).expanduser() if copy_str else None
            pack_name = (
                _opt_str(opts, "packName", mlp.DEFAULT_PACK_NAME).strip()
                or mlp.DEFAULT_PACK_NAME
            )
            description = _opt_str(opts, "description", "").strip() or None
            mc_version = _opt_str(opts, "mcVersion", "").strip() or None
            pack_format = _opt_str(opts, "packFormat", "").strip() or None
            strict = _opt_bool(opts, "strict", False)
            stamp = time.strftime("%H:%M:%S")
            if source == "watch":
                self._worker_log(f"[{stamp}] Файл перевода изменился — пересобираю ресурспак…")
            else:
                self._worker_log("Сборка ресурспака…")
            stats = mlp.build_pack(
                translations_path=translations_path,
                lang=lang,
                out_path=out_path,
                pack_name=pack_name,
                description=description,
                mc_version=mc_version,
                pack_format=pack_format,
                copy_to=copy_to,
                strict=strict,
                warn=lambda message: self._worker_log(message, "warn"),
            )
            version = stats.pack_version
            format_text = f"{version.major}.{version.minor}" if version.minor else str(version.major)
            prefix = f"[{time.strftime('%H:%M:%S')}] " if source == "watch" else ""
            self._worker_log(f"{prefix}Ресурспак собран: {stats.out_path}", "success")
            self._worker_log(
                f"{prefix}Язык: {stats.lang}; namespace: {stats.namespaces}; "
                f"переведённых строк: {stats.translated}; пропущено пустых: {stats.skipped}",
                "info",
            )
            self._worker_log(
                f"{prefix}pack.mcmeta: {version.label} (resource format {format_text})",
                "info",
            )
            if stats.warnings:
                self._worker_log(
                    f"{prefix}Предупреждений о плейсхолдерах: {len(stats.warnings)}",
                    "warn",
                )
            if stats.copied_to is not None:
                self._worker_log(f"{prefix}Скопировано в: {stats.copied_to}", "info")
            if source == "main" and mc_version is None and pack_format is None:
                self._worker_log(
                    f"Совет: версия не была указана, pack.mcmeta сделан для Minecraft "
                    f"{mlp.LATEST_KNOWN_MC}. Выбери версию в поле «Версия Minecraft».",
                    "info",
                )
            self._events.put((
                "build_done",
                {
                    "source": source,
                    "outPath": str(stats.out_path),
                    "copiedTo": str(stats.copied_to) if stats.copied_to is not None else "",
                    "lang": stats.lang,
                    "namespaces": stats.namespaces,
                    "translated": stats.translated,
                    "skipped": stats.skipped,
                    "warnings": list(stats.warnings[:100]),
                    "warningCount": len(stats.warnings),
                    "packLabel": version.label,
                    "packFormat": format_text,
                },
            ))
        except Exception as exc:
            self._events.put((
                "build_error",
                {"source": source, "message": _friendly_error(exc)},
            ))

    @Slot(bool, "QVariantMap")
    def setWatch(self, enabled: bool, opts: dict[str, Any]) -> None:
        self._stop_watch_thread()
        if not enabled:
            self.watchStateChanged.emit(False, "Автосборка выключена")
            self._main_log("Автосборка выключена.", "info")
            return
        options = dict(opts or {})
        path_str = _opt_str(options, "translationsPath", "").strip()
        if not path_str:
            message = "Не указан файл перевода"
            self.watchStateChanged.emit(False, message)
            self._main_log(f"Автосборка не запущена: {message}.", "warn")
            return
        path = Path(path_str).expanduser()
        if not path.is_file():
            message = f"Файл перевода не найден: {path}"
            self.watchStateChanged.emit(False, message)
            self._main_log(f"Автосборка не запущена: {message}.", "warn")
            return
        self._watch_stop = threading.Event()
        stop = self._watch_stop
        thread = threading.Thread(
            target=self._watch_loop,
            args=(stop, options, path),
            daemon=True,
            name="mc-lang-pack-watch",
        )
        self._watch_thread = thread
        interval = _opt_float(options, "watchInterval", 1.0, 0.2, 60.0)
        thread.start()
        message = f"Слежу за {path} (интервал {interval:g} с)"
        self.watchStateChanged.emit(True, message)
        self._main_log(f"Автосборка включена: {message}", "success")

    def _stop_watch_thread(self) -> None:
        try:
            self._watch_stop.set()
        except Exception:
            pass
        thread = self._watch_thread
        self._watch_thread = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=0.5)

    def _watch_loop(self, stop: threading.Event, opts: dict[str, Any], path: Path) -> None:
        interval = _opt_float(opts, "watchInterval", 1.0, 0.2, 60.0)
        last_digest: str | None = None
        missing_reported = False
        while not stop.is_set():
            digest: str | None = None
            try:
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                missing_reported = False
            except FileNotFoundError:
                if not missing_reported:
                    self._worker_log(f"Файл перевода пропал: {path}", "warn")
                    missing_reported = True
            except OSError as exc:
                self._worker_log(f"Не удалось прочитать {path}: {exc}", "warn")
            if digest is not None and digest != last_digest and not stop.is_set():
                last_digest = digest
                self._worker_build(opts, "watch")
            stop.wait(interval)

    # ------------------------------------------------------------------
    # Shutdown
    # ------------------------------------------------------------------

    @Slot()
    def shutdown(self) -> None:
        self._stop_watch_thread()
        try:
            self._timer.stop()
            self._timer.timeout.disconnect()
        except Exception:
            pass


def _qml_error_handler(warnings: list[Any]) -> None:
    if os.environ.get("MC_LANG_PACK_DEBUG"):
        for warning in warnings:
            print(f"QML: {warning.toString()}", file=sys.stderr)


def apply_dark_palette(app: QGuiApplication) -> None:
    """Dark palette for the Basic Qt Quick Controls style used by the app."""
    palette = QPalette()
    colors = {
        QPalette.ColorRole.Window: "#0e1118",
        QPalette.ColorRole.WindowText: "#e9edf6",
        QPalette.ColorRole.Base: "#1e2435",
        QPalette.ColorRole.AlternateBase: "#171c29",
        QPalette.ColorRole.Text: "#e9edf6",
        QPalette.ColorRole.Button: "#1e2435",
        QPalette.ColorRole.ButtonText: "#e9edf6",
        QPalette.ColorRole.Highlight: "#ff7a45",
        QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.ToolTipBase: "#171c29",
        QPalette.ColorRole.ToolTipText: "#e9edf6",
        QPalette.ColorRole.PlaceholderText: "#8d99b3",
        QPalette.ColorRole.Link: "#65a9ff",
        QPalette.ColorRole.BrightText: "#ffffff",
    }
    for role, value in colors.items():
        palette.setColor(role, QColor(value))
    app.setPalette(palette)


def configure_webengine_chromium_flags(platform_name: str | None = None) -> None:
    """Keep the embedded Monaco page renderable under Wayland compositors.

    Qt Quick renders with OpenGL while Chromium's GPU process may fall back to
    Vulkan on Wayland (for example with ShojiWM), which leaves the
    WebEngineView black even though Monaco loaded. Text editing does not need
    GPU compositing, so use Chromium's software path unless the user already
    passed explicit flags.
    """
    if not (platform_name or sys.platform).startswith("linux"):
        return
    on_wayland = bool(os.environ.get("WAYLAND_DISPLAY")) or (
        os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
    )
    if not on_wayland:
        return
    current = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    tokens = current.split()
    if "--disable-gpu" not in tokens and "--use-gl" not in current:
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (
            f"{current} --disable-gpu".strip()
        )


def run_gui(renderer: str | None = None) -> int:
    settings = load_settings()
    renderer_choice, actual_renderer = resolve_renderer(renderer, settings)
    settings["renderer"] = renderer_choice
    if actual_renderer == "vulkan":
        QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Vulkan)
    else:
        QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.OpenGL)

    # Qt WebEngine embeds a Chromium process. The bundled page is fully offline
    # and served from 127.0.0.1. On Linux the Chromium sandbox is frequently
    # unavailable (AppImage, containers, restricted user namespaces), so disable
    # it unless the user explicitly overrides the variable. This also keeps the
    # offscreen CI smoke test working as root.
    if sys.platform.startswith("linux"):
        os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")

    configure_webengine_chromium_flags()

    # Qt WebEngine must be initialized before the QGuiApplication is created.
    QtWebEngineQuick.initialize()

    app = QGuiApplication.instance()
    if app is None:
        app = QGuiApplication(sys.argv[:1])
    app.setApplicationName("mc_lang_pack")
    app.setOrganizationName("mc_lang_pack")
    app.setApplicationDisplayName("mc_lang_pack")
    app.setApplicationVersion(mlp.APP_VERSION)
    if sys.platform.startswith("win"):
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "io.github.confing_sys.mc_lang_pack"
            )
        except Exception:
            pass
    if ICON_PATH.is_file():
        app.setWindowIcon(QIcon(str(ICON_PATH)))
    apply_dark_palette(app)
    # Basic + our own QML component backgrounds renders consistently across
    # platforms (Material's floating placeholder clashes with custom fields).
    QQuickStyle.setStyle("Basic")

    asset_server = MonacoAssetServer(MONACO_DIR)
    try:
        monaco_url = asset_server.start()
    except Exception as exc:
        asset_server.stop()
        raise mlp.PackError(_friendly_error(exc)) from None

    try:
        backend = Backend(
            renderer_label="Vulkan" if actual_renderer == "vulkan" else "OpenGL",
            renderer_choice=renderer_choice,
            actual_renderer=actual_renderer,
            settings=settings,
            monaco_url=monaco_url,
        )
        bridge = MonacoBridge()
        # Keep both objects alive until the application object is destroyed, so
        # QML/WebChannel bindings don't see null objects during engine teardown.
        backend.setParent(app)
        bridge.setParent(app)
        engine = QQmlApplicationEngine(app)
        engine.warnings.connect(_qml_error_handler)
        engine.rootContext().setContextProperty("backend", backend)
        engine.rootContext().setContextProperty("editorBridge", bridge)
        engine.load(QUrl.fromLocalFile(str(QML_DIR / "Main.qml")))
        if not engine.rootObjects():
            raise mlp.PackError(
                "Не удалось загрузить графический интерфейс. Проверь установку "
                "PySide6-WebEngine (pip install -r requirements.txt) и запусти "
                "с MC_LANG_PACK_DEBUG=1."
            )
        app.aboutToQuit.connect(backend.shutdown)

        smoke_ms = os.environ.get("MC_LANG_PACK_SMOKE_EXIT_MS")
        if smoke_ms:
            def _smoke_exit() -> None:
                report_path = os.environ.get("MC_LANG_PACK_SMOKE_REPORT")
                if report_path:
                    roots = engine.rootObjects()
                    ready = bool(roots and roots[0].property("editorReady"))
                    try:
                        Path(report_path).write_text(
                            json.dumps({"editorReady": ready}) + "\n",
                            encoding="utf-8",
                        )
                    except OSError:
                        pass
                app.quit()

            try:
                QTimer.singleShot(max(100, int(smoke_ms)), _smoke_exit)
            except ValueError:
                pass

        exit_code = int(app.exec())
        # Destroy the QML tree while the context properties still exist;
        # otherwise Qt re-evaluates bindings after they are cleared.
        for obj in list(engine.rootObjects()):
            obj.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        QCoreApplication.processEvents()
        return exit_code
    finally:
        asset_server.stop()


if __name__ == "__main__":
    try:
        raise SystemExit(run_gui())
    except mlp.PackError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        raise SystemExit(2)
