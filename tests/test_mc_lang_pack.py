from __future__ import annotations

import io
import json
import os
import stat
import subprocess
import sys
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import mc_lang_pack as mlp  # noqa: E402

try:  # GUI tests are skipped when PySide6 is not installed.
    import mc_lang_pack_gui as gui  # noqa: E402
except Exception:  # pragma: no cover - depends on optional deps
    gui = None


def make_jar(path: Path, files: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)


def lang_jar(path: Path, namespace: str, lang: str, strings: dict[str, str]) -> None:
    make_jar(
        path,
        {
            f"assets/{namespace}/lang/{lang}.json": json.dumps(
                strings, ensure_ascii=False
            )
        },
    )


def read_zip(path: Path) -> dict[str, str]:
    with zipfile.ZipFile(path) as archive:
        return {
            name: archive.read(name).decode("utf-8")
            for name in archive.namelist()
            if not name.endswith("/")
        }


class ExtractTests(unittest.TestCase):
    def test_extract_preserves_translations_and_reports_conflicts(self) -> None:
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            mods = tmp_path / "mods"
            out = tmp_path / "translations.json"

            lang_jar(
                mods / "alpha.jar",
                "alpha",
                "en_us",
                {
                    "item.alpha.ruby": "Ruby",
                    "item.alpha.msg": "Hello %s",
                },
            )
            lang_jar(
                mods / "beta.jar",
                "beta",
                "en_us",
                {"item.beta.sword": "Sword"},
            )
            # A conflicting copy of the same namespace/key in another jar.
            lang_jar(
                mods / "zeta.jar",
                "alpha",
                "en_us",
                {"item.alpha.ruby": "Ruby (conflict)"},
            )
            make_jar(
                mods / "broken.jar",
                {"assets/broken/lang/en_us.json": "{not valid json"},
            )
            make_jar(mods / "nolang.jar", {"fabric.mod.json": "{}"})
            # File only in en_en must not be picked up with the default --source.
            lang_jar(
                mods / "other.jar",
                "other",
                "en_en",
                {"item.other.x": "Only en_en"},
            )

            stdout, stderr = io.StringIO(), io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(stderr):
                rc = mlp.main(
                    ["extract", "--mods", str(mods), "--out", str(out)]
                )
            self.assertEqual(rc, 0)
            self.assertIn("конфликт", stderr.getvalue().lower())
            self.assertIn("broken.jar", stderr.getvalue())

            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(set(data), {"alpha", "beta"})
            self.assertEqual(
                data["alpha"]["item.alpha.ruby"],
                {"source": "Ruby", "translation": ""},
            )
            # The first jar in sorted order wins on conflicts.
            self.assertEqual(data["alpha"]["item.alpha.ruby"]["source"], "Ruby")
            self.assertEqual(data["beta"]["item.beta.sword"]["source"], "Sword")

            # Translate one key, then update the mods.
            data["alpha"]["item.alpha.ruby"]["translation"] = "Рубин"
            out.write_text(mlp.dump_translations(data), encoding="utf-8")
            lang_jar(
                mods / "alpha.jar",
                "alpha",
                "en_us",
                {
                    "item.alpha.ruby": "Ruby",
                    "item.alpha.msg": "Hi %s",
                    "item.alpha.new": "New item",
                },
            )
            (mods / "beta.jar").unlink()
            (mods / "zeta.jar").unlink()

            stderr = io.StringIO()
            with redirect_stdout(io.StringIO()), redirect_stderr(stderr):
                rc = mlp.main(
                    ["extract", "--mods", str(mods), "--out", str(out)]
                )
            self.assertEqual(rc, 0)
            self.assertIn("изменился", stderr.getvalue())

            data = json.loads(out.read_text(encoding="utf-8"))
            # Translation preserved, new key added, changed source updated.
            self.assertEqual(data["alpha"]["item.alpha.ruby"]["translation"], "Рубин")
            self.assertEqual(
                data["alpha"]["item.alpha.msg"],
                {"source": "Hi %s", "translation": ""},
            )
            self.assertEqual(data["alpha"]["item.alpha.new"]["source"], "New item")
            # beta.jar is gone, but its key is kept unless --prune is used.
            self.assertIn("beta", data)
            self.assertEqual(data["beta"]["item.beta.sword"]["source"], "Sword")

            # --prune drops namespaces/keys that no longer exist in mods.
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                rc = mlp.main(
                    [
                        "extract",
                        "--mods",
                        str(mods),
                        "--out",
                        str(out),
                        "--prune",
                    ]
                )
            self.assertEqual(rc, 0)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(set(data), {"alpha"})
            self.assertEqual(data["alpha"]["item.alpha.ruby"]["translation"], "Рубин")

    def test_extract_skips_keys_already_translated_in_jar(self) -> None:
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            mods = tmp_path / "mods"
            out = tmp_path / "translations.json"
            make_jar(
                mods / "mod.jar",
                {
                    "assets/mod/lang/en_us.json": json.dumps(
                        {
                            "k.official": "Official",
                            "k.keep": "Keep",
                            "k.emptyru": "Empty ru",
                            "k.missing": "Missing",
                        }
                    ),
                    "assets/mod/lang/ru_ru.json": json.dumps(
                        {
                            "k.official": "Официальный",
                            "k.keep": "Официальный Keep",
                            "k.emptyru": "   ",
                        },
                        ensure_ascii=False,
                    ),
                },
            )
            out.write_text(
                mlp.dump_translations(
                    {
                        "mod": {
                            "k.official": {"source": "Old official", "translation": ""},
                            "k.keep": {"source": "Keep", "translation": "Мой перевод"},
                            "k.missing": {"source": "Old missing", "translation": "Мой старый"},
                        }
                    }
                ),
                encoding="utf-8",
            )

            stats, _ = mlp.extract_mods(
                mods, out, ["en_us"], target_lang="ru_ru", skip_translated=True
            )
            self.assertEqual(stats.skipped_translated, 2)
            self.assertEqual(stats.removed_translated, 1)
            self.assertEqual(stats.kept_translated, 1)
            self.assertEqual(stats.total_keys, 2)
            self.assertEqual(stats.new_keys, 1)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(set(data["mod"]), {"k.emptyru", "k.keep", "k.missing"})
            self.assertNotIn("k.official", data["mod"])
            self.assertEqual(data["mod"]["k.emptyru"]["translation"], "")
            self.assertEqual(data["mod"]["k.keep"]["translation"], "Мой перевод")
            self.assertEqual(data["mod"]["k.missing"]["translation"], "Мой старый")

            # --prune also drops the user's own translation when the jar now
            # ships an official one, and --include-translated extracts everything.
            stats, _ = mlp.extract_mods(
                mods,
                out,
                ["en_us"],
                prune=True,
                target_lang="ru_ru",
                skip_translated=True,
            )
            self.assertEqual(stats.removed_translated, 1)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(set(data["mod"]), {"k.emptyru", "k.missing"})

            stdout = io.StringIO()
            with redirect_stdout(stdout), redirect_stderr(io.StringIO()):
                rc = mlp.main(
                    [
                        "extract",
                        "--mods",
                        str(mods),
                        "--out",
                        str(out),
                        "--include-translated",
                    ]
                )
            self.assertEqual(rc, 0)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(
                set(data["mod"]),
                {"k.official", "k.keep", "k.emptyru", "k.missing"},
            )
            self.assertEqual(data["mod"]["k.official"]["translation"], "")

            # Another target language has no existing translations in the jar.
            out2 = tmp_path / "uk.json"
            stats, _ = mlp.extract_mods(
                mods, out2, ["en_us"], target_lang="uk_ua", skip_translated=True
            )
            self.assertEqual(stats.skipped_translated, 0)
            self.assertEqual(stats.total_keys, 4)

            # Source == target: skipping would drop every string, so it is disabled.
            out3 = tmp_path / "en.json"
            stats, _ = mlp.extract_mods(
                mods, out3, ["en_us"], target_lang="en_us", skip_translated=True
            )
            self.assertEqual(stats.skipped_translated, 0)
            self.assertEqual(stats.total_keys, 4)

            with self.assertRaises(mlp.PackError):
                mlp.extract_mods(
                    mods, out3, ["en_us"], target_lang="../bad", skip_translated=True
                )

    def test_source_priority_and_en_en_flag(self) -> None:
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            mods = tmp_path / "mods"
            out = tmp_path / "translations.json"
            make_jar(
                mods / "mod.jar",
                {
                    "assets/mod/lang/en_us.json": json.dumps({"k": "from en_us"}),
                    "assets/mod/lang/en_en.json": json.dumps(
                        {"k": "from en_en", "k2": "only en_en"}
                    ),
                },
            )

            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                rc = mlp.main(
                    [
                        "extract",
                        "--mods",
                        str(mods),
                        "--out",
                        str(out),
                        "--source",
                        "en_us,en_en",
                    ]
                )
            self.assertEqual(rc, 0)
            data = json.loads(out.read_text(encoding="utf-8"))
            # One source file is chosen per namespace, with --source order as priority.
            self.assertEqual(data["mod"]["k"]["source"], "from en_us")
            self.assertNotIn("k2", data["mod"])

            out.unlink()
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                rc = mlp.main(
                    [
                        "extract",
                        "--mods",
                        str(mods),
                        "--out",
                        str(out),
                        "--source",
                        "en_en",
                    ]
                )
            self.assertEqual(rc, 0)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(data["mod"]["k"]["source"], "from en_en")
            self.assertEqual(data["mod"]["k2"]["source"], "only en_en")


class PlaceholderTests(unittest.TestCase):
    def test_tokens(self) -> None:
        self.assertEqual(mlp.placeholder_tokens("Hello %s, %1$d and {0}"), ["%s", "%1$d", "{0}"])
        self.assertEqual(mlp.placeholder_tokens("100% ready"), [])
        self.assertEqual(mlp.placeholder_tokens("100%% ready"), [])
        self.assertEqual(mlp.placeholder_tokens("%.2f%% {name}"), ["%.2f", "{name}"])

    def test_mismatch_detection(self) -> None:
        self.assertIsNone(mlp.placeholder_mismatch("Hi %s", "Привет, %s"))
        mismatch = mlp.placeholder_mismatch("Hi %s, %d", "Привет, %d")
        self.assertIsNotNone(mismatch)
        assert mismatch is not None
        self.assertEqual(mismatch[0], ["%d", "%s"])
        self.assertEqual(mismatch[1], ["%d"])
        self.assertIsNotNone(mlp.placeholder_mismatch("Value {0}", "Значение"))
        self.assertIsNone(mlp.placeholder_mismatch("Value {0}", "Значение {0}"))


class BuildTests(unittest.TestCase):
    def _write_translations(self, path: Path) -> None:
        data = {
            "alpha": {
                "item.alpha.ruby": {"source": "Ruby", "translation": "Рубин"},
                "item.alpha.msg": {"source": "Hello %s", "translation": "Привет, %s!"},
                "item.alpha.empty": {"source": "Empty", "translation": "   "},
            },
            "beta": {
                "item.beta.sword": {"source": "Sword", "translation": "Меч"},
            },
            "gamma": {
                "item.gamma.untranslated": {"source": "Nope", "translation": ""},
            },
        }
        path.write_text(mlp.dump_translations(data), encoding="utf-8")

    def test_round_trip_dump_and_load(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.json"
            self._write_translations(path)
            loaded = mlp.load_translations(path)
            self.assertEqual(
                loaded["alpha"]["item.alpha.ruby"],
                {"source": "Ruby", "translation": "Рубин"},
            )
            self.assertEqual(mlp.dump_translations(loaded), path.read_text(encoding="utf-8"))

    def test_build_legacy_pack_and_copy(self) -> None:
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            translations = tmp_path / "t.json"
            out = tmp_path / "out" / "pack.zip"
            copy_dir = tmp_path / "resourcepacks"
            self._write_translations(translations)

            stats = mlp.build_pack(
                translations,
                lang="ru_ru",
                out_path=out,
                pack_name="My Pack",
                mc_version="1.21.1",
                copy_to=copy_dir,
            )
            self.assertEqual(stats.translated, 3)
            self.assertEqual(stats.skipped, 2)
            self.assertEqual(stats.namespaces, 2)
            self.assertEqual(stats.warnings, [])
            self.assertEqual(stats.pack_version.major, 34)
            self.assertTrue(out.is_file())
            self.assertEqual((copy_dir / "pack.zip").read_bytes(), out.read_bytes())

            entries = read_zip(out)
            self.assertEqual(
                set(entries),
                {
                    "pack.mcmeta",
                    "assets/alpha/lang/ru_ru.json",
                    "assets/beta/lang/ru_ru.json",
                },
            )
            meta = json.loads(entries["pack.mcmeta"])
            self.assertEqual(
                meta,
                {
                    "pack": {
                        "description": "My Pack [ru_ru]",
                        "pack_format": 34,
                    }
                },
            )
            alpha = json.loads(entries["assets/alpha/lang/ru_ru.json"])
            self.assertEqual(
                alpha,
                {
                    "item.alpha.msg": "Привет, %s!",
                    "item.alpha.ruby": "Рубин",
                },
            )
            self.assertNotIn("item.alpha.empty", alpha)

    def test_modern_pack_meta(self) -> None:
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            translations = tmp_path / "t.json"
            self._write_translations(translations)

            for version, expected in [
                ("1.21.9", [69, 0]),
                ("26.4.1", [104, 0]),
            ]:
                out = tmp_path / f"{version}.zip"
                stats = mlp.build_pack(
                    translations, out_path=out, mc_version=version
                )
                self.assertEqual(stats.pack_version.style, "modern")
                meta = json.loads(read_zip(out)["pack.mcmeta"])
                self.assertEqual(meta["pack"]["min_format"], expected)
                self.assertEqual(meta["pack"]["max_format"], expected)
                self.assertNotIn("pack_format", meta["pack"])

            # Explicit pack format forces modern style for >= 65.
            out = tmp_path / "manual.zip"
            stats = mlp.build_pack(
                translations, out_path=out, pack_format="70.0"
            )
            meta = json.loads(read_zip(out)["pack.mcmeta"])
            self.assertEqual(meta["pack"]["min_format"], [70, 0])
            self.assertEqual(stats.pack_version.major, 70)

    def test_placeholder_warning_and_strict_mode(self) -> None:
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            translations = tmp_path / "t.json"
            data = {
                "mod": {
                    "broken": {"source": "Hi %s, %d", "translation": "Привет, %d"},
                }
            }
            translations.write_text(mlp.dump_translations(data), encoding="utf-8")

            out = tmp_path / "strict.zip"
            stderr = io.StringIO()
            with redirect_stderr(stderr), self.assertRaises(mlp.PackError):
                mlp.build_pack(
                    translations,
                    out_path=out,
                    mc_version="1.21.1",
                    strict=True,
                )
            self.assertFalse(out.exists())
            self.assertIn("плейсхолдер", stderr.getvalue())

            out = tmp_path / "lenient.zip"
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                stats = mlp.build_pack(
                    translations,
                    out_path=out,
                    mc_version="1.21.1",
                    strict=False,
                )
            self.assertTrue(out.is_file())
            self.assertEqual(len(stats.warnings), 1)
            self.assertIn("плейсхолдер", stderr.getvalue())

    def test_build_errors(self) -> None:
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            translations = tmp_path / "empty.json"
            translations.write_text('{"mod": {"k": {"source": "x", "translation": ""}}}', encoding="utf-8")
            with self.assertRaises(mlp.PackError):
                mlp.build_pack(translations, out_path=tmp_path / "a.zip")
            with self.assertRaises(mlp.PackError):
                mlp.build_pack(
                    translations, out_path=tmp_path / "a.zip", lang="../ru"
                )
            with self.assertRaises(mlp.PackError):
                mlp.resolve_pack_version("1.0.0-does-not-exist", None)
            self.assertEqual(mlp.parse_pack_format("104.0"), (104, 0))
            self.assertEqual(mlp.parse_pack_format("34"), (34, 0))
            with self.assertRaises(mlp.PackError):
                mlp.parse_pack_format("64.1")

    def test_cli_build_errors_return_nonzero(self) -> None:
        with TemporaryDirectory() as tmp:
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                rc = mlp.main(
                    ["build", "--translations", str(Path(tmp) / "missing.json")]
                )
            self.assertEqual(rc, 2)
            self.assertIn("не найден", stderr.getvalue())


class WatchTests(unittest.TestCase):
    def test_watch_rebuilds_on_save(self) -> None:
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            translations = tmp_path / "t.json"
            out = tmp_path / "pack.zip"
            data = {
                "mod": {
                    "key": {"source": "Hello", "translation": "Привет"},
                }
            }
            translations.write_text(mlp.dump_translations(data), encoding="utf-8")
            process = subprocess.Popen(
                [
                    sys.executable,
                    str(ROOT / "mc_lang_pack.py"),
                    "watch",
                    "--translations",
                    str(translations),
                    "--out",
                    str(out),
                    "--mc-version",
                    "1.21.1",
                    "--interval",
                    "0.1",
                ],
                cwd=str(tmp_path),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                deadline = time.monotonic() + 8
                while not out.exists() and time.monotonic() < deadline:
                    self.assertIsNone(process.poll(), "watch завершился слишком рано")
                    time.sleep(0.05)
                self.assertTrue(out.exists(), "watch не собрал первый ресурспак")
                first = json.loads(read_zip(out)["assets/mod/lang/ru_ru.json"])

                # Simulate saving an invalid JSON file: watch must survive it.
                translations.write_text("{broken", encoding="utf-8")
                time.sleep(0.35)
                self.assertIsNone(process.poll(), "watch упал на битом JSON")

                # Now save a valid translation and wait for an automatic rebuild.
                data["mod"]["key"]["translation"] = "Привет, мир"
                data["mod"]["new"] = {"source": "New", "translation": "Новое"}
                translations.write_text(
                    mlp.dump_translations(data), encoding="utf-8"
                )
                deadline = time.monotonic() + 8
                rebuilt = None
                while time.monotonic() < deadline:
                    current = read_zip(out)["assets/mod/lang/ru_ru.json"]
                    if "нов" in current.lower():
                        rebuilt = json.loads(current)
                        break
                    time.sleep(0.05)
                self.assertIsNotNone(rebuilt, "watch не пересобрал ресурспак")
                assert rebuilt is not None
                self.assertEqual(rebuilt["key"], "Привет, мир")
                self.assertEqual(rebuilt["new"], "Новое")
                self.assertEqual(first, {"key": "Привет"})
            finally:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
                if process.stderr is not None:
                    process.stderr.close()
                if process.stdout is not None:
                    process.stdout.close()


class TranslationParsingTests(unittest.TestCase):
    def test_parse_translations_text_accepts_objects_and_legacy_strings(self) -> None:
        data = mlp.parse_translations_text(
            '{"mod": {"a": {"source": "A", "translation": "Б"}, "b": "B"}}'
        )
        self.assertEqual(data["mod"]["a"], {"source": "A", "translation": "Б"})
        self.assertEqual(data["mod"]["b"], {"source": "", "translation": "B"})

    def test_parse_translations_text_rejects_bad_shapes(self) -> None:
        cases = [
            ("{bad", "некорректный JSON"),
            ("[]", "верхнего уровня"),
            ('{"Bad": {}}', "namespace"),
            ('{"mod": []}', "namespace"),
            ('{"mod": {"k": 5}}', "ожидалась строка или объект"),
            ('{"mod": {"k": {"source": 1}}}', "должны быть строками"),
            ('{"mod": {"": {"source": "A"}}}', "пустой"),
        ]
        for raw, fragment in cases:
            with self.subTest(raw=raw):
                with self.assertRaises(mlp.PackError) as ctx:
                    mlp.parse_translations_text(raw, "t.json")
                self.assertIn(fragment, str(ctx.exception))

    def test_load_translations_handles_bom_and_missing(self) -> None:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.json"
            path.write_bytes(
                b"\xef\xbb\xbf" + mlp.dump_translations(
                    {"mod": {"k": {"source": "S", "translation": "T"}}}
                ).encode("utf-8")
            )
            data = mlp.load_translations(path)
            self.assertEqual(data["mod"]["k"]["translation"], "T")
            with self.assertRaises(mlp.PackError) as ctx:
                mlp.load_translations(Path(tmp) / "missing.json")
            self.assertIn("не найден", str(ctx.exception))

    def test_version_and_cli_commands_contain_no_mistral(self) -> None:
        out, help_out = io.StringIO(), io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit) as ctx:
            mlp.main(["--version"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn("2.1.0", out.getvalue())
        with redirect_stdout(help_out), self.assertRaises(SystemExit):
            mlp.main(["--help"])
        text = help_out.getvalue()
        for command in ("extract", "to-compact", "from-compact", "build", "watch", "gui"):
            self.assertIn(command, text)
        self.assertNotIn("translate", text)
        self.assertNotIn("mistral", text.lower())


class CompactFormatTests(unittest.TestCase):
    def sample_data(self) -> dict:
        return {
            "alpha": {
                "item.alpha.ruby": {"source": "Ruby", "translation": "Рубин"},
                "item.alpha.msg": {"source": "Hello %s", "translation": ""},
                "key with spaces": {"source": 'Line "one"\nLine | two', "translation": ""},
            },
            "beta": {
                "block.beta.ore": {"source": "Mystic Ore", "translation": "Тайная руда"},
                "block.beta.empty": {"source": "Empty", "translation": ""},
            },
        }

    def test_dump_compact_is_compact_and_parse_roundtrips_special_chars(self) -> None:
        data = self.sample_data()
        text = mlp.dump_compact(data)
        self.assertTrue(text.startswith(mlp.COMPACT_HEADER))
        self.assertIn("[alpha]", text)
        self.assertIn('item.alpha.ruby | "Ruby" | "Рубин"', text)
        self.assertIn('"key with spaces" | "Line \\"one\\"\\nLine | two" | ""', text)
        parsed = mlp.parse_compact(text)
        self.assertEqual(parsed, data)
        # A generated JSON roundtrip preserves the same values.
        generated = json.loads(mlp.dump_translations(parsed))
        self.assertEqual(generated["alpha"]["key with spaces"]["source"], 'Line "one"\nLine | two')

    def test_dump_compact_pending_only(self) -> None:
        text = mlp.dump_compact(self.sample_data(), pending_only=True)
        self.assertIn("item.alpha.msg", text)
        self.assertIn("block.beta.empty", text)
        self.assertNotIn("item.alpha.ruby", text)
        self.assertNotIn("block.beta.ore", text)
        parsed = mlp.parse_compact(text)
        self.assertEqual(
            parsed["alpha"]["item.alpha.msg"],
            {"source": "Hello %s", "translation": ""},
        )
        self.assertEqual(len(parsed["alpha"]), 2)

    def test_parse_compact_is_forgiving_for_unquoted_and_fences(self) -> None:
        text = (
            "```text\n"
            "# answer\n"
            "[alpha]\n"
            "item.alpha.msg | Hello %s | Привет, %s\n"
            "item.alpha.pipe | Pipe | a | b\n"
            "item.alpha.no_translation | Only source\n"
            "```\n"
        )
        parsed = mlp.parse_compact(text)
        self.assertEqual(
            parsed["alpha"]["item.alpha.msg"]["translation"], "Привет, %s"
        )
        self.assertEqual(parsed["alpha"]["item.alpha.pipe"]["translation"], "a | b")
        self.assertEqual(parsed["alpha"]["item.alpha.no_translation"]["translation"], "")

    def test_merge_compact_data_preserves_existing_and_empty_fields(self) -> None:
        existing = self.sample_data()
        incoming = {
            "alpha": {
                "item.alpha.ruby": {"source": "Ruby", "translation": "Рубиновый"},
                "item.alpha.msg": {"source": "Hello %s", "translation": "Привет, %s"},
                "item.alpha.new": {"source": "New", "translation": "Новый"},
            },
            "gamma": {"gamma.k": {"source": "G", "translation": "Г"}},
        }
        merged, stats = mlp.merge_compact_data(existing, incoming)
        self.assertEqual(merged["alpha"]["item.alpha.ruby"]["translation"], "Рубиновый")
        self.assertEqual(merged["alpha"]["item.alpha.msg"]["translation"], "Привет, %s")
        self.assertEqual(merged["alpha"]["key with spaces"]["translation"], "")
        self.assertEqual(merged["beta"]["block.beta.ore"]["translation"], "Тайная руда")
        self.assertEqual(merged["gamma"]["gamma.k"]["translation"], "Г")
        self.assertEqual(
            (stats.total, stats.added, stats.updated, stats.unchanged, stats.kept),
            (4, 2, 2, 0, 0),
        )

        # Empty translation from a compact answer must not erase a saved one.
        incoming_empty = {
            "alpha": {"item.alpha.ruby": {"source": "Changed source", "translation": ""}}
        }
        merged2, stats2 = mlp.merge_compact_data(merged, incoming_empty)
        self.assertEqual(merged2["alpha"]["item.alpha.ruby"]["translation"], "Рубиновый")
        self.assertEqual(merged2["alpha"]["item.alpha.ruby"]["source"], "Changed source")
        self.assertEqual(stats2.kept, 1)

    def test_generate_from_compact_replaces_or_merges(self) -> None:
        base = mlp.dump_translations(self.sample_data())
        compact = "[alpha]\nitem.alpha.msg | \"Hello %s\" | \"Привет, %s\"\n"
        merged_text, merged, stats = mlp.generate_from_compact(compact, base)
        self.assertIsNotNone(stats)
        self.assertEqual(stats.updated, 1)
        self.assertEqual(merged["alpha"]["item.alpha.msg"]["translation"], "Привет, %s")
        self.assertIn("item.alpha.ruby", merged["alpha"])
        self.assertEqual(json.loads(merged_text)["beta"]["block.beta.ore"]["translation"], "Тайная руда")

        replaced_text, replaced, stats2 = mlp.generate_from_compact(compact, base, replace=True)
        self.assertIsNone(stats2)
        self.assertEqual(set(replaced), {"alpha"})
        self.assertNotIn("item.alpha.ruby", replaced["alpha"])
        self.assertEqual(json.loads(replaced_text)["alpha"]["item.alpha.msg"]["translation"], "Привет, %s")

        created_text, created, stats3 = mlp.generate_from_compact(compact)
        self.assertIsNone(stats3)
        self.assertEqual(json.loads(created_text), created)

    def test_parse_compact_errors_have_line_info(self) -> None:
        cases = [
            ("item.x | \"A\" | \"\"", "вне раздела"),
            ("[Bad]\n", "недопустимый namespace"),
            ("[alpha]\nkey | \"unterminated\n", "незакрытая строка"),
            ("[alpha]\nkey only\n", "получено полей"),
            ("[alpha]\nk | \"A\" | \"B\"\nk | \"A\" | \"C\"\n", "дублируется ключ"),
            ("[alpha]\n | \"A\" | \"B\"\n", "пустой ключ"),
            ("[alpha]\nk | \"A\" | \"B\" | \"C\"\n", "получено полей"),
            ("[alpha]\n\"k\" | \"A\" | \"bad\n", "незакрытая строка"),
            ("[alpha]\nk | \"A\" | \"bad\"trailing\n", "некорректная JSON-строка"),
        ]
        for text, fragment in cases:
            with self.subTest(text=text):
                with self.assertRaises(mlp.PackError) as ctx:
                    mlp.parse_compact(text, "answer.txt")
                self.assertIn("answer.txt:", str(ctx.exception))
                self.assertIn(fragment, str(ctx.exception))

    def test_cli_to_compact_and_from_compact_roundtrip(self) -> None:
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            json_path = tmp_path / "translations.json"
            data = self.sample_data()
            json_path.write_text(mlp.dump_translations(data), encoding="utf-8")

            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                rc = mlp.main(
                    ["to-compact", "-t", str(json_path), "--pending-only"]
                )
            self.assertEqual(rc, 0)
            compact_path = tmp_path / "translations.compact.txt"
            self.assertTrue(compact_path.is_file())
            compact_text = compact_path.read_text(encoding="utf-8")
            self.assertIn("item.alpha.msg", compact_text)
            self.assertNotIn("item.alpha.ruby", compact_text)

            # stdout mode returns only the compact text.
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                rc = mlp.main(["to-compact", "-t", str(json_path), "-o", "-"])
            self.assertEqual(rc, 0)
            self.assertTrue(out.getvalue().startswith(mlp.COMPACT_HEADER))

            # Fill in the pending translation as an LLM answer would.
            answer_path = tmp_path / "answer.txt"
            answer_path.write_text(
                compact_text.replace(
                    'item.alpha.msg | "Hello %s" | ""',
                    'item.alpha.msg | "Hello %s" | "Привет, %s"',
                ).replace(
                    '"key with spaces" | "Line \\"one\\"\\nLine | two" | ""',
                    '"key with spaces" | "Line \\"one\\"\\nLine | two" | "Текст"',
                ),
                encoding="utf-8",
            )
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(io.StringIO()):
                rc = mlp.main(
                    ["from-compact", "-i", str(answer_path), "-t", str(json_path)]
                )
            self.assertEqual(rc, 0)
            self.assertIn("обновлено", out.getvalue())
            updated = json.loads(json_path.read_text(encoding="utf-8"))
            self.assertEqual(updated["alpha"]["item.alpha.msg"]["translation"], "Привет, %s")
            self.assertEqual(updated["alpha"]["key with spaces"]["translation"], "Текст")
            self.assertEqual(updated["alpha"]["item.alpha.ruby"]["translation"], "Рубин")

            # --replace regenerates the target JSON from the compact file only.
            replace_target = tmp_path / "replaced.json"
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                rc = mlp.main(
                    [
                        "from-compact", "-i", str(answer_path),
                        "-t", str(replace_target), "--replace",
                    ]
                )
            self.assertEqual(rc, 0)
            replaced = json.loads(replace_target.read_text(encoding="utf-8"))
            self.assertNotIn("item.alpha.ruby", replaced["alpha"])

            # Errors return non-zero with a readable message.
            bad_path = tmp_path / "bad.txt"
            bad_path.write_text("[alpha]\nbroken\n", encoding="utf-8")
            err = io.StringIO()
            with redirect_stdout(io.StringIO()), redirect_stderr(err):
                rc = mlp.main(["from-compact", "-i", str(bad_path), "-t", str(json_path)])
            self.assertEqual(rc, 2)
            self.assertIn("bad.txt:2", err.getvalue())


@unittest.skipUnless(gui is not None, "PySide6 не установлен")
class GuiBackendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from PySide6.QtCore import QCoreApplication

        cls._app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_path = Path(self._tmp.name)
        self.cfg = self.tmp_path / "cfg"
        patcher = patch.object(mlp, "app_config_dir", return_value=self.cfg)
        patcher.start()
        self.addCleanup(patcher.stop)
        env_patcher = patch.dict(os.environ, {}, clear=False)
        env_patcher.start()
        self.addCleanup(env_patcher.stop)
        os.environ.pop(gui.RENDERER_ENV, None)
        self.translations = self.tmp_path / "translations.json"
        self.translations.write_text(
            mlp.dump_translations(
                {
                    "alpha": {
                        "msg": {"source": "Hello %s", "translation": ""},
                        "sword": {"source": "Sword", "translation": ""},
                        "shield": {"source": "Shield", "translation": "Щит"},
                    }
                }
            ),
            encoding="utf-8",
        )

    def make_backend(self, **overrides):
        settings = {
            **gui.default_settings(),
            "modsDir": str(self.tmp_path / "mods"),
            "translationsPath": str(self.translations),
            "outZip": str(self.tmp_path / "out" / "pack.zip"),
            "copyTo": "",
            "mcVersion": "1.21.1",
            "renderer": "auto",
        }
        settings.update(overrides)
        backend = gui.Backend(
            renderer_label="OpenGL",
            renderer_choice="auto",
            actual_renderer="opengl",
            settings=settings,
        )
        self.addCleanup(backend.shutdown)
        return backend

    def wait_for(self, predicate, timeout: float = 8.0) -> bool:
        from PySide6.QtCore import QCoreApplication

        deadline = time.time() + timeout
        while time.time() < deadline:
            QCoreApplication.processEvents()
            if predicate():
                return True
            time.sleep(0.01)
        QCoreApplication.processEvents()
        return bool(predicate())

    def test_wayland_disables_webengine_gpu_compositing(self) -> None:
        from unittest.mock import patch

        base = {"WAYLAND_DISPLAY": "wayland-1", "XDG_SESSION_TYPE": "wayland"}
        with patch.dict(os.environ, base, clear=True):
            gui.configure_webengine_chromium_flags("linux")
            self.assertIn("--disable-gpu", os.environ["QTWEBENGINE_CHROMIUM_FLAGS"])
        with patch.dict(
            os.environ,
            {**base, "QTWEBENGINE_CHROMIUM_FLAGS": "--enable-logging"},
            clear=True,
        ):
            gui.configure_webengine_chromium_flags("linux")
            flags = os.environ["QTWEBENGINE_CHROMIUM_FLAGS"]
            self.assertIn("--enable-logging", flags)
            self.assertIn("--disable-gpu", flags)
        with patch.dict(
            os.environ,
            {**base, "QTWEBENGINE_CHROMIUM_FLAGS": "--use-gl=angle"},
            clear=True,
        ):
            gui.configure_webengine_chromium_flags("linux")
            self.assertEqual(os.environ["QTWEBENGINE_CHROMIUM_FLAGS"], "--use-gl=angle")
        with patch.dict(os.environ, {"XDG_SESSION_TYPE": "x11"}, clear=True):
            gui.configure_webengine_chromium_flags("linux")
            self.assertNotIn("QTWEBENGINE_CHROMIUM_FLAGS", os.environ)

    def test_settings_sanitize_and_renderer_resolution(self) -> None:
        defaults = gui.default_settings()
        self.assertEqual(defaults["renderer"], "auto")
        self.assertNotIn("apiKey", defaults)
        self.assertNotIn("batchSize", defaults)

        cleaned = gui._sanitize_settings(
            {
                "batchSize": 100000,
                "limit": -5,
                "retries": 0,
                "timeout": 0,
                "watchInterval": 999,
                "keyBackend": "bad",
                "renderer": "bad",
                "apiKey": "must-not-be-kept",
                "lang": "",
                "packName": "  ",
                "strict": "yes",
            }
        )
        self.assertEqual(set(cleaned), set(defaults))
        self.assertEqual(cleaned["watchInterval"], 60.0)
        self.assertEqual(cleaned["renderer"], "auto")
        self.assertNotIn("apiKey", cleaned)
        self.assertNotIn("keyBackend", cleaned)
        self.assertEqual(cleaned["lang"], mlp.DEFAULT_TARGET_LANG)
        self.assertEqual(cleaned["sourceLang"], mlp.DEFAULT_SOURCE)
        self.assertEqual(cleaned["packName"], mlp.DEFAULT_PACK_NAME)
        self.assertFalse(cleaned["strict"])
        self.assertTrue(cleaned["skipTranslated"])

        saved = gui.save_settings(
            {"modsDir": str(self.tmp_path / "mods"), "apiKey": "secret-value"}
        )
        loaded = gui.load_settings()
        self.assertEqual(loaded["modsDir"], str(self.tmp_path / "mods"))
        self.assertNotIn("apiKey", saved)
        self.assertNotIn("apiKey", loaded)
        raw = gui.settings_path().read_text(encoding="utf-8")
        self.assertNotIn("secret-value", raw)
        self.assertIn('"renderer"', raw)

        self.assertEqual(
            gui.resolve_renderer(None, {"renderer": "auto"}, vulkan_probe=lambda: True),
            ("auto", "vulkan"),
        )
        self.assertEqual(
            gui.resolve_renderer(None, {"renderer": "auto"}, vulkan_probe=lambda: False),
            ("auto", "opengl"),
        )
        self.assertEqual(
            gui.resolve_renderer("opengl", {"renderer": "vulkan"}, vulkan_probe=lambda: True),
            ("opengl", "opengl"),
        )
        self.assertEqual(
            gui.resolve_renderer(None, {"renderer": "vulkan"}, vulkan_probe=lambda: False),
            ("vulkan", "vulkan"),
        )
        with patch.dict(os.environ, {gui.RENDERER_ENV: "opengl"}):
            self.assertEqual(
                gui.resolve_renderer(None, {"renderer": "auto"}, vulkan_probe=lambda: True),
                ("opengl", "opengl"),
            )

    def test_editor_read_save_and_validation(self) -> None:
        backend = self.make_backend()
        missing = self.tmp_path / "missing.json"
        info = backend.readEditorFile(str(missing))
        self.assertFalse(info["ok"])
        self.assertIn("не создан", info["error"])

        bom_path = self.tmp_path / "bom.json"
        bom_path.write_bytes(b"\xef\xbb\xbf" + self.translations.read_bytes())
        info = backend.readEditorFile(str(bom_path))
        self.assertTrue(info["ok"])
        self.assertFalse(info["text"].startswith("\ufeff"))
        self.assertIn("Hello %s", info["text"])

        stats_events: list[bool] = []
        backend.statsChanged.connect(lambda: stats_events.append(True))
        new_text = mlp.dump_translations(
            {
                "alpha": {
                    "msg": {"source": "Hello %s", "translation": "Привет, %s!"},
                    "sword": {"source": "Sword", "translation": ""},
                    "shield": {"source": "Shield", "translation": "Щит"},
                },
                "beta": {"new": {"source": "New", "translation": ""}},
            }
        )
        result = backend.saveEditorFile(str(self.translations), new_text)
        self.assertTrue(result["ok"], result["error"])
        self.assertEqual(result["total"], 4)
        self.assertEqual(result["translated"], 2)
        self.assertEqual(result["pending"], 2)
        self.assertEqual(result["namespaces"], 2)
        self.assertEqual(self.translations.read_text(encoding="utf-8"), new_text)
        self.assertTrue(stats_events)
        stats = backend.stats(str(self.translations))
        self.assertEqual(stats["total"], 4)
        self.assertEqual(stats["progress"], 0.5)

        before = self.translations.read_text(encoding="utf-8")
        bad_json = backend.saveEditorFile(str(self.translations), '{"alpha": ')
        self.assertFalse(bad_json["ok"])
        self.assertIn("некорректный JSON", bad_json["error"])
        self.assertEqual(self.translations.read_text(encoding="utf-8"), before)

        bad_ns = backend.saveEditorFile(
            str(self.translations), '{"Bad Namespace": {}}'
        )
        self.assertFalse(bad_ns["ok"])
        self.assertIn("недопустимый namespace", bad_ns["error"])
        self.assertEqual(self.translations.read_text(encoding="utf-8"), before)

        empty = backend.saveEditorFile("", "")
        self.assertFalse(empty["ok"])
        self.assertIn("не указан", empty["error"])

    def test_compact_conversion_via_gui_backend(self) -> None:
        backend = self.make_backend()
        base_text = self.translations.read_text(encoding="utf-8")

        all_res = backend.compactFromJson(base_text, False)
        self.assertTrue(all_res["ok"])
        self.assertEqual(all_res["entries"], 3)
        self.assertEqual(all_res["total"], 3)
        self.assertIn('msg | "Hello %s" | ""', all_res["text"])
        self.assertIn('shield | "Shield" | "Щит"', all_res["text"])

        pending = backend.compactFromJson(base_text, True)
        self.assertTrue(pending["ok"])
        self.assertEqual(pending["entries"], 2)
        self.assertNotIn("shield |", pending["text"])

        bad_json = backend.compactFromJson("{broken", False)
        self.assertFalse(bad_json["ok"])
        self.assertIn("JSON", bad_json["error"])

        answer = pending["text"].replace(
            'msg | "Hello %s" | ""', 'msg | "Hello %s" | "Привет, %s"'
        ).replace(
            'sword | "Sword" | ""', 'sword | "Sword" | "Меч"'
        )
        converted = backend.jsonFromCompact(base_text, answer, False)
        self.assertTrue(converted["ok"], converted["error"])
        self.assertEqual(converted["total"], 2)
        self.assertEqual(converted["updated"], 2)
        self.assertEqual(converted["added"], 0)
        self.assertEqual(converted["namespaces"], 1)
        result = json.loads(converted["text"])
        self.assertEqual(result["alpha"]["msg"]["translation"], "Привет, %s")
        self.assertEqual(result["alpha"]["sword"]["translation"], "Меч")
        # Existing keys not present in the pending compact answer stay intact.
        self.assertEqual(result["alpha"]["shield"]["translation"], "Щит")
        # Conversion is a preview: the JSON file on disk is untouched.
        self.assertEqual(
            self.translations.read_text(encoding="utf-8"), base_text
        )

        replaced = backend.jsonFromCompact(base_text, answer, True)
        self.assertTrue(replaced["ok"])
        self.assertTrue(replaced["replaced"])
        replaced_data = json.loads(replaced["text"])
        self.assertNotIn("shield", replaced_data["alpha"])

        bad_compact = backend.jsonFromCompact(base_text, "[alpha]\nbroken\n", False)
        self.assertFalse(bad_compact["ok"])
        self.assertIn("<редактор>:2", bad_compact["error"])
        self.assertTrue(backend.clipboardText() == "")
        backend.copyToClipboard("ignored-without-gui-app")

    def test_extract_skips_translated_via_gui_backend(self) -> None:
        self.translations.unlink()
        mods = self.tmp_path / "mods"
        make_jar(
            mods / "alpha.jar",
            {
                "assets/alpha/lang/en_us.json": json.dumps(
                    {
                        "item.alpha.ruby": "Ruby",
                        "item.alpha.official": "Official",
                        "item.alpha.blank": "Blank",
                    }
                ),
                "assets/alpha/lang/ru_ru.json": json.dumps(
                    {"item.alpha.official": "Официальный"}, ensure_ascii=False
                ),
            },
        )
        backend = self.make_backend()
        extracted: list[dict] = []
        logs: list[tuple[str, str]] = []
        backend.extractFinished.connect(extracted.append)
        backend.logLine.connect(lambda text, level: logs.append((text, level)))
        backend.extract(
            {
                "modsDir": str(mods),
                "translationsPath": str(self.translations),
                "sourceLang": "en_us",
                "prune": False,
                "targetLang": "ru_ru",
                "skipTranslated": True,
            }
        )
        self.assertTrue(self.wait_for(lambda: bool(extracted)))
        result = extracted[0]
        self.assertEqual(result["totalKeys"], 2)
        self.assertEqual(result["skippedTranslated"], 1)
        self.assertEqual(result["targetLang"], "ru_ru")
        data = json.loads(self.translations.read_text(encoding="utf-8"))
        self.assertEqual(set(data["alpha"]), {"item.alpha.ruby", "item.alpha.blank"})
        self.assertTrue(any("Пропущено строк" in text for text, _ in logs))

        # Turning the option off extracts the string already translated in the jar.
        extracted.clear()
        backend.extract(
            {
                "modsDir": str(mods),
                "translationsPath": str(self.translations),
                "sourceLang": "en_us",
                "prune": False,
                "targetLang": "ru_ru",
                "skipTranslated": False,
            }
        )
        self.assertTrue(self.wait_for(lambda: len(extracted) == 1))
        self.assertEqual(extracted[0]["totalKeys"], 3)
        self.assertEqual(extracted[0]["skippedTranslated"], 0)
        data = json.loads(self.translations.read_text(encoding="utf-8"))
        self.assertEqual(
            set(data["alpha"]),
            {"item.alpha.ruby", "item.alpha.blank", "item.alpha.official"},
        )

    def test_extract_build_flow(self) -> None:
        self.translations.unlink()
        mods = self.tmp_path / "mods"
        lang_jar(
            mods / "alpha.jar",
            "alpha",
            "en_us",
            {"item.alpha.ruby": "Ruby", "item.alpha.msg": "Hello %s"},
        )
        backend = self.make_backend()
        extracted: list[dict] = []
        logs: list[tuple[str, str]] = []
        backend.extractFinished.connect(extracted.append)
        backend.logLine.connect(lambda text, level: logs.append((text, level)))
        backend.extract(
            {
                "modsDir": str(mods),
                "translationsPath": str(self.translations),
                "sourceLang": "en_us",
                "prune": False,
            }
        )
        self.assertTrue(self.wait_for(lambda: bool(extracted)))
        self.assertEqual(extracted[0]["jarsTotal"], 1)
        self.assertEqual(extracted[0]["jarsWithLang"], 1)
        self.assertEqual(extracted[0]["totalKeys"], 2)
        self.assertEqual(extracted[0]["newKeys"], 2)
        self.assertEqual(extracted[0]["preserved"], 0)
        self.assertFalse(backend.busy)
        self.assertTrue(any(level == "success" for _, level in logs))
        stats = backend.stats(str(self.translations))
        self.assertTrue(stats["exists"])
        self.assertEqual(stats["total"], 2)
        self.assertEqual(stats["pending"], 2)

        info = backend.readEditorFile(str(self.translations))
        self.assertTrue(info["ok"])
        data = json.loads(info["text"])
        data["alpha"]["item.alpha.ruby"]["translation"] = "Рубин"
        data["alpha"]["item.alpha.msg"]["translation"] = "Привет, %s!"
        saved = backend.saveEditorFile(
            str(self.translations),
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        )
        self.assertTrue(saved["ok"], saved["error"])

        built: list[dict] = []
        backend.buildFinished.connect(built.append)
        backend.build(
            {
                "translationsPath": str(self.translations),
                "lang": "ru_ru",
                "outZip": str(self.tmp_path / "out" / "pack.zip"),
                "copyTo": "",
                "packName": "Test Pack",
                "description": "",
                "mcVersion": "1.21.1",
                "packFormat": "",
                "strict": False,
            }
        )
        self.assertTrue(self.wait_for(lambda: bool(built)))
        self.assertEqual(built[0]["source"], "main")
        self.assertEqual(built[0]["lang"], "ru_ru")
        self.assertEqual(built[0]["translated"], 2)
        self.assertEqual(built[0]["namespaces"], 1)
        self.assertEqual(built[0]["packFormat"], "34")
        self.assertFalse(backend.busy)
        files = read_zip(Path(built[0]["outPath"]))
        self.assertIn("pack.mcmeta", files)
        self.assertIn("assets/alpha/lang/ru_ru.json", files)
        self.assertEqual(
            json.loads(files["assets/alpha/lang/ru_ru.json"])["item.alpha.ruby"],
            "Рубин",
        )

        # Placeholder mismatch: non-strict warns, strict cancels the build.
        data["alpha"]["item.alpha.msg"]["translation"] = "Привет!"
        backend.saveEditorFile(
            str(self.translations),
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        )
        warnings_build: list[dict] = []
        backend.buildFinished.connect(warnings_build.append)
        backend.build(
            {
                "translationsPath": str(self.translations),
                "lang": "ru_ru",
                "outZip": str(self.tmp_path / "out" / "warn.zip"),
                "mcVersion": "1.21.1",
            }
        )
        self.assertTrue(self.wait_for(lambda: bool(warnings_build)))
        self.assertEqual(warnings_build[0]["warningCount"], 1)

        failed: list[tuple[str, str]] = []
        backend.operationFailed.connect(lambda kind, msg: failed.append((kind, msg)))
        strict_out = self.tmp_path / "out" / "strict.zip"
        backend.build(
            {
                "translationsPath": str(self.translations),
                "lang": "ru_ru",
                "outZip": str(strict_out),
                "mcVersion": "1.21.1",
                "strict": True,
            }
        )
        self.assertTrue(self.wait_for(lambda: bool(failed)))
        self.assertEqual(failed[0][0], "build")
        self.assertIn("плейсхолдер", failed[0][1].lower())
        self.assertFalse(strict_out.exists())

    def test_extract_error_is_reported(self) -> None:
        backend = self.make_backend()
        errors: list[tuple[str, str]] = []
        backend.operationFailed.connect(lambda kind, msg: errors.append((kind, msg)))
        backend.extract(
            {
                "modsDir": str(self.tmp_path / "no_such_mods"),
                "translationsPath": str(self.translations),
                "sourceLang": "en_us",
                "prune": False,
            }
        )
        self.assertTrue(self.wait_for(lambda: bool(errors)))
        self.assertEqual(errors[0][0], "extract")
        self.assertIn("не найдена", errors[0][1].lower())
        self.assertFalse(backend.busy)

    def test_watch_rebuilds_on_change_survives_bad_json_and_stops(self) -> None:
        backend = self.make_backend()
        opts = {
            "translationsPath": str(self.translations),
            "lang": "ru_ru",
            "outZip": str(self.tmp_path / "out" / "watch.zip"),
            "copyTo": "",
            "packName": "Watch Pack",
            "description": "",
            "mcVersion": "1.21.1",
            "packFormat": "",
            "strict": False,
            "watchInterval": 0.2,
        }
        builds: list[dict] = []
        states: list[tuple[bool, str]] = []
        logs: list[tuple[str, str]] = []
        backend.buildFinished.connect(builds.append)
        backend.watchStateChanged.connect(lambda en, msg: states.append((en, msg)))
        backend.logLine.connect(lambda text, level: logs.append((text, level)))
        backend.setWatch(True, opts)
        self.assertTrue(self.wait_for(lambda: len(builds) >= 1))
        self.assertEqual(builds[0]["source"], "watch")
        self.assertEqual(builds[0]["translated"], 1)
        self.assertTrue(Path(builds[0]["outPath"]).is_file())

        data = mlp.load_translations(self.translations)
        data["alpha"]["msg"]["translation"] = "Привет, %s!"
        backend.saveEditorFile(
            str(self.translations),
            mlp.dump_translations(data),
        )
        self.assertTrue(self.wait_for(lambda: len(builds) >= 2))
        self.assertEqual(builds[-1]["translated"], 2)

        # Broken JSON is logged by watch, but the watcher keeps running and
        # rebuilds again once the file is valid.
        self.translations.write_text("{broken", encoding="utf-8")
        self.assertTrue(
            self.wait_for(
                lambda: any("Ошибка автосборки" in text for text, _ in logs)
            )
        )
        self.assertTrue(states and states[-1][0])
        data["alpha"]["sword"]["translation"] = "Меч"
        backend.saveEditorFile(
            str(self.translations),
            mlp.dump_translations(data),
        )
        self.assertTrue(self.wait_for(lambda: len(builds) >= 3))
        self.assertEqual(builds[-1]["translated"], 3)

        backend.setWatch(False, opts)
        self.assertFalse(states[-1][0])
        self._app.processEvents()

    def test_bridge_signals_and_monaco_asset_server(self) -> None:
        bridge = gui.MonacoBridge()
        ready: list[bool] = []
        states: list[tuple] = []
        cursors: list[tuple[int, int]] = []
        docs: list[tuple[str, str]] = []
        saves: list[str] = []
        commands: list[str] = []
        infos: list[str] = []
        errors: list[str] = []
        confirmed: list[bool] = []
        bridge.webReady.connect(lambda: ready.append(True))
        bridge.stateChanged.connect(
            lambda *args: states.append(args)
        )
        bridge.cursorChanged.connect(lambda line, col: cursors.append((line, col)))
        bridge.documentPushed.connect(lambda path, text: docs.append((path, text)))
        bridge.saveRequested.connect(lambda text: saves.append(text))
        bridge.commandRequested.connect(lambda command: commands.append(command))
        bridge.infoMessage.connect(lambda text: infos.append(text))
        bridge.errorReported.connect(lambda text: errors.append(text))
        bridge.savedConfirmed.connect(lambda: confirmed.append(True))
        bridge.markWebReady()
        bridge.reportState(True, False, 4, 1, 2, 3, "err")
        bridge.reportCursor(7, 9)
        bridge.pushDocument("p.json", "{}")
        bridge.requestSave("{}")
        bridge.sendCommand("next")
        bridge.reportInfo("info")
        bridge.reportError("error")
        bridge.confirmSaved()
        self.assertEqual(ready, [True])
        self.assertEqual(states, [(True, False, 4, 1, 2, 3, "err")])
        self.assertEqual(cursors, [(7, 9)])
        self.assertEqual(docs, [("p.json", "{}")])
        self.assertEqual(saves, ["{}"])
        self.assertEqual(commands, ["next"])
        self.assertEqual(infos, ["info"])
        self.assertEqual(errors, ["error"])
        self.assertEqual(confirmed, [True])

        with self.assertRaises(mlp.PackError):
            gui.MonacoAssetServer(self.tmp_path / "missing_assets").start()

        server = gui.MonacoAssetServer(gui.MONACO_DIR)
        url = server.start()
        try:
            self.assertTrue(url.startswith("http://127.0.0.1:"))
            base = url.rsplit("/", 1)[0]
            with urllib.request.urlopen(url, timeout=5) as resp:
                html = resp.read().decode("utf-8")
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
                self.assertIn("editor.js", html)
                self.assertIn("vs/loader.js", html)
            with urllib.request.urlopen(base + "/vs/loader.js", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn("javascript", resp.headers.get("Content-Type", ""))
                self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
                self.assertGreater(len(resp.read()), 1000)
            with urllib.request.urlopen(base + "/editor.css", timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn("text/css", resp.headers.get("Content-Type", ""))
            with self.assertRaises(urllib.error.HTTPError) as err:
                urllib.request.urlopen(base + "/no-such-file.js", timeout=5)
            self.assertEqual(err.exception.code, 404)
            err.exception.close()
        finally:
            server.stop()

    def test_unknown_errors_are_converted_to_user_errors(self) -> None:
        backend = self.make_backend()
        errors: list[tuple[str, str]] = []
        backend.operationFailed.connect(lambda kind, msg: errors.append((kind, msg)))
        with patch.object(mlp, "extract_mods", side_effect=RuntimeError("boom")):
            backend.extract(
                {
                    "modsDir": str(self.tmp_path / "mods"),
                    "translationsPath": str(self.translations),
                }
            )
            self.assertTrue(self.wait_for(lambda: bool(errors)))
        self.assertEqual(errors[0][0], "extract")
        self.assertIn("Внутренняя ошибка", errors[0][1])
        self.assertIn("boom", errors[0][1])

    def test_mistral_integration_removed(self) -> None:
        for attr in (
            "MistralTranslator", "create_mistral_translator", "translate_file",
            "acquire_api_key_configured", "store_api_key", "vault_path",
        ):
            self.assertFalse(hasattr(mlp, attr), attr)
        for attr in (
            "startTranslate", "cancelTranslate", "saveKey", "checkStoredKey",
            "deleteKeys", "keyStatus",
        ):
            self.assertFalse(hasattr(gui.Backend, attr), attr)
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
        self.assertNotIn("mistral", requirements)
        self.assertNotIn("keyring", requirements)
        self.assertIn("pyside6-webengine", requirements)


@unittest.skipUnless(
    gui is not None and os.environ.get("DISPLAY") and sys.platform.startswith("linux"),
    "нужен Linux/X11-дисплей и PySide6",
)
class GuiSmokeTests(unittest.TestCase):
    def run_gui_smoke(
        self,
        renderer: str,
        smoke_ms: str = "1200",
        extra_env: dict | None = None,
        timeout: float = 45.0,
    ) -> str:
        with TemporaryDirectory() as tmp:
            env = dict(os.environ)
            env.update(
                {
                    "QT_QPA_PLATFORM": "xcb",
                    "XDG_CONFIG_HOME": tmp,
                    "MC_LANG_PACK_SMOKE_EXIT_MS": smoke_ms,
                    "MC_LANG_PACK_DEBUG": "1",
                }
            )
            if extra_env:
                env.update(extra_env)
            proc = subprocess.run(
                [sys.executable, str(ROOT / "mc_lang_pack.py"), "gui", "--renderer", renderer],
                cwd=str(ROOT),
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertNotIn("Uncaught", proc.stderr)
            self.assertNotIn("TypeError", proc.stderr)
            self.assertNotIn("ReferenceError", proc.stderr)
            return proc.stderr

    def test_opengl_window_smoke(self) -> None:
        self.run_gui_smoke("opengl")

    def test_monaco_editor_loads_offscreen(self) -> None:
        stderr = self.run_gui_smoke(
            "opengl",
            smoke_ms="3500",
            extra_env={
                "QT_QPA_PLATFORM": "offscreen",
                "QT_QUICK_BACKEND": "software",
            },
        )
        # The page, Monaco loader and editor bundle were actually requested.
        self.assertIn("GET /vs/loader.js", stderr)
        self.assertIn("GET /vs/editor/editor.main.js", stderr)

    def test_vulkan_window_smoke(self) -> None:
        if not gui.detect_vulkan_available():
            self.skipTest("Vulkan недоступен")
        self.run_gui_smoke("vulkan")


if __name__ == "__main__":
    unittest.main()
