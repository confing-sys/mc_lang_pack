from __future__ import annotations

import io
import json
import os
import stat
import subprocess
import sys
import time
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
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


class FakeSdkError(Exception):
    def __init__(self, status: int, headers: dict[str, str] | None = None):
        super().__init__(f"HTTP {status}")
        self.raw_response = SimpleNamespace(
            status_code=status, headers=headers or {}, text="fake error body"
        )


def fake_response(
    translations: list[dict] | None = None,
    *,
    content: str | None = None,
    finish_reason: str = "stop",
    prompt_tokens: int = 10,
    completion_tokens: int = 5,
) -> SimpleNamespace:
    if content is None:
        content = json.dumps({"translations": translations or []}, ensure_ascii=False)
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason=finish_reason,
                message=SimpleNamespace(content=content),
            )
        ],
        usage=SimpleNamespace(
            prompt_tokens=prompt_tokens, completion_tokens=completion_tokens
        ),
    )


class FakeChat:
    def __init__(self, responses: list):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def complete(self, **kwargs):
        self.calls.append(kwargs)
        if not self.responses:
            raise AssertionError("FakeChat: no more scripted responses")
        item = self.responses.pop(0)
        if callable(item):
            item = item(kwargs)
        if isinstance(item, BaseException):
            raise item
        return item


class FakeClient:
    def __init__(self, responses: list):
        self.chat = FakeChat(responses)


def user_payload(call: dict) -> dict:
    return json.loads(call["messages"][1]["content"])


def item(name: str, source: str, namespace: str = "mod") -> mlp.TranslationItem:
    return mlp.TranslationItem(namespace, name, source)


class KeyStorageTests(unittest.TestCase):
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
        os.environ.pop(mlp.MISTRAL_ENV_VAR, None)

    def test_vault_roundtrip_wrong_password_and_tamper(self) -> None:
        secret = "test-secret-key-0123456789abcdef"
        password = "correct horse battery staple"
        blob = mlp.encrypt_vault_payload(secret, password)
        self.assertNotIn(secret.encode(), blob)
        self.assertEqual(mlp.decrypt_vault_payload(blob, password), secret)
        with self.assertRaises(mlp.PackError) as ctx:
            mlp.decrypt_vault_payload(blob, "wrong password 123")
        self.assertIn("мастер-пароль", str(ctx.exception).lower())

        tampered = json.loads(blob)
        raw = bytearray(mlp._b64d(tampered["ciphertext"]))
        raw[-1] ^= 0x01
        tampered["ciphertext"] = mlp._b64e(bytes(raw))
        with self.assertRaises(mlp.PackError):
            mlp.decrypt_vault_payload(
                json.dumps(tampered).encode(), password
            )

    def test_vault_saved_with_private_permissions_no_plaintext(self) -> None:
        secret = "test-secret-key-0123456789abcdef"
        password = "correct horse battery staple"
        with patch.object(mlp, "keyring_available", return_value=False):
            backend, description = mlp.store_api_key(
                secret, backend="auto", vault_password=password
            )
        self.assertEqual(backend, "vault")
        self.assertIn("зашифрованное", description)
        path = mlp.vault_path()
        raw = path.read_bytes()
        self.assertNotIn(secret.encode(), raw)
        self.assertNotIn(password.encode(), raw)
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(self.cfg.stat().st_mode), 0o700)

        with (
            patch.object(mlp, "keyring_get_key", return_value=None),
            patch.object(mlp, "_getpass", return_value=password) as getpass_mock,
        ):
            loaded, source = mlp.acquire_api_key(allow_prompt=False)
        self.assertEqual(loaded, secret)
        self.assertIn("зашифрованное", source)
        self.assertEqual(getpass_mock.call_count, 1)
        self.assertNotIn(secret, "\n".join(mlp.key_status_lines()))

    def test_vault_wrong_password_retries_three_times(self) -> None:
        secret = "test-secret-key-0123456789abcdef"
        with patch.object(mlp, "keyring_available", return_value=False):
            mlp.store_api_key(secret, backend="vault", vault_password="correct password")
        with (
            patch.object(mlp, "keyring_get_key", return_value=None),
            patch.object(mlp, "_getpass", return_value="wrong password") as getpass_mock,
            redirect_stderr(io.StringIO()),
        ):
            with self.assertRaises(mlp.PackError):
                mlp.acquire_api_key(allow_prompt=False)
        self.assertEqual(getpass_mock.call_count, 3)

    def test_env_and_keyring_priority(self) -> None:
        env_key = "env-key-0123456789abcdefghij"
        ring_key = "keyring-key-0123456789abcdef"
        with patch.dict(os.environ, {mlp.MISTRAL_ENV_VAR: env_key}):
            key, source = mlp.acquire_api_key(allow_prompt=False)
        self.assertEqual(key, env_key)
        self.assertIn("MISTRAL_API_KEY", source)

        with (
            patch.dict(os.environ, {mlp.MISTRAL_ENV_VAR: ""}),
            patch.object(mlp, "keyring_get_key", return_value=ring_key),
        ):
            key, source = mlp.acquire_api_key(allow_prompt=False)
        self.assertEqual(key, ring_key)
        self.assertIn("keyring", source)

    def test_key_status_never_prints_key_and_redaction(self) -> None:
        secret = "status-secret-0123456789abcdef"
        with (
            patch.dict(os.environ, {mlp.MISTRAL_ENV_VAR: secret}),
            patch.object(mlp, "keyring_backend_name", return_value=None),
        ):
            text = "\n".join(mlp.key_status_lines())
        self.assertIn("задана", text)
        self.assertNotIn(secret, text)
        self.assertNotIn(secret, mlp.redact_secret(f"boom {secret} tail", secret))
        self.assertEqual(mlp.redact_secret("boom", None), "boom")

    def test_keyring_store_removes_vault_and_vault_store_removes_keyring(self) -> None:
        secret = "store-secret-0123456789abcdef"
        with patch.object(mlp, "keyring_available", return_value=False):
            mlp.store_api_key(secret, backend="vault", vault_password="correct password")
        self.assertTrue(mlp.vault_path().exists())

        with (
            patch.object(mlp, "keyring_available", return_value=True),
            patch.object(mlp, "keyring_backend_name", return_value="fake.Keyring"),
            patch.object(mlp, "keyring_set_key") as set_mock,
        ):
            backend, _ = mlp.store_api_key(secret, backend="keyring")
        self.assertEqual(backend, "keyring")
        set_mock.assert_called_once_with(secret)
        self.assertFalse(mlp.vault_path().exists())

        with (
            patch.object(mlp, "keyring_available", return_value=True),
            patch.object(mlp, "keyring_delete_key", return_value=True) as delete_mock,
        ):
            backend, _ = mlp.store_api_key(
                secret, backend="vault", vault_password="correct password"
            )
        self.assertEqual(backend, "vault")
        delete_mock.assert_called_once_with()
        self.assertTrue(mlp.vault_path().exists())

    def test_auto_falls_back_to_vault_if_keyring_fails(self) -> None:
        secret = "auto-secret-0123456789abcdef"
        with (
            patch.object(mlp, "keyring_available", return_value=True),
            patch.object(
                mlp, "keyring_set_key", side_effect=mlp.PackError("locked")
            ),
            patch.object(mlp, "keyring_delete_key", return_value=False),
            redirect_stderr(io.StringIO()),
        ):
            backend, _ = mlp.store_api_key(
                secret, backend="auto", vault_password="correct password"
            )
        self.assertEqual(backend, "vault")
        self.assertTrue(mlp.vault_path().exists())


class MistralTranslatorTests(unittest.TestCase):
    def make_translator(self, responses: list, **kwargs) -> tuple[mlp.MistralTranslator, FakeClient]:
        client = FakeClient(responses)
        translator = mlp.MistralTranslator(
            client,
            "mistral-small-latest",
            "ru_ru",
            sdk_errors=(FakeSdkError,),
            sleep_fn=lambda _delay: None,
            **kwargs,
        )
        return translator, client

    def test_successful_batch(self) -> None:
        translator, client = self.make_translator(
            [fake_response([
                {"id": 0, "translation": "Привет, %s!"},
                {"id": 1, "translation": "Меч"},
            ])]
        )
        results, errors = translator.translate_items(
            [item("msg", "Hello %s"), item("sword", "Sword")]
        )
        self.assertEqual(results, {0: "Привет, %s!", 1: "Меч"})
        self.assertEqual(errors, {})
        self.assertEqual(len(client.chat.calls), 1)
        call = client.chat.calls[0]
        self.assertEqual(call["model"], "mistral-small-latest")
        self.assertEqual(call["response_format"], {"type": "json_object"})
        payload = user_payload(call)
        self.assertEqual(payload["target_language"], "ru_ru")
        self.assertEqual(
            payload["items"][0],
            {"id": 0, "namespace": "mod", "key": "msg", "text": "Hello %s"},
        )
        self.assertIn("fix_these_problems", mlp._system_prompt("ru_ru"))
        self.assertEqual(translator.usage, {"requests": 1, "prompt_tokens": 10, "completion_tokens": 5})

    def test_placeholder_feedback_retries_only_bad_item(self) -> None:
        translator, client = self.make_translator(
            [
                fake_response([
                    {"id": 0, "translation": "Привет, %d!"},  # broke %s
                    {"id": 1, "translation": "Меч"},
                ]),
                fake_response([{"id": 0, "translation": "Привет, %s!"}]),
            ]
        )
        results, errors = translator.translate_items(
            [item("msg", "Hello %s"), item("sword", "Sword")]
        )
        self.assertEqual(results, {0: "Привет, %s!", 1: "Меч"})
        self.assertEqual(errors, {})
        self.assertEqual(len(client.chat.calls), 2)
        second_payload = user_payload(client.chat.calls[1])
        self.assertEqual([entry["id"] for entry in second_payload["items"]], [0])
        self.assertIn("0", second_payload["fix_these_problems"])
        self.assertIn("плейсхолдер", second_payload["fix_these_problems"]["0"])
        self.assertEqual(translator.usage["requests"], 2)

    def test_markdown_fence_missing_id_and_bare_list_parse(self) -> None:
        fenced = "```json\n" + json.dumps(
            {"translations": [{"id": 0, "translation": "Привет, %s!"}]},
            ensure_ascii=False,
        ) + "\n```"
        translator, client = self.make_translator(
            [
                fake_response(content=fenced),
                fake_response(content=json.dumps([{"id": 1, "translation": "Меч"}], ensure_ascii=False)),
            ]
        )
        results, errors = translator.translate_items(
            [item("msg", "Hello %s"), item("sword", "Sword")]
        )
        self.assertEqual(results, {0: "Привет, %s!", 1: "Меч"})
        self.assertEqual(errors, {})
        second_payload = user_payload(client.chat.calls[1])
        self.assertEqual([entry["id"] for entry in second_payload["items"]], [1])
        self.assertIn("отсутствует", second_payload["fix_these_problems"]["1"])

    def test_persistent_invalid_batch_falls_back_to_singletons(self) -> None:
        bad = lambda _kwargs: fake_response([{"id": 0, "translation": "Без плейсхолдера"}])
        translator, client = self.make_translator([bad] * 6, protocol_attempts=2)
        results, errors = translator.translate_items(
            [item("a", "Hello %s"), item("b", "Bye %s")]
        )
        self.assertEqual(results, {})
        self.assertEqual(set(errors), {0, 1})
        self.assertIn("плейсхолдер", errors[0])
        self.assertEqual(len(client.chat.calls), 6)

    def test_http_400_splits_batch(self) -> None:
        translator, client = self.make_translator(
            [
                FakeSdkError(400),
                fake_response([{"id": 0, "translation": "Привет, %s!"}]),
                fake_response([{"id": 0, "translation": "Меч"}]),
            ]
        )
        results, errors = translator.translate_items(
            [item("msg", "Hello %s"), item("sword", "Sword")]
        )
        self.assertEqual(results, {0: "Привет, %s!", 1: "Меч"})
        self.assertEqual(errors, {})
        self.assertEqual(len(client.chat.calls), 3)
        self.assertEqual(translator.usage["requests"], 2)

    def test_429_retry_honors_retry_after_and_401_is_fatal_without_leak(self) -> None:
        sleeps: list[float] = []
        client = FakeClient(
            [
                FakeSdkError(429, headers={"Retry-After": "0"}),
                fake_response([{"id": 0, "translation": "Меч"}]),
            ]
        )
        translator = mlp.MistralTranslator(
            client,
            "mistral-small-latest",
            "ru_ru",
            sdk_errors=(FakeSdkError,),
            sleep_fn=sleeps.append,
            api_key="SECRET-KEY-0123456789abcdef",
        )
        results, errors = translator.translate_items([item("sword", "Sword")])
        self.assertEqual(results, {0: "Меч"})
        self.assertEqual(errors, {})
        self.assertEqual(sleeps, [0.0])
        self.assertEqual(len(client.chat.calls), 2)

        with redirect_stderr(io.StringIO()):
            translator2, client2 = self.make_translator([FakeSdkError(401, headers={})])
            translator2._api_key = "SECRET-KEY-0123456789abcdef"
            with self.assertRaises(mlp.PackError) as ctx:
                translator2.translate_items([item("sword", "Sword")])
        self.assertIn("API-ключ", str(ctx.exception))
        self.assertNotIn("SECRET-KEY", str(ctx.exception))
        self.assertEqual(len(client2.chat.calls), 1)


class ScriptedTranslator:
    def __init__(self, script: list):
        self.script = list(script)
        self.calls: list[list[tuple[str, str, str]]] = []
        self.usage = {"requests": 1, "prompt_tokens": 10, "completion_tokens": 5}

    def translate_items(self, items: list[mlp.TranslationItem]):
        self.calls.append([(i.namespace, i.key, i.source) for i in items])
        action = self.script.pop(0)
        if isinstance(action, BaseException):
            raise action
        return action(items)


class TranslateFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_path = Path(self._tmp.name)
        self.translations = self.tmp_path / "t.json"
        data = {
            "alpha": {
                "done": {"source": "Done", "translation": "Готово"},
                "msg": {"source": "Hello %s", "translation": ""},
                "sword": {"source": "Sword", "translation": ""},
            },
            "beta": {
                "shield": {"source": "Shield", "translation": ""},
                "empty_source": {"source": " ", "translation": ""},
            },
        }
        self.translations.write_text(mlp.dump_translations(data), encoding="utf-8")

    def test_translate_file_saves_after_each_batch_and_reports(self) -> None:
        scripted = ScriptedTranslator(
            [
                lambda batch: ({0: "Привет, %s!", 1: "Меч"}, {}),
                lambda batch: ({0: "Щит"}, {}),
            ]
        )
        factory_args: dict = {}

        def factory(**kwargs):
            factory_args.update(kwargs)
            return scripted

        logs: list[str] = []
        key = "test-key-0123456789abcdefghij"
        stats = mlp.translate_file(
            self.translations,
            batch_size=2,
            key_loader=lambda: (key, "тестовый источник"),
            translator_factory=factory,
            sleep_fn=lambda _d: None,
            log=logs.append,
        )
        self.assertEqual(stats.pending_total, 3)
        self.assertEqual(stats.selected, 3)
        self.assertEqual(stats.translated, 3)
        self.assertEqual(stats.failed, [])
        self.assertEqual(factory_args["api_key"], key)
        self.assertEqual(factory_args["model"], mlp.DEFAULT_MODEL)
        self.assertEqual(factory_args["target_lang"], "ru_ru")
        self.assertEqual(
            scripted.calls,
            [
                [("alpha", "msg", "Hello %s"), ("alpha", "sword", "Sword")],
                [("beta", "shield", "Shield")],
            ],
        )
        loaded = mlp.load_translations(self.translations)
        self.assertEqual(loaded["alpha"]["done"]["translation"], "Готово")
        self.assertEqual(loaded["alpha"]["msg"]["translation"], "Привет, %s!")
        self.assertEqual(loaded["alpha"]["sword"]["translation"], "Меч")
        self.assertEqual(loaded["beta"]["shield"]["translation"], "Щит")
        self.assertEqual(loaded["beta"]["empty_source"]["translation"], "")
        joined = "\n".join(logs)
        self.assertIn("тестовый источник", joined)
        self.assertNotIn(key, joined)
        self.assertNotIn(key, self.translations.read_text(encoding="utf-8"))

    def test_limit_dry_run_and_no_pending(self) -> None:
        data = mlp.load_translations(self.translations)
        total, selected = mlp.collect_pending_translations(data, limit=2)
        self.assertEqual(total, 3)
        self.assertEqual(len(selected), 2)

        def forbidden_key_loader():
            raise AssertionError("dry-run must not access the key")

        logs: list[str] = []
        stats = mlp.translate_file(
            self.translations,
            limit=2,
            dry_run=True,
            key_loader=forbidden_key_loader,
            translator_factory=lambda **_: self.fail("dry-run must not create translator"),
            log=logs.append,
        )
        self.assertTrue(stats.dry_run)
        self.assertEqual(stats.pending_total, 3)
        self.assertEqual(stats.selected, 2)
        self.assertEqual(stats.translated, 0)
        self.assertTrue(any("Dry-run" in line for line in logs))
        self.assertEqual(
            mlp.load_translations(self.translations)["alpha"]["msg"]["translation"], ""
        )

        data = mlp.load_translations(self.translations)
        for entries in data.values():
            for entry in entries.values():
                entry["translation"] = "x"
        self.translations.write_text(mlp.dump_translations(data), encoding="utf-8")
        stats = mlp.translate_file(
            self.translations,
            key_loader=forbidden_key_loader,
            translator_factory=lambda **_: self.fail("nothing to translate"),
            log=logs.append,
        )
        self.assertEqual(stats.selected, 0)

    def test_fatal_error_keeps_previous_batches_saved(self) -> None:
        scripted = ScriptedTranslator(
            [
                lambda batch: ({0: "Привет, %s!"}, {}),
                mlp.PackError("API временно недоступен"),
            ]
        )
        with self.assertRaises(mlp.PackError) as ctx:
            mlp.translate_file(
                self.translations,
                batch_size=2,
                key_loader=lambda: ("k" * 32, "env"),
                translator_factory=lambda **_: scripted,
                sleep_fn=lambda _d: None,
                log=lambda _line: None,
            )
        self.assertIn("сохранены", str(ctx.exception))
        load = mlp.load_translations(self.translations)
        self.assertEqual(load["alpha"]["msg"]["translation"], "Привет, %s!")
        self.assertEqual(load["alpha"]["sword"]["translation"], "")

    def test_plain_string_and_invalid_placeholders_are_not_auto_accepted(self) -> None:
        # Simple legacy string values are accepted by build/load.
        self.translations.write_text(
            json.dumps({"mod": {"k": "Готовый перевод"}}, ensure_ascii=False),
            encoding="utf-8",
        )
        data = mlp.load_translations(self.translations)
        self.assertEqual(
            data["mod"]["k"], {"source": "", "translation": "Готовый перевод"}
        )
        self.assertEqual(mlp.collect_pending_translations(data)[0], 0)

    def test_progress_cancel_and_failure_callbacks(self) -> None:
        stop = False
        progress: list[dict] = []
        warnings: list[str] = []
        logs: list[str] = []

        def second_batch(batch):
            nonlocal stop
            stop = True
            return {}, {0: "модель не смогла перевести"}

        scripted = ScriptedTranslator(
            [
                lambda batch: ({0: "Привет, %s!"}, {}),
                second_batch,
            ]
        )
        stats = mlp.translate_file(
            self.translations,
            batch_size=1,
            key_loader=lambda: ("k" * 32, "env"),
            translator_factory=lambda **_: scripted,
            sleep_fn=lambda _d: None,
            log=logs.append,
            warn=warnings.append,
            should_stop=lambda: stop,
            progress=progress.append,
        )
        self.assertTrue(stats.cancelled)
        self.assertEqual(stats.selected, 3)
        self.assertEqual(stats.translated, 1)
        self.assertEqual(len(stats.failed), 1)
        self.assertEqual(stats.failed[0][0].key, "sword")
        self.assertEqual(len(scripted.calls), 2)
        self.assertEqual(len(progress), 2)
        self.assertEqual(progress[0]["batch"], 1)
        self.assertEqual(progress[0]["batches"], 3)
        self.assertEqual(progress[0]["translated_in_batch"], 1)
        self.assertEqual(progress[1]["failed_in_batch"], 1)
        self.assertEqual(progress[1]["translated_total"], 1)
        self.assertEqual(progress[1]["selected"], 3)
        self.assertIn("usage", progress[1])
        self.assertTrue(any("Остановлено" in line for line in logs))
        self.assertTrue(any("Не удалось перевести строк: 1" in line for line in warnings))
        self.assertTrue(any("alpha/sword" in line for line in warnings))
        loaded = mlp.load_translations(self.translations)
        self.assertEqual(loaded["alpha"]["msg"]["translation"], "Привет, %s!")
        self.assertEqual(loaded["alpha"]["sword"]["translation"], "")
        self.assertEqual(loaded["beta"]["shield"]["translation"], "")


class ConfiguredKeyLoaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.cfg = Path(self._tmp.name) / "cfg"
        patcher = patch.object(mlp, "app_config_dir", return_value=self.cfg)
        patcher.start()
        self.addCleanup(patcher.stop)
        env_patcher = patch.dict(os.environ, {}, clear=False)
        env_patcher.start()
        self.addCleanup(env_patcher.stop)
        os.environ.pop(mlp.MISTRAL_ENV_VAR, None)
        for name, value in (
            ("keyring_get_key", None),
            ("keyring_available", False),
            ("keyring_backend_name", None),
            ("keyring_delete_key", False),
        ):
            p = patch.object(mlp, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def test_resolution_order_and_no_terminal_prompt(self) -> None:
        env_key = "env-key-0123456789abcdefghij"
        ring_key = "ring-key-0123456789abcdefgh"
        with (
            patch.dict(os.environ, {mlp.MISTRAL_ENV_VAR: env_key}),
            patch.object(mlp, "_getpass", side_effect=AssertionError("no prompt")),
        ):
            key, source = mlp.acquire_api_key_configured()
        self.assertEqual(key, env_key)
        self.assertIn(mlp.MISTRAL_ENV_VAR, source)

        with (
            patch.object(mlp, "keyring_get_key", return_value=ring_key),
            patch.object(mlp, "_getpass", side_effect=AssertionError("no prompt")),
        ):
            key, source = mlp.acquire_api_key_configured()
        self.assertEqual(key, ring_key)
        self.assertIn("keyring", source)

        with patch.object(mlp, "_getpass", side_effect=AssertionError("no prompt")):
            with self.assertRaises(mlp.PackError) as ctx:
                mlp.acquire_api_key_configured()
        self.assertIn("не найден", str(ctx.exception).lower())

        secret = "vault-key-0123456789abcdefgh"
        password = "correct horse battery staple"
        mlp.store_api_key(secret, backend="vault", vault_password=password)
        with patch.object(mlp, "_getpass", side_effect=AssertionError("no prompt")):
            with self.assertRaises(mlp.VaultPasswordRequired):
                mlp.acquire_api_key_configured()
            with self.assertRaises(mlp.VaultPasswordError):
                mlp.acquire_api_key_configured("wrong password 123")
            key, source = mlp.acquire_api_key_configured(password)
        self.assertEqual(key, secret)
        self.assertIn("зашифрованное", source)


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
        patch.object(mlp, "app_config_dir", return_value=self.cfg).start()
        self.addCleanup(patch.stopall)
        env_patcher = patch.dict(os.environ, {}, clear=False)
        env_patcher.start()
        os.environ.pop(mlp.MISTRAL_ENV_VAR, None)
        for name, value in (
            ("keyring_get_key", None),
            ("keyring_available", False),
            ("keyring_backend_name", None),
            ("keyring_delete_key", False),
        ):
            patch.object(mlp, name, return_value=value).start()
        self.translations = self.tmp_path / "translations.json"
        self.translations.write_text(
            mlp.dump_translations(
                {
                    "alpha": {
                        "msg": {"source": "Hello %s", "translation": ""},
                        "sword": {"source": "Sword", "translation": ""},
                        "shield": {"source": "Shield", "translation": ""},
                        "gem": {"source": "Gem", "translation": ""},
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
        return gui.Backend(
            renderer_label="OpenGL",
            renderer_choice="auto",
            actual_renderer="opengl",
            settings=settings,
        )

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

    def test_settings_sanitize_and_renderer_resolution(self) -> None:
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
            }
        )
        self.assertEqual(cleaned["batchSize"], 100)
        self.assertEqual(cleaned["limit"], 0)
        self.assertEqual(cleaned["retries"], 1)
        self.assertEqual(cleaned["timeout"], 1.0)
        self.assertEqual(cleaned["watchInterval"], 60.0)
        self.assertEqual(cleaned["keyBackend"], "auto")
        self.assertEqual(cleaned["renderer"], "auto")
        self.assertNotIn("apiKey", cleaned)
        self.assertEqual(cleaned["lang"], mlp.DEFAULT_TARGET_LANG)
        self.assertEqual(cleaned["packName"], mlp.DEFAULT_PACK_NAME)

        saved = gui.save_settings({"modsDir": str(self.tmp_path / "mods")})
        loaded = gui.load_settings()
        self.assertEqual(loaded["modsDir"], str(self.tmp_path / "mods"))
        self.assertNotIn("apiKey", saved)
        raw = gui.settings_path().read_text(encoding="utf-8")
        self.assertNotIn("apiKey", raw)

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

    def test_extract_translate_build_flow(self) -> None:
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
        backend.extractFinished.connect(extracted.append)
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
        self.assertEqual(extracted[0]["totalKeys"], 2)
        self.assertFalse(backend.busy)
        stats = backend.stats(str(self.translations))
        self.assertTrue(stats["exists"])
        self.assertEqual(stats["total"], 2)
        self.assertEqual(stats["pending"], 2)

        # Dry-run must not ask for a key or call the API.
        dry: list[dict] = []
        backend.translationFinished.connect(dry.append)
        with patch.object(
            mlp, "acquire_api_key_configured", side_effect=AssertionError("no key")
        ):
            backend.startTranslate(
                {
                    "translationsPath": str(self.translations),
                    "lang": "ru_ru",
                    "model": mlp.DEFAULT_MODEL,
                    "batchSize": 20,
                    "dryRun": True,
                }
            )
            self.assertTrue(self.wait_for(lambda: bool(dry)))
        self.assertTrue(dry[0]["dryRun"])
        self.assertEqual(dry[0]["selected"], 2)
        self.assertEqual(dry[0]["translated"], 0)

        # Live translation with a scripted translator.
        live: list[dict] = []
        progress: list[dict] = []
        logs: list[tuple[str, str]] = []
        backend.translationFinished.connect(live.append)
        backend.translateProgress.connect(progress.append)
        backend.logLine.connect(lambda text, level: logs.append((text, level)))
        def translate_batch(batch):
            return (
                {
                    i: ("Привет, %s!" if item.key.endswith("msg") else "Рубин")
                    for i, item in enumerate(batch)
                },
                {},
            )

        scripted = ScriptedTranslator([translate_batch])
        captured_warn: list[object] = []

        def fake_create(api_key, model, lang, **kwargs):
            captured_warn.append(kwargs.get("warn"))
            return scripted

        with (
            patch.object(
                mlp,
                "acquire_api_key_configured",
                return_value=("fake-key-0123456789abcdef", "тестовый источник"),
            ),
            patch.object(mlp, "create_mistral_translator", side_effect=fake_create),
        ):
            backend.startTranslate(
                {
                    "translationsPath": str(self.translations),
                    "lang": "ru_ru",
                    "model": "mistral-small-latest",
                    "batchSize": 10,
                    "dryRun": False,
                }
            )
            self.assertTrue(self.wait_for(lambda: bool(live)))
        self.assertFalse(live[0]["cancelled"])
        self.assertEqual(live[0]["selected"], 2)
        self.assertEqual(live[0]["translated"], 2)
        self.assertEqual(live[0]["failedCount"], 0)
        self.assertEqual(len(progress), 1)
        self.assertEqual(progress[0]["batch"], 1)
        self.assertEqual(progress[0]["translated_in_batch"], 2)
        self.assertTrue(callable(captured_warn[0]))
        loaded = mlp.load_translations(self.translations)
        self.assertEqual(loaded["alpha"]["item.alpha.msg"]["translation"], "Привет, %s!")
        self.assertEqual(loaded["alpha"]["item.alpha.ruby"]["translation"], "Рубин")
        self.assertNotIn("fake-key-0123456789abcdef", "\n".join(t for t, _ in logs))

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
        self.assertEqual(built[0]["translated"], 2)
        self.assertEqual(built[0]["namespaces"], 1)
        files = read_zip(Path(built[0]["outPath"]))
        self.assertIn("pack.mcmeta", files)
        self.assertIn("assets/alpha/lang/ru_ru.json", files)
        self.assertEqual(json.loads(files["assets/alpha/lang/ru_ru.json"])["item.alpha.ruby"], "Рубин")

    def test_cancel_stops_before_next_batch(self) -> None:
        backend = self.make_backend()
        finished: list[dict] = []
        backend.translationFinished.connect(finished.append)

        def first_batch(batch):
            backend.cancelTranslate()
            return {0: "Самоцвет"}, {}

        scripted = ScriptedTranslator([first_batch, lambda batch: ({0: "Не должно"}, {})])
        with (
            patch.object(
                mlp, "acquire_api_key_configured", return_value=("k" * 32, "env")
            ),
            patch.object(mlp, "create_mistral_translator", return_value=scripted),
        ):
            backend.startTranslate(
                {
                    "translationsPath": str(self.translations),
                    "lang": "ru_ru",
                    "batchSize": 1,
                    "dryRun": False,
                }
            )
            self.assertTrue(self.wait_for(lambda: bool(finished)))
        self.assertTrue(finished[0]["cancelled"])
        self.assertEqual(finished[0]["translated"], 1)
        self.assertEqual(len(scripted.calls), 1)
        loaded = mlp.load_translations(self.translations)
        self.assertEqual(loaded["alpha"]["gem"]["translation"], "Самоцвет")
        self.assertEqual(loaded["alpha"]["msg"]["translation"], "")

    def test_key_vault_flow_and_vault_password_signal(self) -> None:
        backend = self.make_backend()
        results: list[tuple[bool, str]] = []
        backend.keyActionFinished.connect(lambda ok, msg: results.append((ok, msg)))
        secret = "vault-secret-0123456789abcdef"
        password = "correct horse battery staple"
        backend.saveKey(
            {
                "apiKey": secret,
                "backend": "vault",
                "verify": False,
                "vaultPassword": password,
                "vaultPassword2": password,
            }
        )
        self.assertTrue(self.wait_for(lambda: len(results) >= 1))
        self.assertTrue(results[0][0], results[0][1])
        vault_file = mlp.vault_path()
        self.assertTrue(vault_file.is_file())
        self.assertNotIn(secret.encode(), vault_file.read_bytes())
        self.assertNotIn(password.encode(), vault_file.read_bytes())
        self.assertEqual(backend.keyStatus()["activeSource"], "vault")
        backend.saveSettings(backend.getSettings())
        raw_settings = gui.settings_path().read_text(encoding="utf-8")
        self.assertNotIn(secret, raw_settings)
        self.assertNotIn(password, raw_settings)

        # Master password mismatch is rejected before any work starts.
        backend.saveKey(
            {
                "apiKey": secret,
                "backend": "vault",
                "verify": False,
                "vaultPassword": password,
                "vaultPassword2": password + "x",
            }
        )
        self.assertTrue(self.wait_for(lambda: len(results) >= 2))
        self.assertFalse(results[1][0])
        self.assertIn("не совпадают", results[1][1])

        # Checking the stored key without a password asks the UI for it.
        vault_required: list[tuple[str, str]] = []
        backend.vaultPasswordRequired.connect(
            lambda purpose, msg: vault_required.append((purpose, msg))
        )
        backend.checkStoredKey("")
        self.assertTrue(self.wait_for(lambda: bool(vault_required)))
        self.assertEqual(vault_required[0][0], "key_check")

        # Wrong password also asks again, with a clear error.
        backend.checkStoredKey("wrong password 123")
        self.assertTrue(self.wait_for(lambda: len(vault_required) >= 2))
        self.assertIn("Неверный", vault_required[1][1])

        # Correct password resolves the key and verifies it without leaking it.
        checked: list[str] = []
        with patch.object(
            mlp,
            "verify_mistral_key",
            side_effect=lambda key: checked.append(key),
        ):
            backend.checkStoredKey(password)
            self.assertTrue(self.wait_for(lambda: len(results) >= 3))
        self.assertTrue(results[2][0], results[2][1])
        self.assertEqual(checked, [secret])
        self.assertNotIn(secret, results[2][1])

        backend.deleteKeys()
        self.assertTrue(self.wait_for(lambda: len(results) >= 4))
        self.assertTrue(results[3][0], results[3][1])
        self.assertFalse(vault_file.exists())

    def test_watch_rebuilds_on_change_and_stops(self) -> None:
        data = mlp.load_translations(self.translations)
        data["alpha"]["gem"]["translation"] = "Самоцвет"
        mlp.atomic_write_text(self.translations, mlp.dump_translations(data))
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
        backend.buildFinished.connect(builds.append)
        backend.watchStateChanged.connect(lambda en, msg: states.append((en, msg)))
        backend.setWatch(True, opts)
        self.assertTrue(self.wait_for(lambda: len(builds) >= 1))
        self.assertEqual(builds[0]["source"], "watch")
        self.assertEqual(builds[0]["translated"], 1)
        self.assertTrue(Path(builds[0]["outPath"]).is_file())

        data = mlp.load_translations(self.translations)
        data["alpha"]["msg"]["translation"] = "Привет, %s!"
        mlp.atomic_write_text(self.translations, mlp.dump_translations(data))
        self.assertTrue(self.wait_for(lambda: len(builds) >= 2))
        self.assertEqual(builds[-1]["translated"], 2)

        backend.setWatch(False, opts)
        self.assertFalse(states[-1][0])
        self._app.processEvents()

    def test_unknown_base_exceptions_do_not_leak_key(self) -> None:
        backend = self.make_backend()
        errors: list[tuple[str, str]] = []
        backend.operationFailed.connect(lambda kind, msg: errors.append((kind, msg)))
        secret = "leak-me-key-0123456789abcdef"
        with (
            patch.object(
                mlp, "acquire_api_key_configured", return_value=(secret, "env")
            ),
            patch.object(
                mlp,
                "translate_file",
                side_effect=RuntimeError(f"boom with {secret} inside"),
            ),
        ):
            backend.startTranslate(
                {
                    "translationsPath": str(self.translations),
                    "dryRun": False,
                    "batchSize": 10,
                }
            )
            self.assertTrue(self.wait_for(lambda: bool(errors)))
        self.assertEqual(errors[0][0], "translate")
        self.assertIn("boom", errors[0][1])
        self.assertNotIn(secret, errors[0][1])


@unittest.skipUnless(
    gui is not None and os.environ.get("DISPLAY") and sys.platform.startswith("linux"),
    "нужен Linux/X11-дисплей и PySide6",
)
class GuiSmokeTests(unittest.TestCase):
    def run_gui_smoke(self, renderer: str) -> str:
        with TemporaryDirectory() as tmp:
            env = dict(os.environ)
            env.update(
                {
                    "QT_QPA_PLATFORM": "xcb",
                    "XDG_CONFIG_HOME": tmp,
                    "MC_LANG_PACK_SMOKE_EXIT_MS": "900",
                    "MC_LANG_PACK_DEBUG": "1",
                }
            )
            proc = subprocess.run(
                [sys.executable, str(ROOT / "mc_lang_pack.py"), "gui", "--renderer", renderer],
                cwd=str(ROOT),
                env=env,
                capture_output=True,
                text=True,
                timeout=25,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertNotIn("TypeError", proc.stderr)
            self.assertNotIn("ReferenceError", proc.stderr)
            self.assertNotIn("Error:", proc.stderr)
            return proc.stderr

    def test_opengl_window_smoke(self) -> None:
        self.run_gui_smoke("opengl")

    def test_vulkan_window_smoke(self) -> None:
        if not gui.detect_vulkan_available():
            self.skipTest("Vulkan недоступен")
        self.run_gui_smoke("vulkan")


if __name__ == "__main__":
    unittest.main()
