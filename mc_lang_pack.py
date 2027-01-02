#!/usr/bin/env python3
"""Extract English lang files from Minecraft mods, edit translations manually
and build a resource pack.

All CLI commands (extract / build / watch) need only the Python standard
library. The graphical editor is a separate module (mc_lang_pack_gui.py).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

APP_VERSION = "2.1.0"

DEFAULT_SOURCE = "en_us"
DEFAULT_TARGET_LANG = "ru_ru"
DEFAULT_TRANSLATIONS = "mod_translations.json"
DEFAULT_PACK_NAME = "Mods Translation"
LATEST_KNOWN_MC = "26.4.1"

NAMESPACE_RE = re.compile(r"^[a-z0-9_.-]+$")
LANG_CODE_RE = re.compile(r"^[a-z0-9_]{2,24}$")
LANG_PATH_RE = re.compile(r"^assets/([^/]+)/lang/([^/]+)\.json$")
PACK_FORMAT_RE = re.compile(r"^(\d+)(?:\.(\d+))?$")
COMPACT_HEADER = "# mc_lang_pack compact v1"
COMPACT_SAFE_KEY_RE = re.compile(r'^[^\s|"#\[\]]+$')

# Resource pack formats (major, minor) for release versions.
# Starting with 1.21.9 (format 69.0) pack.mcmeta uses min_format/max_format.
MC_PACK_FORMATS: dict[str, tuple[int, int]] = {
    "1.6.1": (1, 0),
    "1.8.9": (1, 0),
    "1.9": (2, 0),
    "1.10.2": (2, 0),
    "1.11": (3, 0),
    "1.12.2": (3, 0),
    "1.13": (4, 0),
    "1.14.4": (4, 0),
    "1.15": (5, 0),
    "1.16.1": (5, 0),
    "1.16.2": (6, 0),
    "1.16.5": (6, 0),
    "1.17": (7, 0),
    "1.17.1": (7, 0),
    "1.18": (8, 0),
    "1.18.2": (8, 0),
    "1.19": (9, 0),
    "1.19.2": (9, 0),
    "1.19.3": (12, 0),
    "1.19.4": (13, 0),
    "1.20": (15, 0),
    "1.20.1": (15, 0),
    "1.20.2": (18, 0),
    "1.20.3": (22, 0),
    "1.20.4": (22, 0),
    "1.20.5": (32, 0),
    "1.20.6": (32, 0),
    "1.21": (34, 0),
    "1.21.1": (34, 0),
    "1.21.2": (42, 0),
    "1.21.3": (42, 0),
    "1.21.4": (46, 0),
    "1.21.5": (55, 0),
    "1.21.6": (63, 0),
    "1.21.7": (64, 0),
    "1.21.8": (64, 0),
    "1.21.9": (69, 0),
    "1.21.10": (69, 0),
    "1.21.11": (75, 0),
    "26.1": (84, 0),
    "26.1.1": (84, 0),
    "26.1.2": (84, 0),
    "26.2": (88, 0),
    "26.3": (97, 1),
    "26.4": (104, 0),
    "26.4.1": (104, 0),
}

# Java Formatter tokens. "%%" is skipped separately.
JAVA_FORMAT_RE = re.compile(
    r"%(?:\d+\$)?[-#+0,(<]*\d*(?:\.\d+)?[sSdDfFeEgGxXoOcCbBhHaAtTn%]"
)
BRACE_PLACEHOLDER_RE = re.compile(r"\{[A-Za-z0-9_]+\}")


class PackError(Exception):
    """A user-facing error."""


@dataclass
class ExtractStats:
    jars_total: int = 0
    jars_with_lang: int = 0
    files_parsed: int = 0
    total_keys: int = 0
    new_keys: int = 0
    preserved_translations: int = 0
    obsolete_kept: int = 0
    removed: int = 0
    skipped_values: int = 0
    skipped_translated: int = 0
    removed_translated: int = 0
    kept_translated: int = 0
    errors: int = 0
    conflicts: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PackVersion:
    major: int
    minor: int
    style: str  # "legacy" | "modern"
    label: str


@dataclass
class BuildStats:
    out_path: Path
    copied_to: Path | None
    lang: str
    namespaces: int
    translated: int
    skipped: int
    warnings: list[str]
    pack_version: PackVersion


@dataclass
class CompactImportStats:
    total: int = 0
    namespaces: int = 0
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    kept: int = 0


def _eprint(*args: Any, **kwargs: Any) -> None:
    print(*args, file=sys.stderr, **kwargs)


def _short(value: str, limit: int = 70) -> str:
    value = value.replace("\n", "\\n")
    return value if len(value) <= limit else value[: limit - 1] + "…"


def atomic_write_text(path: Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=path.name + ".", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def atomic_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=dst.name + ".", suffix=".tmp", dir=str(dst.parent)
    )
    os.close(fd)
    try:
        shutil.copyfile(src, tmp_name)
        os.replace(tmp_name, dst)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def app_config_dir() -> Path:
    """Per-user configuration directory (settings, caches)."""
    if os.name == "nt":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "mc_lang_pack"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "mc_lang_pack"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "mc_lang_pack"


# ---------------------------------------------------------------------------
# Translation file


def parse_translations_text(
    raw: str, path: Path | str = "<json>"
) -> dict[str, dict[str, dict[str, str]]]:
    """Parse and validate translation JSON text.

    Accepted values inside a namespace:
      "key": {"source": "English", "translation": "Перевод"}
      "key": "Перевод"   (legacy/simple form, source is considered unknown)
    """
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise PackError(
            f"{path}: некорректный JSON (строка {exc.lineno}, столбец {exc.colno}): {exc.msg}"
        ) from None

    if not isinstance(data, dict):
        raise PackError(f"{path}: ожидался объект верхнего уровня")

    result: dict[str, dict[str, dict[str, str]]] = {}
    for namespace, entries in data.items():
        if not isinstance(namespace, str) or not NAMESPACE_RE.fullmatch(namespace):
            raise PackError(f"{path}: недопустимый namespace {namespace!r}")
        if not isinstance(entries, dict):
            raise PackError(f"{path}: namespace {namespace!r} должен быть объектом")
        normalized: dict[str, dict[str, str]] = {}
        for key, value in entries.items():
            if not isinstance(key, str) or not key:
                raise PackError(f"{path}: пустой или нестроковый ключ в {namespace!r}")
            if isinstance(value, str):
                source, translation = "", value
            elif isinstance(value, dict):
                source = value.get("source", "")
                translation = value.get("translation", "")
                if not isinstance(source, str) or not isinstance(translation, str):
                    raise PackError(
                        f"{path}: {namespace}/{key}: source и translation должны быть строками"
                    )
            else:
                raise PackError(
                    f"{path}: {namespace}/{key}: ожидалась строка или объект "
                    '{"source": "...", "translation": "..."}'
                )
            normalized[key] = {"source": source, "translation": translation}
        result[namespace] = normalized
    return result


def load_translations(path: Path) -> dict[str, dict[str, dict[str, str]]]:
    """Load and validate a translation file."""
    path = Path(path)
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise PackError(f"Файл перевода не найден: {path}") from None
    except OSError as exc:
        raise PackError(f"Не удалось прочитать {path}: {exc}") from None
    return parse_translations_text(raw, path)


def dump_translations(data: dict[str, dict[str, dict[str, str]]]) -> str:
    """Serialize translations with one key per line, grouped by namespace."""
    namespaces = sorted((ns, entries) for ns, entries in data.items() if entries)
    if not namespaces:
        return "{}\n"

    lines = ["{"]
    for ns_index, (namespace, entries) in enumerate(namespaces):
        lines.append(f"  {json.dumps(namespace, ensure_ascii=False)}: {{")
        keys = sorted(entries)
        for key_index, key in enumerate(keys):
            item = entries[key]
            comma = "," if key_index < len(keys) - 1 else ""
            source_json = json.dumps(item["source"], ensure_ascii=False)
            translation_json = json.dumps(item["translation"], ensure_ascii=False)
            key_json = json.dumps(key, ensure_ascii=False)
            lines.append(
                f'    {key_json}: {{"source": {source_json}, '
                f'"translation": {translation_json}}}{comma}'
            )
        ns_comma = "," if ns_index < len(namespaces) - 1 else ""
        lines.append(f"  }}{ns_comma}")
    lines.append("}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Compact format for LLMs / neural networks
# ---------------------------------------------------------------------------


def default_compact_path(translations_path: Path) -> Path:
    """Default compact text file next to the translations JSON."""
    translations_path = Path(translations_path)
    if translations_path.suffix.lower() == ".json":
        return translations_path.with_suffix(".compact.txt")
    return Path(str(translations_path) + ".compact.txt")


def compact_entry_count(
    data: dict[str, dict[str, dict[str, str]]], pending_only: bool = False
) -> int:
    count = 0
    for entries in data.values():
        for item in entries.values():
            if pending_only and item["translation"].strip():
                continue
            count += 1
    return count


def _compact_key(key: str) -> str:
    if COMPACT_SAFE_KEY_RE.fullmatch(key):
        return key
    return json.dumps(key, ensure_ascii=False)


def dump_compact(
    data: dict[str, dict[str, dict[str, str]]], pending_only: bool = False
) -> str:
    """Serialize translations into the compact line-based format.

    The format groups keys by namespace and stores one key per line:
    key | "source" | "translation". Source and translation use JSON string
    quoting, so quotes, backslashes, tabs and newlines are preserved exactly.
    """
    lines = [
        COMPACT_HEADER,
        '# Fill the translation field on each line; keep namespace, key and source.',
        '# Sections: [namespace], lines: key | "source" | "translation"',
    ]
    for namespace in sorted(data):
        entries = data[namespace]
        keys = [
            key
            for key in sorted(entries)
            if not (pending_only and entries[key]["translation"].strip())
        ]
        if not keys:
            continue
        lines.append(f"[{namespace}]")
        for key in keys:
            item = entries[key]
            source = json.dumps(item["source"], ensure_ascii=False)
            translation = json.dumps(item["translation"], ensure_ascii=False)
            lines.append(f"{_compact_key(key)} | {source} | {translation}")
    return "\n".join(lines) + "\n"


def _split_compact_fields(
    line: str, path: Path | str, lineno: int
) -> list[str]:
    fields: list[str] = []
    buf: list[str] = []
    in_string = False
    escaped = False
    for char in line:
        if in_string:
            buf.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        else:
            if char == '"':
                in_string = True
                buf.append(char)
            elif char in "|\t":
                fields.append("".join(buf))
                buf = []
            else:
                buf.append(char)
    if in_string:
        raise PackError(f"{path}:{lineno}: незакрытая строка в кавычках")
    fields.append("".join(buf))
    return [field.strip() for field in fields]


def _parse_compact_field(
    field: str, path: Path | str, lineno: int, label: str
) -> str:
    if field == "":
        return ""
    if field.startswith('"'):
        try:
            value = json.loads(field)
        except json.JSONDecodeError as exc:
            raise PackError(
                f"{path}:{lineno}: некорректная JSON-строка в поле {label}: {exc.msg}"
            ) from None
        if not isinstance(value, str):
            raise PackError(f"{path}:{lineno}: поле {label} должно быть строкой")
        return value
    # Be forgiving for hand-edited / LLM answers that omit simple quotes.
    return field


def parse_compact(
    text: str, path: Path | str = "<compact>"
) -> dict[str, dict[str, dict[str, str]]]:
    """Parse the compact format back into the translations structure."""
    result: dict[str, dict[str, dict[str, str]]] = {}
    current_namespace: str | None = None
    for lineno, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("```"):
            continue
        if line.startswith("["):
            if not line.endswith("]"):
                raise PackError(f"{path}:{lineno}: некорректный заголовок namespace")
            namespace = line[1:-1].strip()
            if not NAMESPACE_RE.fullmatch(namespace):
                raise PackError(
                    f"{path}:{lineno}: недопустимый namespace {namespace!r}"
                )
            current_namespace = namespace
            result.setdefault(namespace, {})
            continue
        if current_namespace is None:
            raise PackError(
                f"{path}:{lineno}: строка вне раздела [namespace]"
            )
        fields = _split_compact_fields(line, path, lineno)
        if len(fields) == 2:
            fields.append("")
        # Be forgiving when a hand-written/LLM translation contains "|"
        # without quotes: join the extra pieces back into the translation.
        if len(fields) > 3 and not fields[2].startswith('"'):
            fields = fields[:2] + [" | ".join(fields[2:])]
        if len(fields) != 3:
            raise PackError(
                f"{path}:{lineno}: ожидалось key | \"source\" | \"translation\", "
                f"получено полей: {len(fields)}"
            )
        raw_key, raw_source, raw_translation = fields
        if not raw_key:
            raise PackError(f"{path}:{lineno}: пустой ключ")
        key = _parse_compact_field(raw_key, path, lineno, "ключа")
        if not key:
            raise PackError(f"{path}:{lineno}: пустой ключ")
        namespace_entries = result[current_namespace]
        if key in namespace_entries:
            raise PackError(
                f"{path}:{lineno}: дублируется ключ {current_namespace}/{key}"
            )
        source = _parse_compact_field(raw_source, path, lineno, "source")
        translation = _parse_compact_field(
            raw_translation, path, lineno, "translation"
        )
        namespace_entries[key] = {
            "source": source,
            "translation": translation,
        }
    return {namespace: entries for namespace, entries in result.items() if entries}


def merge_compact_data(
    existing: dict[str, dict[str, dict[str, str]]],
    incoming: dict[str, dict[str, dict[str, str]]],
) -> tuple[dict[str, dict[str, dict[str, str]]], CompactImportStats]:
    """Merge compact data into an existing translations mapping.

    Non-empty translations from the compact file replace existing ones. Empty
    or whitespace-only translations never wipe a previous translation. Keys
    that are absent from the compact file stay untouched.
    """
    result: dict[str, dict[str, dict[str, str]]] = {
        namespace: {
            key: {
                "source": item["source"],
                "translation": item["translation"],
            }
            for key, item in entries.items()
        }
        for namespace, entries in existing.items()
    }
    stats = CompactImportStats()
    for namespace, entries in incoming.items():
        target = result.setdefault(namespace, {})
        for key, item in entries.items():
            stats.total += 1
            old = target.get(key)
            if old is None:
                target[key] = {
                    "source": item["source"],
                    "translation": item["translation"],
                }
                stats.added += 1
                continue
            if item["source"]:
                old["source"] = item["source"]
            new_translation = item["translation"]
            if new_translation.strip():
                if old["translation"] == new_translation:
                    stats.unchanged += 1
                else:
                    old["translation"] = new_translation
                    stats.updated += 1
            elif old["translation"].strip():
                stats.kept += 1
            else:
                old["translation"] = new_translation
                stats.unchanged += 1
    stats.namespaces = len(result)
    return result, stats


def generate_from_compact(
    compact_text: str,
    base_text: str = "",
    *,
    replace: bool = False,
    path: Path | str = "<compact>",
) -> tuple[str, dict[str, dict[str, dict[str, str]]], CompactImportStats | None]:
    """Generate translation JSON text from compact text.

    With an existing JSON text as *base_text* (and *replace* false), non-empty
    translations are merged into it and missing keys are preserved. With
    *replace* true or an empty base, the JSON is generated from scratch.
    """
    incoming = parse_compact(compact_text, path)
    if not incoming:
        raise PackError(f"В компактном формате нет ни одной строки: {path}")
    stats: CompactImportStats | None = None
    if replace or not str(base_text or "").strip():
        result = incoming
    else:
        existing = parse_translations_text(str(base_text), "<JSON-основа>")
        result, stats = merge_compact_data(existing, incoming)
    return dump_translations(result), result, stats


# ---------------------------------------------------------------------------
# Finding mods


def candidate_mods_dirs() -> list[Path]:
    home = Path.home()
    candidates: list[Path] = []
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        if appdata:
            candidates.append(Path(appdata) / ".minecraft" / "mods")
    elif sys.platform == "darwin":
        candidates.append(home / "Library" / "Application Support" / "minecraft" / "mods")
    else:
        candidates.append(home / ".minecraft" / "mods")
    candidates.append(Path.cwd() / "mods")
    return candidates


def find_mods_dir() -> Path:
    existing: list[Path] = []
    seen: set[Path] = set()
    for candidate in candidate_mods_dirs():
        resolved = candidate.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        if candidate.is_dir():
            existing.append(candidate)
    if not existing:
        raise PackError(
            "Не нашёл папку mods. Укажи её вручную: --mods ПУТЬ_К_ПАПКЕ_MODS"
        )
    if len(existing) > 1:
        listing = "\n".join(f"  - {path}" for path in existing)
        raise PackError(
            "Найдено несколько папок mods. Выбери нужную через --mods:\n" + listing
        )
    return existing[0]


# ---------------------------------------------------------------------------
# Extract


def parse_sources(value: str) -> list[str]:
    sources = [part.strip() for part in re.split(r"[,\s]+", value.strip()) if part.strip()]
    if not sources:
        raise PackError("Не указан исходный язык (--source)")
    for source in sources:
        if not LANG_CODE_RE.fullmatch(source):
            raise PackError(f"Недопустимый код языка: {source!r}")
    # Do not silently ignore duplicates.
    unique: list[str] = []
    for source in sources:
        if source not in unique:
            unique.append(source)
    return unique


def extract_mods(
    mods_dir: Path,
    out_path: Path,
    sources: Iterable[str],
    prune: bool = False,
    warn: Callable[[str], None] | None = None,
    target_lang: str | None = DEFAULT_TARGET_LANG,
    skip_translated: bool = True,
) -> tuple[ExtractStats, list[tuple[str, str, str, str]]]:
    warn_cb = warn or (lambda msg: _eprint(msg))
    mods_dir = Path(mods_dir)
    out_path = Path(out_path)
    sources = list(sources)
    if not mods_dir.is_dir():
        raise PackError(f"Папка с модами не найдена: {mods_dir}")
    if not sources:
        raise PackError("Не указан исходный язык")
    if target_lang is not None:
        target_lang = target_lang.strip() or None
        if target_lang is not None and not LANG_CODE_RE.fullmatch(target_lang):
            raise PackError(f"Недопустимый код целевого языка: {target_lang!r}")

    source_priority = {lang: index for index, lang in enumerate(sources)}
    # Reading the very same file as source and existing translation would skip
    # everything; ignore the filter in that degenerate case.
    skip_translated = bool(skip_translated) and target_lang is not None and target_lang not in source_priority
    jars = sorted(
        path
        for path in mods_dir.rglob("*")
        if path.is_file() and path.suffix.lower() == ".jar"
    )

    stats = ExtractStats(jars_total=len(jars))
    merged: dict[str, dict[str, str]] = {}
    origins: dict[tuple[str, str], str] = {}
    skipped_translated_keys: set[tuple[str, str]] = set()

    for jar_path in jars:
        try:
            with zipfile.ZipFile(jar_path) as archive:
                # For every namespace pick one source lang file (respecting
                # --source order) and one target translation file if present.
                candidates: dict[str, tuple[int, str]] = {}
                target_files: dict[str, str] = {}
                for info in archive.infolist():
                    if info.is_dir():
                        continue
                    match = LANG_PATH_RE.match(info.filename)
                    if not match:
                        continue
                    namespace, lang = match.groups()
                    if not NAMESPACE_RE.fullmatch(namespace):
                        continue
                    if skip_translated and lang == target_lang:
                        target_files[namespace] = info.filename
                    if lang not in source_priority:
                        continue
                    priority = source_priority[lang]
                    previous = candidates.get(namespace)
                    if previous is None or priority < previous[0]:
                        candidates[namespace] = (priority, info.filename)

                if not candidates:
                    continue
                stats.jars_with_lang += 1

                for namespace in sorted(candidates):
                    entry_name = candidates[namespace][1]
                    raw = archive.read(entry_name)
                    try:
                        parsed = json.loads(raw.decode("utf-8-sig"))
                    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                        stats.errors += 1
                        warn_cb(
                            f"Предупреждение: пропущен {jar_path.name}:{entry_name} "
                            f"({exc})"
                        )
                        continue
                    if not isinstance(parsed, dict):
                        stats.errors += 1
                        warn_cb(
                            f"Предупреждение: пропущен {jar_path.name}:{entry_name} "
                            "(ожидался JSON-объект)"
                        )
                        continue

                    translated_keys: set[str] = set()
                    target_entry = target_files.get(namespace)
                    if skip_translated and target_entry:
                        try:
                            target_parsed = json.loads(
                                archive.read(target_entry).decode("utf-8-sig")
                            )
                        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                            stats.errors += 1
                            warn_cb(
                                f"Предупреждение: не удалось прочитать готовый перевод "
                                f"{jar_path.name}:{target_entry} ({exc}); строки извлечены все"
                            )
                            target_parsed = None
                        if target_parsed is not None:
                            if isinstance(target_parsed, dict):
                                translated_keys = {
                                    key
                                    for key, value in target_parsed.items()
                                    if isinstance(key, str)
                                    and isinstance(value, str)
                                    and value.strip()
                                }
                            else:
                                stats.errors += 1
                                warn_cb(
                                    f"Предупреждение: пропущен готовый перевод "
                                    f"{jar_path.name}:{target_entry} (ожидался JSON-объект); "
                                    "строки извлечены все"
                                )

                    stats.files_parsed += 1
                    namespace_map = merged.setdefault(namespace, {})
                    origin = f"{jar_path.name}:{entry_name}"
                    for key, value in parsed.items():
                        if not isinstance(key, str) or not isinstance(value, str):
                            stats.skipped_values += 1
                            continue
                        if key in translated_keys:
                            stats.skipped_translated += 1
                            skipped_translated_keys.add((namespace, key))
                            continue
                        previous_value = namespace_map.get(key)
                        if previous_value is None:
                            namespace_map[key] = value
                            origins[(namespace, key)] = origin
                        elif previous_value != value:
                            stats.conflicts.append(
                                f"{namespace}/{key}: "
                                f"{origins.get((namespace, key), '?')} = "
                                f"{_short(previous_value)!r}, {origin} = {_short(value)!r} "
                                f"(оставлено первое значение)"
                            )

        except (zipfile.BadZipFile, OSError) as exc:
            stats.errors += 1
            warn_cb(f"Предупреждение: не удалось открыть {jar_path.name}: {exc}")

    if stats.jars_with_lang == 0:
        raise PackError(
            f"В {mods_dir} найдено jar-файлов: {stats.jars_total}, но ни в одном нет "
            f"assets/<namespace>/lang/<{'|'.join(sources)}>.json"
        )

    stats.total_keys = sum(len(entries) for entries in merged.values())

    old: dict[str, dict[str, dict[str, str]]] = {}
    if out_path.exists():
        old = load_translations(out_path)

    result: dict[str, dict[str, dict[str, str]]] = {}
    changed_sources: list[tuple[str, str, str, str]] = []

    for namespace in sorted(set(merged) | set(old)):
        new_entries = merged.get(namespace, {})
        old_entries = old.get(namespace, {})
        entries: dict[str, dict[str, str]] = {}
        for key in sorted(set(new_entries) | set(old_entries)):
            if key in new_entries:
                new_source = new_entries[key]
                old_item = old_entries.get(key)
                if old_item is None:
                    stats.new_keys += 1
                    translation = ""
                else:
                    translation = old_item["translation"]
                    old_source = old_item["source"]
                    if old_source and old_source != new_source:
                        changed_sources.append((namespace, key, old_source, new_source))
                    if translation.strip():
                        stats.preserved_translations += 1
                entries[key] = {"source": new_source, "translation": translation}
            elif (namespace, key) in skipped_translated_keys:
                # The mod already ships a non-empty translation for this key.
                # Drop an untouched old entry; keep the user's own override
                # unless --prune explicitly asks to clean everything.
                old_item = old_entries[key]
                if old_item["translation"].strip() and not prune:
                    entries[key] = old_item
                    stats.kept_translated += 1
                else:
                    stats.removed_translated += 1
            else:
                if prune:
                    stats.removed += 1
                    continue
                # Keep translations for keys that disappeared from mods (e.g. a mod
                # was temporarily removed from the folder). Use --prune to drop them.
                entries[key] = old_entries[key]
                stats.obsolete_kept += 1
        if entries:
            result[namespace] = entries

    atomic_write_text(out_path, dump_translations(result))
    return stats, changed_sources


# ---------------------------------------------------------------------------
# Placeholders and resource pack


def placeholder_tokens(text: str) -> list[str]:
    tokens: list[str] = []
    for match in JAVA_FORMAT_RE.finditer(text):
        token = match.group(0)
        if token == "%%":
            continue
        tokens.append(token)
    tokens.extend(match.group(0) for match in BRACE_PLACEHOLDER_RE.finditer(text))
    return tokens


def placeholder_mismatch(source: str, translation: str) -> tuple[list[str], list[str]] | None:
    source_tokens = Counter(placeholder_tokens(source))
    translation_tokens = Counter(placeholder_tokens(translation))
    if source_tokens == translation_tokens:
        return None
    return sorted(source_tokens.elements()), sorted(translation_tokens.elements())


def parse_pack_format(value: str) -> tuple[int, int]:
    match = PACK_FORMAT_RE.fullmatch(value.strip())
    if not match:
        raise PackError(
            f"Неверный --pack-format {value!r}. Примеры: 34 или 104.0 (major.minor)"
        )
    major = int(match.group(1))
    minor = int(match.group(2)) if match.group(2) is not None else 0
    if major < 1:
        raise PackError("pack_format должен быть положительным числом")
    if major < 65 and minor != 0:
        raise PackError(
            "minor-версия формата поддерживается только для pack_format >= 65.0 "
            "(Minecraft 1.21.9+); для старых версий укажи целое число"
        )
    return major, minor


def resolve_pack_version(
    mc_version: str | None, pack_format: str | None
) -> PackVersion:
    if pack_format is not None:
        major, minor = parse_pack_format(pack_format)
        label = f"pack_format {major}" + (f".{minor}" if minor else "")
    else:
        version = (mc_version or LATEST_KNOWN_MC).strip()
        if version not in MC_PACK_FORMATS:
            known = ", ".join(sorted(MC_PACK_FORMATS, key=lambda v: MC_PACK_FORMATS[v]))
            raise PackError(
                f"Неизвестная версия Minecraft {version!r}. Известные версии: {known}.\n"
                "Если твоей версии нет в списке, укажи формат вручную: --pack-format 104.0"
            )
        major, minor = MC_PACK_FORMATS[version]
        label = f"Minecraft {version}"
    style = "modern" if major >= 65 else "legacy"
    return PackVersion(major=major, minor=minor, style=style, label=label)


def make_pack_meta(description: str, version: PackVersion) -> str:
    if version.style == "modern":
        pack: dict[str, Any] = {
            "description": description,
            "min_format": [version.major, version.minor],
            "max_format": [version.major, version.minor],
        }
    else:
        pack = {
            "description": description,
            "pack_format": version.major,
        }
    return json.dumps({"pack": pack}, ensure_ascii=False, indent=2) + "\n"


def default_out_path(lang: str) -> Path:
    return Path("build") / f"ModsTranslation-{lang}.zip"


def build_pack(
    translations_path: Path,
    lang: str = DEFAULT_TARGET_LANG,
    out_path: Path | None = None,
    pack_name: str = DEFAULT_PACK_NAME,
    description: str | None = None,
    mc_version: str | None = None,
    pack_format: str | None = None,
    copy_to: Path | None = None,
    strict: bool = False,
    warn: Callable[[str], None] | None = None,
) -> BuildStats:
    warn_cb = warn or (lambda msg: _eprint(msg))
    translations_path = Path(translations_path)
    lang = lang.strip()
    if not LANG_CODE_RE.fullmatch(lang):
        raise PackError(f"Недопустимый код языка: {lang!r} (пример: ru_ru)")
    if out_path is None:
        out_path = default_out_path(lang)
    out_path = Path(out_path)
    if out_path.suffix.lower() != ".zip":
        raise PackError(f"--out должен указывать на .zip-файл: {out_path}")

    version = resolve_pack_version(mc_version, pack_format)
    data = load_translations(translations_path)
    pack_description = description or f"{pack_name} [{lang}]"

    warnings: list[str] = []
    assets: dict[str, dict[str, str]] = {}
    skipped = 0

    for namespace in sorted(data):
        lang_entries: dict[str, str] = {}
        for key in sorted(data[namespace]):
            item = data[namespace][key]
            translation = item["translation"]
            if not translation.strip():
                skipped += 1
                continue
            source = item["source"]
            if source:
                mismatch = placeholder_mismatch(source, translation)
                if mismatch is not None:
                    source_tokens, translation_tokens = mismatch
                    warnings.append(
                        f"{namespace}/{key}: плейсхолдеры не совпадают. "
                        f"Оригинал: {source_tokens or '[]'}; "
                        f"перевод: {translation_tokens or '[]'}"
                    )
            lang_entries[key] = translation
        if lang_entries:
            assets[namespace] = lang_entries

    for warning in warnings:
        warn_cb(f"Предупреждение: {warning}")
    if strict and warnings:
        raise PackError(
            f"Сборка отменена из-за {len(warnings)} предупреждени(я/й) о плейсхолдерах "
            "(--strict)"
        )

    translated = sum(len(entries) for entries in assets.values())
    if translated == 0:
        raise PackError(
            f"В {translations_path} нет ни одного заполненного поля \"translation\". "
            "Сначала переведи хотя бы одну строку."
        )

    meta_text = make_pack_meta(pack_description, version)
    zip_entries: list[tuple[str, str]] = [("pack.mcmeta", meta_text)]
    for namespace, lang_entries in assets.items():
        zip_entries.append(
            (
                f"assets/{namespace}/lang/{lang}.json",
                json.dumps(lang_entries, ensure_ascii=False, indent=2) + "\n",
            )
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=out_path.name + ".", suffix=".tmp", dir=str(out_path.parent)
    )
    os.close(fd)
    try:
        with zipfile.ZipFile(
            tmp_name, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
        ) as archive:
            for arcname, content in zip_entries:
                archive.writestr(arcname, content.encode("utf-8"))
        os.replace(tmp_name, out_path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise

    copied_to: Path | None = None
    if copy_to is not None:
        copy_dir = Path(copy_to).expanduser()
        if copy_dir.exists() and not copy_dir.is_dir():
            raise PackError(f"--copy-to должен быть папкой: {copy_dir}")
        destination = copy_dir / out_path.name
        if destination.resolve() != out_path.resolve():
            atomic_copy(out_path, destination)
        copied_to = destination

    return BuildStats(
        out_path=out_path,
        copied_to=copied_to,
        lang=lang,
        namespaces=len(assets),
        translated=translated,
        skipped=skipped,
        warnings=warnings,
        pack_version=version,
    )


# ---------------------------------------------------------------------------
# CLI


def add_build_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "-t",
        "--translations",
        default=DEFAULT_TRANSLATIONS,
        metavar="FILE",
        help=f"файл перевода (по умолчанию: {DEFAULT_TRANSLATIONS})",
    )
    parser.add_argument(
        "--lang",
        default=DEFAULT_TARGET_LANG,
        metavar="CODE",
        help=f"код языка перевода, он же имя lang-файла (по умолчанию: {DEFAULT_TARGET_LANG})",
    )
    parser.add_argument(
        "-o",
        "--out",
        default=None,
        metavar="ZIP",
        help="куда сохранить ресурспак (по умолчанию: build/ModsTranslation-<lang>.zip)",
    )
    parser.add_argument(
        "--pack-name",
        default=DEFAULT_PACK_NAME,
        metavar="NAME",
        help=f"название ресурспака (по умолчанию: {DEFAULT_PACK_NAME!r})",
    )
    parser.add_argument(
        "--description",
        default=None,
        metavar="TEXT",
        help="описание в pack.mcmeta (по умолчанию: '<pack-name> [<lang>]')",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--mc-version",
        default=None,
        metavar="VERSION",
        help=(
            "версия Minecraft для pack.mcmeta, например 1.21.1 или 26.4.1 "
            f"(если не указано ничего — {LATEST_KNOWN_MC})"
        ),
    )
    group.add_argument(
        "--pack-format",
        default=None,
        metavar="N[.M]",
        help="формат ресурспака вручную: 34 или 104.0 (отменяет --mc-version)",
    )
    parser.add_argument(
        "--copy-to",
        default=None,
        metavar="DIR",
        help="скопировать готовый zip в папку, например в resourcepacks",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="не собирать ресурспак, если найдены несовпадения плейсхолдеров",
    )


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mc_lang_pack.py",
        description=(
            "Извлекает en_us.json из модов Minecraft, сохраняет строки для перевода "
            "и собирает ресурспак с переводом."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {APP_VERSION}",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    extract = subparsers.add_parser(
        "extract",
        help="извлечь строки из .jar-модов в файл перевода",
        description=(
            "Сканирует .jar-файлы и собирает assets/<namespace>/lang/<source>.json "
            "в один файл перевода. Уже заполненные переводы сохраняются."
        ),
    )
    extract.add_argument(
        "--mods",
        default=None,
        metavar="DIR",
        help="папка с модами (по умолчанию ищется .minecraft/mods или ./mods)",
    )
    extract.add_argument(
        "--source",
        default=DEFAULT_SOURCE,
        metavar="LANG[,LANG...]",
        help=(
            f"какой lang-файл извлекать; можно несколько через запятую "
            f"(по умолчанию: {DEFAULT_SOURCE}; для en_en.json укажи --source en_en)"
        ),
    )
    extract.add_argument(
        "-o",
        "--out",
        default=DEFAULT_TRANSLATIONS,
        metavar="FILE",
        help=f"файл перевода (по умолчанию: {DEFAULT_TRANSLATIONS})",
    )
    extract.add_argument(
        "--lang",
        default=DEFAULT_TARGET_LANG,
        metavar="CODE",
        help=(
            "целевой язык перевода: строки, для которых в jar уже есть непустой "
            f"перевод на этот язык, пропускаются (по умолчанию: {DEFAULT_TARGET_LANG})"
        ),
    )
    extract.add_argument(
        "--include-translated",
        action="store_true",
        help="извлекать все строки, даже если в jar уже есть перевод на целевой язык",
    )
    extract.add_argument(
        "--prune",
        action="store_true",
        help="удалять из файла ключи, которых больше нет в модах",
    )

    to_compact = subparsers.add_parser(
        "to-compact",
        help="преобразовать JSON перевода в компактный формат для нейросетей",
        description=(
            "Преобразует файл перевода в компактный построчный формат: "
            "[namespace], затем key | \"source\" | \"translation\". "
            "Удобно отправлять нейросети и вставлять ответ обратно через from-compact."
        ),
    )
    to_compact.add_argument(
        "-t",
        "--translations",
        default=DEFAULT_TRANSLATIONS,
        metavar="FILE",
        help=f"файл перевода JSON (по умолчанию: {DEFAULT_TRANSLATIONS})",
    )
    to_compact.add_argument(
        "-o",
        "--out",
        default=None,
        metavar="FILE",
        help="куда записать компактный файл (по умолчанию: <файл перевода>.compact.txt; - для stdout)",
    )
    to_compact.add_argument(
        "--pending-only",
        action="store_true",
        help="включить только строки с пустым translation",
    )

    from_compact = subparsers.add_parser(
        "from-compact",
        help="сгенерировать или обновить JSON перевода из компактного формата",
        description=(
            "Читает компактный формат и записывает JSON перевода. Если целевой JSON "
            "уже существует, непустые переводы из компактного файла обновляются, "
            "остальные ключи сохраняются; с --replace JSON заменяется целиком."
        ),
    )
    from_compact.add_argument(
        "-i",
        "--in",
        dest="input",
        required=True,
        metavar="FILE",
        help="компактный файл (ответ нейросети или результат to-compact)",
    )
    from_compact.add_argument(
        "-t",
        "--translations",
        "-o",
        "--out",
        dest="translations",
        default=DEFAULT_TRANSLATIONS,
        metavar="FILE",
        help=f"файл перевода JSON (по умолчанию: {DEFAULT_TRANSLATIONS})",
    )
    from_compact.add_argument(
        "--replace",
        action="store_true",
        help="заменить JSON целиком данными из компактного файла",
    )

    build = subparsers.add_parser(
        "build",
        help="собрать ресурспак из файла перевода",
    )
    add_build_options(build)

    watch = subparsers.add_parser(
        "watch",
        help="следить за файлом перевода и пересобирать ресурспак при сохранении",
    )
    add_build_options(watch)
    watch.add_argument(
        "--interval",
        type=float,
        default=1.0,
        metavar="SEC",
        help="интервал проверки файла в секундах (по умолчанию: 1.0)",
    )

    gui_parser = subparsers.add_parser(
        "gui",
        help="открыть графическое окно (Qt Quick + Monaco Editor)",
        description=(
            "Графический интерфейс mc_lang_pack: извлечение строк, редактор "
            "переводов на Monaco Editor (как в VS Code), сборка ресурспака и watch. "
            "Без аргументов командной строки скрипт запускает именно это окно."
        ),
    )
    gui_parser.add_argument(
        "--renderer",
        choices=("auto", "vulkan", "opengl"),
        default=None,
        help=(
            "графический API для окна: auto (Vulkan, если доступен, иначе OpenGL), "
            "vulkan или opengl (по умолчанию берётся сохранённая настройка или auto)"
        ),
    )
    return parser


def print_extract_report(
    stats: ExtractStats,
    out_path: Path,
    changed_sources: list[tuple[str, str, str, str]],
    pruned: bool,
    target_lang: str = DEFAULT_TARGET_LANG,
) -> None:
    print(f"Просмотрено jar-файлов: {stats.jars_total}")
    print(f"Из них с нужными lang-файлами: {stats.jars_with_lang}")
    if stats.skipped_translated:
        print(
            f"Пропущено строк с готовым переводом в jar ({target_lang}): "
            f"{stats.skipped_translated}"
        )
    print(f"Нужно перевести строк: {stats.total_keys} (новых: {stats.new_keys})")
    print(f"Сохранено существующих переводов: {stats.preserved_translations}")
    if stats.removed_translated:
        print(
            f"Удалено из файла строк с готовым переводом в jar: "
            f"{stats.removed_translated}"
        )
    if stats.kept_translated:
        print(
            f"Сохранено твоих переводов для строк с готовым переводом в jar: "
            f"{stats.kept_translated} (удалить их можно флагом --prune)"
        )
    if stats.obsolete_kept:
        print(
            f"Ключей, которых больше нет в модах, сохранено: {stats.obsolete_kept} "
            "(удалить их можно флагом --prune)"
        )
    if pruned and stats.removed:
        print(f"Удалено устаревших ключей: {stats.removed}")
    print(f"Файл перевода: {out_path}")
    print(
        "Теперь открой файл в редакторе (python mc_lang_pack.py), заполни поля "
        "\"translation\" и запусти build или watch (watch сам пересобирает "
        "ресурспак при каждом сохранении файла)."
    )
    if stats.conflicts:
        _eprint(
            f"Предупреждение: конфликтов одинаковых ключей с разным текстом: "
            f"{len(stats.conflicts)}"
        )
        for conflict in stats.conflicts[:20]:
            _eprint(f"  - {conflict}")
        if len(stats.conflicts) > 20:
            _eprint(f"  ... и ещё {len(stats.conflicts) - 20}")
    if changed_sources:
        _eprint(
            f"Предупреждение: исходный английский текст изменился у "
            f"{len(changed_sources)} ключ(ей); переводы сохранены, но их стоит проверить:"
        )
        for namespace, key, old_source, new_source in changed_sources[:20]:
            _eprint(
                f"  - {namespace}/{key}: {_short(old_source)!r} -> {_short(new_source)!r}"
            )
        if len(changed_sources) > 20:
            _eprint(f"  ... и ещё {len(changed_sources) - 20}")
    if stats.errors:
        _eprint(f"Предупреждение: ошибок чтения файлов: {stats.errors} (см. выше)")


def print_build_report(stats: BuildStats, default_version_used: bool = False) -> None:
    print(f"Ресурспак собран: {stats.out_path}")
    print(
        f"Язык: {stats.lang}; namespace: {stats.namespaces}; "
        f"переведённых строк: {stats.translated}; пропущено пустых: {stats.skipped}"
    )
    print(
        f"pack.mcmeta: {stats.pack_version.label} "
        f"(resource format {stats.pack_version.major}"
        + (f".{stats.pack_version.minor}" if stats.pack_version.minor else "")
        + ")"
    )
    if stats.warnings:
        print(f"Предупреждений о плейсхолдерах: {len(stats.warnings)}")
    if stats.copied_to is not None:
        print(f"Скопировано в: {stats.copied_to}")
    if default_version_used:
        print(
            f"Совет: версия не была указана, поэтому pack.mcmeta сделан для "
            f"Minecraft {LATEST_KNOWN_MC}. Для другой версии используй --mc-version "
            "(например, --mc-version 1.21.1) или --pack-format."
        )


def cmd_extract(args: argparse.Namespace) -> int:
    mods_dir = Path(args.mods).expanduser() if args.mods else find_mods_dir()
    sources = parse_sources(args.source)
    out_path = Path(args.out).expanduser()
    skip = not bool(getattr(args, "include_translated", False))
    target_lang = getattr(args, "lang", DEFAULT_TARGET_LANG)
    stats, changed_sources = extract_mods(
        mods_dir,
        out_path,
        sources,
        prune=args.prune,
        target_lang=target_lang,
        skip_translated=skip,
    )
    print_extract_report(
        stats,
        out_path,
        changed_sources,
        pruned=args.prune,
        target_lang=target_lang,
    )
    return 0


def cmd_to_compact(args: argparse.Namespace) -> int:
    translations_path = Path(args.translations).expanduser()
    data = load_translations(translations_path)
    text = dump_compact(data, pending_only=args.pending_only)
    if args.out == "-":
        sys.stdout.write(text)
        return 0
    out_path = (
        Path(args.out).expanduser()
        if args.out
        else default_compact_path(translations_path)
    )
    atomic_write_text(out_path, text)
    total = compact_entry_count(data)
    included = compact_entry_count(data, pending_only=args.pending_only)
    print(f"Компактный файл для нейросети: {out_path}")
    print(f"Строк в компактном файле: {included} (всего в переводе: {total})")
    return 0


def cmd_from_compact(args: argparse.Namespace) -> int:
    input_path = Path(args.input).expanduser()
    try:
        text = input_path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise PackError(f"Компактный файл не найден: {input_path}") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise PackError(f"Не удалось прочитать {input_path}: {exc}") from None
    target_path = Path(args.translations).expanduser()
    base_text = ""
    if not args.replace and target_path.exists():
        try:
            base_text = target_path.read_text(encoding="utf-8-sig")
            parse_translations_text(base_text, target_path)
        except (OSError, UnicodeDecodeError) as exc:
            raise PackError(f"Не удалось прочитать {target_path}: {exc}") from None
    output_text, result, stats = generate_from_compact(
        text, base_text, replace=bool(args.replace), path=input_path
    )
    atomic_write_text(target_path, output_text)
    if stats is None:
        print(f"JSON сгенерирован из компактного формата: {target_path}")
        print(f"Строк: {compact_entry_count(result)}; namespace: {len(result)}")
    else:
        print(f"JSON обновлён из компактного формата: {target_path}")
        print(
            f"Строк в компактном файле: {stats.total}; добавлено: {stats.added}; "
            f"обновлено переводов: {stats.updated}; без изменений: {stats.unchanged}; "
            f"сохранено прежних переводов: {stats.kept}"
        )
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    out_path = Path(args.out).expanduser() if args.out else None
    copy_to = Path(args.copy_to).expanduser() if args.copy_to else None
    stats = build_pack(
        translations_path=Path(args.translations).expanduser(),
        lang=args.lang,
        out_path=out_path,
        pack_name=args.pack_name,
        description=args.description,
        mc_version=args.mc_version,
        pack_format=args.pack_format,
        copy_to=copy_to,
        strict=args.strict,
    )
    print_build_report(
        stats, default_version_used=args.mc_version is None and args.pack_format is None
    )
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    translations_path = Path(args.translations).expanduser()
    if not translations_path.is_file():
        raise PackError(
            f"Файл перевода не найден: {translations_path}. Сначала запусти extract."
        )

    out_path = (
        Path(args.out).expanduser() if args.out else default_out_path(args.lang.strip())
    )
    copy_to = Path(args.copy_to).expanduser() if args.copy_to else None
    default_version_used = args.mc_version is None and args.pack_format is None

    print(f"Слежу за {translations_path} (Ctrl+C — остановить)")
    print(f"Готовый ресурспак: {out_path}")
    if default_version_used:
        print(
            f"Версия не указана: pack.mcmeta будет для Minecraft {LATEST_KNOWN_MC}. "
            "Для другой версии перезапусти watch с --mc-version."
        )

    last_digest: str | None = None
    interval = max(0.1, float(args.interval))
    try:
        while True:
            try:
                digest = hashlib.sha256(translations_path.read_bytes()).hexdigest()
            except FileNotFoundError:
                digest = None
                if last_digest is not None:
                    _eprint(f"Файл перевода пропал: {translations_path}")
            except OSError as exc:
                digest = None
                _eprint(f"Не удалось прочитать {translations_path}: {exc}")

            if digest is not None and digest != last_digest:
                last_digest = digest
                stamp = time.strftime("%H:%M:%S")
                try:
                    stats = build_pack(
                        translations_path=translations_path,
                        lang=args.lang,
                        out_path=out_path,
                        pack_name=args.pack_name,
                        description=args.description,
                        mc_version=args.mc_version,
                        pack_format=args.pack_format,
                        copy_to=copy_to,
                        strict=args.strict,
                    )
                    print(
                        f"[{stamp}] Пересобрано: {stats.out_path} "
                        f"({stats.translated} строк, {stats.namespaces} namespace)"
                    )
                except PackError as exc:
                    _eprint(f"[{stamp}] Ошибка сборки: {exc}")
                except OSError as exc:
                    _eprint(f"[{stamp}] Ошибка записи: {exc}")
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\nОстановлено.")
    return 0


def cmd_gui(args: argparse.Namespace) -> int:
    try:
        import mc_lang_pack_gui
    except ImportError as exc:
        raise PackError(
            "Для графического интерфейса нужны PySide6 и PySide6-WebEngine.\n"
            "Установи зависимости: pip install -r requirements.txt"
        ) from exc
    return mc_lang_pack_gui.run_gui(renderer=args.renderer)


def _configure_stdio() -> None:
    """Make stdout/stderr safe on Windows consoles, pipes and windowed builds.

    Frozen windowed builds have no streams at all; redirected pipes on Windows
    may default to a legacy ANSI codepage that cannot encode Russian text.
    """
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        if stream is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
            continue
        try:
            if not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="replace")
            else:
                stream.reconfigure(errors="replace")
        except Exception:
            pass


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    # The primary mode of the app is the graphical window: no arguments -> GUI.
    if argv is None and len(sys.argv) == 1:
        argv = ["gui"]
    parser = make_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "extract":
            return cmd_extract(args)
        if args.command == "to-compact":
            return cmd_to_compact(args)
        if args.command == "from-compact":
            return cmd_from_compact(args)
        if args.command == "build":
            return cmd_build(args)
        if args.command == "watch":
            return cmd_watch(args)
        if args.command == "gui":
            return cmd_gui(args)
        parser.error(f"Неизвестная команда: {args.command}")
    except PackError as exc:
        _eprint(f"Ошибка: {exc}")
        return 2
    except OSError as exc:
        _eprint(f"Ошибка ввода-вывода: {exc}")
        return 2
    except KeyboardInterrupt:
        _eprint("\nПрервано.")
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
