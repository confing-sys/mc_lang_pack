#!/usr/bin/env python3
"""Qt Quick (Vulkan / OpenGL) desktop GUI for mc_lang_pack.

The GUI is a thin, thread-safe layer over mc_lang_pack.py: extraction,
Mistral AI translation, secure key storage, resource-pack build and watch.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import queue
import stat
import sys
import threading
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import QCoreApplication, QEvent, QObject, Property, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication, QIcon, QPalette
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow, QSGRendererInterface
from PySide6.QtQuickControls2 import QQuickStyle

import mc_lang_pack as mlp

# In a PyInstaller bundle resources live under sys._MEIPASS (the _internal
# folder in onedir builds); in a source checkout they sit next to this file.
if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    HERE = Path(sys._MEIPASS)
else:
    HERE = Path(__file__).resolve().parent
QML_DIR = HERE / "qml"
ICON_PATH = HERE / "assets" / "icon.svg"
SETTINGS_FILENAME = "gui_settings.json"
RENDERER_ENV = "MC_LANG_PACK_RENDERER"
APP_TITLE = "mc_lang_pack — перевод модов Minecraft через Mistral AI"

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
        "lang": mlp.DEFAULT_TARGET_LANG,
        "model": mlp.DEFAULT_MODEL,
        "batchSize": 20,
        "limit": 0,
        "force": False,
        "timeout": 120.0,
        "retries": 4,
        "keyBackend": "auto",
        "verifyKey": True,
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
        "modsDir", "translationsPath", "sourceLang", "lang", "model",
        "keyBackend", "mcVersion", "packFormat", "outZip", "copyTo",
        "packName", "description", "renderer",
    )
    bool_keys = ("prune", "force", "verifyKey", "strict")
    for key in str_keys:
        value = raw.get(key)
        if isinstance(value, str) and len(value) <= 4096:
            result[key] = value
    for key in bool_keys:
        if isinstance(raw.get(key), bool):
            result[key] = raw[key]

    def clamp_int(key: str, lo: int, hi: int) -> None:
        value = raw.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            result[key] = max(lo, min(hi, int(value)))

    clamp_int("batchSize", 1, 100)
    clamp_int("limit", 0, 1_000_000)
    clamp_int("retries", 1, 20)
    timeout = raw.get("timeout")
    if isinstance(timeout, (int, float)) and not isinstance(timeout, bool):
        result["timeout"] = max(1.0, min(3600.0, float(timeout)))
    interval = raw.get("watchInterval")
    if isinstance(interval, (int, float)) and not isinstance(interval, bool):
        result["watchInterval"] = max(0.2, min(60.0, float(interval)))

    if result["keyBackend"] not in ("auto", "keyring", "vault"):
        result["keyBackend"] = "auto"
    if result["renderer"] not in ("auto", "vulkan", "opengl"):
        result["renderer"] = "auto"
    if not result["lang"].strip():
        result["lang"] = mlp.DEFAULT_TARGET_LANG
    if not result["model"].strip():
        result["model"] = mlp.DEFAULT_MODEL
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
        "готово", "ресурспак собран", "ключ принят", "api-ключ сохранён",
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


def _opt_int(
    opts: dict[str, Any], key: str, default: int, lo: int | None = None, hi: int | None = None
) -> int:
    value = opts.get(key, default)
    try:
        if isinstance(value, bool):
            raise ValueError
        result = int(float(value))
    except (TypeError, ValueError):
        result = default
    if lo is not None:
        result = max(lo, result)
    if hi is not None:
        result = min(hi, result)
    return result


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


class Backend(QObject):
    logLine = Signal(str, str)
    busyChanged = Signal()
    statsChanged = Signal()
    keyStatusChanged = Signal()
    extractFinished = Signal("QVariantMap")
    translateProgress = Signal("QVariantMap")
    translationFinished = Signal("QVariantMap")
    buildFinished = Signal("QVariantMap")
    operationFailed = Signal(str, str)
    keyActionFinished = Signal(bool, str)
    vaultPasswordRequired = Signal(str, str)
    watchStateChanged = Signal(bool, str)

    def __init__(
        self,
        *,
        renderer_label: str = "OpenGL",
        renderer_choice: str = "auto",
        actual_renderer: str = "opengl",
        settings: dict[str, Any] | None = None,
    ) -> None:
        super().__init__()
        self._settings = _sanitize_settings(settings or load_settings())
        self._renderer_label = renderer_label
        self._renderer_choice = renderer_choice
        self._actual_renderer = actual_renderer
        self._events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._busy_kind = ""
        self._cancel_event = threading.Event()
        self._watch_stop = threading.Event()
        self._watch_thread: threading.Thread | None = None
        self._watch_pause = threading.Event()
        self._key_status: dict[str, Any] = {}
        self._stats_cache: dict[str, Any] = {}
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._poll_events)
        self._timer.start()
        self.refreshKeyStatus()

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
            self.extractFinished.emit(payload)
            self.statsChanged.emit()
        elif kind == "extract_error":
            self._set_busy("")
            self.operationFailed.emit("extract", payload)
        elif kind == "translate_progress":
            self.translateProgress.emit(payload)
        elif kind == "translate_done":
            self._watch_pause.clear()
            self._set_busy("")
            self.translationFinished.emit(payload)
            self.statsChanged.emit()
        elif kind == "translate_error":
            self._watch_pause.clear()
            self._set_busy("")
            self.operationFailed.emit("translate", payload)
        elif kind == "vault_required":
            purpose, message = payload
            self._watch_pause.clear()
            self._set_busy("")
            self.vaultPasswordRequired.emit(purpose, message)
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
        elif kind == "key_done":
            self._set_busy("")
            ok, message = payload
            self.refreshKeyStatus()
            self.keyActionFinished.emit(ok, message)
        elif kind == "key_error":
            self._set_busy("")
            self.keyActionFinished.emit(False, payload)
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
                has_translation = bool(item["translation"].strip())
                if has_translation:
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
    # API key status / actions
    # ------------------------------------------------------------------

    def _compute_key_status(self) -> dict[str, Any]:
        env_name = mlp.MISTRAL_ENV_VAR
        env_set = bool(os.environ.get(env_name))
        backend_name = mlp.keyring_backend_name()
        keyring_available = backend_name is not None
        keyring_has = False
        if keyring_available:
            try:
                keyring_has = mlp.keyring_get_key() is not None
            except Exception:
                keyring_has = False
        vault = mlp.vault_path()
        vault_exists = vault.is_file()
        perm_warning = ""
        if vault_exists and os.name != "nt":
            try:
                mode = stat.S_IMODE(vault.stat().st_mode)
                if mode & 0o077:
                    perm_warning = f"слишком широкие права {oct(mode)} (нужно 0o600)"
            except OSError:
                pass
        if env_set:
            active = "env"
        elif keyring_has:
            active = "keyring"
        elif vault_exists:
            active = "vault"
        else:
            active = "none"
        return {
            "envSet": env_set,
            "envName": env_name,
            "keyringAvailable": keyring_available,
            "keyringBackend": backend_name or "",
            "keyringHasKey": keyring_has,
            "vaultPath": str(vault),
            "vaultExists": vault_exists,
            "vaultPermWarning": perm_warning,
            "activeSource": active,
            "vaultNeedsPassword": active == "vault",
            "vaultMinPasswordLen": mlp.VAULT_MIN_PASSWORD_LEN,
        }

    @Slot()
    def refreshKeyStatus(self) -> None:
        self._key_status = self._compute_key_status()
        self.keyStatusChanged.emit()

    @Slot(result="QVariantMap")
    def keyStatus(self) -> dict[str, Any]:
        if not self._key_status:
            self._key_status = self._compute_key_status()
        return dict(self._key_status)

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
            self._worker_log(f"Извлечение строк: {mods_dir} -> {out_path}")
            stats, changed = mlp.extract_mods(
                mods_dir, out_path, sources, prune=prune,
                warn=lambda message: self._worker_log(message, "warn"),
            )
            self._worker_log(
                f"Просмотрено jar-файлов: {stats.jars_total}; с нужными lang-файлами: "
                f"{stats.jars_with_lang}"
            )
            self._worker_log(
                f"Найдено строк: {stats.total_keys} (новых: {stats.new_keys}); "
                f"сохранено существующих переводов: {stats.preserved_translations}"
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
                f"Извлечение завершено: {stats.total_keys} строк, "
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
    # Translate
    # ------------------------------------------------------------------

    @Slot("QVariantMap", str)
    def startTranslate(self, opts: dict[str, Any], vault_password: str = "") -> None:
        if self._busy_kind:
            self._main_log("Дождись завершения текущей операции.", "warn")
            return
        self._cancel_event.clear()
        self._watch_pause.set()
        self._start_worker("translate", self._worker_translate, dict(opts or {}), vault_password)

    @Slot()
    def cancelTranslate(self) -> None:
        if self._busy_kind == "translate":
            self._cancel_event.set()
            self._main_log(
                "Останавливаю после текущего пакета (уже переведённое сохранится)…",
                "warn",
            )

    def _worker_translate(self, opts: dict[str, Any], vault_password: str) -> None:
        api_key = ""
        try:
            translations_path = Path(
                _req_str(opts, "translationsPath", "файл перевода")
            ).expanduser()
            lang = _opt_str(opts, "lang", mlp.DEFAULT_TARGET_LANG).strip() or mlp.DEFAULT_TARGET_LANG
            model = _opt_str(opts, "model", mlp.DEFAULT_MODEL).strip() or mlp.DEFAULT_MODEL
            batch_size = _opt_int(opts, "batchSize", 20, 1, 100)
            limit_value = _opt_int(opts, "limit", 0, 0, 1_000_000)
            limit = limit_value if limit_value > 0 else None
            force = _opt_bool(opts, "force", False)
            timeout_s = _opt_float(opts, "timeout", 120.0, 1.0, 3600.0)
            retries = _opt_int(opts, "retries", 4, 1, 20)
            dry_run = _opt_bool(opts, "dryRun", False)

            if not dry_run:
                try:
                    api_key, key_source = mlp.acquire_api_key_configured(
                        vault_password or None
                    )
                except (mlp.VaultPasswordRequired, mlp.VaultPasswordError) as exc:
                    self._events.put(("vault_required", ("translate", str(exc))))
                    return
                if not translations_path.is_file():
                    raise mlp.PackError(
                        f"Файл перевода не найден: {translations_path}. Сначала извлеки строки."
                    )
            else:
                key_source = ""

            stats = mlp.translate_file(
                translations_path,
                lang=lang,
                model=model,
                batch_size=batch_size,
                limit=limit,
                force=force,
                timeout_s=timeout_s,
                max_retries=retries,
                dry_run=dry_run,
                key_loader=lambda: (api_key, key_source),
                sleep_fn=time.sleep,
                log=lambda message: self._worker_log(message),
                warn=lambda message: self._worker_log(message, "warn"),
                should_stop=self._cancel_event.is_set,
                progress=lambda p: self._events.put(("translate_progress", p)),
            )
            failures = [
                {"namespace": item.namespace, "key": item.key, "reason": reason}
                for item, reason in stats.failed[:300]
            ]
            result = {
                "pendingTotal": stats.pending_total,
                "selected": stats.selected,
                "translated": stats.translated,
                "failedCount": len(stats.failed),
                "failures": failures,
                "usage": dict(stats.usage),
                "dryRun": stats.dry_run,
                "cancelled": stats.cancelled,
                "model": model,
                "lang": lang,
                "batchSize": batch_size,
            }
            self._events.put(("translate_done", result))
        except Exception as exc:
            message = _friendly_error(exc)
            if api_key:
                message = mlp.redact_secret(message, api_key)
            self._events.put(("translate_error", message))

    # ------------------------------------------------------------------
    # Key actions
    # ------------------------------------------------------------------

    @Slot("QVariantMap")
    def saveKey(self, opts: dict[str, Any]) -> None:
        self._start_worker("key", self._worker_save_key, dict(opts or {}))

    def _worker_save_key(self, opts: dict[str, Any]) -> None:
        secret = ""
        try:
            from_env = _opt_bool(opts, "fromEnv", False)
            if from_env:
                env_value = os.environ.get(mlp.MISTRAL_ENV_VAR)
                if not env_value:
                    raise mlp.PackError(
                        f"Переменная окружения {mlp.MISTRAL_ENV_VAR} не задана"
                    )
                secret = mlp.normalize_api_key(env_value)
            else:
                raw_key = _opt_str(opts, "apiKey", "")
                if not raw_key.strip():
                    raise mlp.PackError("Введи API-ключ Mistral")
                secret = mlp.normalize_api_key(raw_key)
            backend = _opt_str(opts, "backend", "auto").strip() or "auto"
            if backend not in ("auto", "keyring", "vault"):
                raise mlp.PackError("Неизвестное хранилище ключа")
            verify = _opt_bool(opts, "verify", True)
            vault_password = _opt_str(opts, "vaultPassword", "")
            vault_password2 = _opt_str(opts, "vaultPassword2", "")
            needs_vault = backend == "vault" or (
                backend == "auto" and not mlp.keyring_available()
            )
            if needs_vault:
                if len(vault_password) < mlp.VAULT_MIN_PASSWORD_LEN:
                    raise mlp.PackError(
                        f"Мастер-пароль должен быть не короче "
                        f"{mlp.VAULT_MIN_PASSWORD_LEN} символов"
                    )
                if vault_password != vault_password2:
                    raise mlp.PackError("Мастер-пароли не совпадают")
            if verify:
                self._worker_log("Проверяю ключ запросом GET /v1/models …")
                mlp.verify_mistral_key(secret)
                self._worker_log("Ключ принят Mistral API.", "success")
            _stored_backend, description = mlp.store_api_key(
                secret,
                backend=backend,
                vault_password=vault_password if needs_vault else None,
            )
            message = f"API-ключ сохранён: {description}"
            if from_env:
                message += (
                    f". Совет: убери {mlp.MISTRAL_ENV_VAR} из окружения и профиля shell, "
                    "чтобы ключ не хранился в двух местах."
                )
            self._events.put(("key_done", (True, message)))
        except Exception as exc:
            message = _friendly_error(exc)
            if secret:
                message = mlp.redact_secret(message, secret)
            self._events.put(("key_error", message))

    @Slot(str)
    def checkStoredKey(self, vault_password: str = "") -> None:
        self._start_worker("key", self._worker_check_key, vault_password)

    def _worker_check_key(self, vault_password: str) -> None:
        api_key = ""
        try:
            try:
                api_key, source = mlp.acquire_api_key_configured(vault_password or None)
            except (mlp.VaultPasswordRequired, mlp.VaultPasswordError) as exc:
                self._events.put(("vault_required", ("key_check", str(exc))))
                return
            self._worker_log("Проверяю ключ запросом GET /v1/models …")
            mlp.verify_mistral_key(api_key)
            message = (
                f"Ключ принят Mistral API. Источник: {source}. "
                "Значение ключа не выводится."
            )
            self._events.put(("key_done", (True, message)))
        except Exception as exc:
            message = _friendly_error(exc)
            if api_key:
                message = mlp.redact_secret(message, api_key)
            self._events.put(("key_error", message))

    @Slot()
    def deleteKeys(self) -> None:
        self._start_worker("key", self._worker_delete_keys)

    def _worker_delete_keys(self) -> None:
        try:
            removed = mlp.delete_stored_keys()
            if removed:
                message = "Удалено: " + ", ".join(removed)
            else:
                message = "Сохранённых ключей Mistral не найдено."
            if os.environ.get(mlp.MISTRAL_ENV_VAR):
                message += (
                    f". Переменная {mlp.MISTRAL_ENV_VAR} всё ещё задана в окружении — "
                    "сними её в shell."
                )
            self._events.put(("key_done", (True, message)))
        except Exception as exc:
            self._events.put(("key_error", _friendly_error(exc)))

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
            if self._watch_pause.is_set():
                stop.wait(0.2)
                continue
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
        self._cancel_event.set()
        self._stop_watch_thread()
        try:
            self._timer.stop()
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


def run_gui(renderer: str | None = None) -> int:
    settings = load_settings()
    renderer_choice, actual_renderer = resolve_renderer(renderer, settings)
    settings["renderer"] = renderer_choice
    if actual_renderer == "vulkan":
        QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Vulkan)
    else:
        QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.OpenGL)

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

    backend = Backend(
        renderer_label="Vulkan" if actual_renderer == "vulkan" else "OpenGL",
        renderer_choice=renderer_choice,
        actual_renderer=actual_renderer,
        settings=settings,
    )
    # Keep both objects alive until the application object is destroyed, so
    # QML bindings don't see a null `backend` during engine teardown.
    backend.setParent(app)
    engine = QQmlApplicationEngine(app)
    engine.warnings.connect(_qml_error_handler)
    engine.rootContext().setContextProperty("backend", backend)
    engine.load(QUrl.fromLocalFile(str(QML_DIR / "Main.qml")))
    if not engine.rootObjects():
        raise mlp.PackError(
            "Не удалось загрузить графический интерфейс. Проверь установку PySide6 "
            "(pip install -r requirements.txt) и запусти с MC_LANG_PACK_DEBUG=1."
        )
    app.aboutToQuit.connect(backend.shutdown)

    smoke_ms = os.environ.get("MC_LANG_PACK_SMOKE_EXIT_MS")
    if smoke_ms:
        try:
            QTimer.singleShot(max(100, int(smoke_ms)), app.quit)
        except ValueError:
            pass

    exit_code = int(app.exec())
    # Destroy the QML tree while the context property still exists; otherwise
    # Qt re-evaluates bindings after `backend` is cleared and prints TypeErrors.
    for obj in list(engine.rootObjects()):
        obj.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QCoreApplication.processEvents()
    return exit_code


if __name__ == "__main__":
    try:
        raise SystemExit(run_gui())
    except mlp.PackError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        raise SystemExit(2)
