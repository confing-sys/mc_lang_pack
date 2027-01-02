#!/usr/bin/env python3
"""Smoke-test a frozen mc-lang-pack executable.

Checks CLI extract/build by their on-disk results (a windowed Windows build
has no console streams) and verifies that the GUI starts and exits cleanly.

Usage: python packaging/test_frozen.py path/to/mc-lang-pack[.exe]
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


def run_frozen(exe: Path, args: list[str], *, env: dict[str, str] | None = None,
               timeout: float = 90.0) -> None:
    full_env = dict(os.environ)
    if env:
        full_env.update(env)
    proc = subprocess.run(
        [str(exe), *args],
        env=full_env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise SystemExit(
            f"FAILED: {exe} {' '.join(args)} -> rc={proc.returncode}\n"
            f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        )


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    exe = Path(sys.argv[1]).resolve()
    if not exe.is_file():
        raise SystemExit(f"Executable not found: {exe}")

    # Bundled editor resources must be present next to the executable.
    resource_roots = [exe.parent, exe.parent / "_internal"]
    if not any((root / "monaco" / "index.html").is_file() for root in resource_roots):
        raise SystemExit(f"Monaco assets are missing from the bundle: {exe.parent}")

    with tempfile.TemporaryDirectory(prefix="mc_lang_pack_frozen_") as tmp_name:
        tmp = Path(tmp_name)

        # 1. CLI version: a windowed build prints nothing but must exit 0.
        run_frozen(exe, ["--version"])

        # 2. extract from a synthetic mod jar.
        mods = tmp / "mods"
        mods.mkdir()
        jar = mods / "alpha.jar"
        with zipfile.ZipFile(jar, "w") as archive:
            archive.writestr(
                "assets/alpha/lang/en_us.json",
                json.dumps(
                    {
                        "item.alpha.ruby": "Ruby",
                        "item.alpha.msg": "Hello %s",
                    }
                ),
            )
        translations = tmp / "translations.json"
        run_frozen(
            exe,
            ["extract", "--mods", str(mods), "--out", str(translations)],
        )
        data = json.loads(translations.read_text(encoding="utf-8"))
        if "item.alpha.ruby" not in data.get("alpha", {}):
            raise SystemExit(f"extract produced unexpected data: {data}")

        # 2b. compact format round-trip (compact text -> JSON translation).
        compact = tmp / "pending.compact.txt"
        run_frozen(
            exe,
            [
                "to-compact", "--translations", str(translations),
                "--pending-only", "--out", str(compact),
            ],
        )
        compact_text = compact.read_text(encoding="utf-8")
        expected_line = 'item.alpha.ruby | "Ruby" | ""'
        if expected_line not in compact_text:
            raise SystemExit(
                f"to-compact produced unexpected text: {compact_text!r}"
            )
        answer = tmp / "answer.compact.txt"
        answer.write_text(
            compact_text.replace(
                expected_line, 'item.alpha.ruby | "Ruby" | "Рубин"'
            ),
            encoding="utf-8",
        )
        run_frozen(
            exe,
            [
                "from-compact", "--in", str(answer),
                "--translations", str(translations),
            ],
        )
        data = json.loads(translations.read_text(encoding="utf-8"))
        if data["alpha"]["item.alpha.ruby"]["translation"] != "Рубин":
            raise SystemExit(f"from-compact did not update translation: {data}")
        if data["alpha"]["item.alpha.msg"]["translation"] != "":
            raise SystemExit(f"from-compact filled an unexpected key: {data}")

        # 3. fill in translations and build a resource pack.
        data["alpha"]["item.alpha.ruby"]["translation"] = "Рубин"
        data["alpha"]["item.alpha.msg"]["translation"] = "Привет, %s!"
        translations.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        out_zip = tmp / "pack.zip"
        run_frozen(
            exe,
            [
                "build",
                "--translations", str(translations),
                "--lang", "ru_ru",
                "--out", str(out_zip),
                "--mc-version", "1.21.1",
            ],
        )
        with zipfile.ZipFile(out_zip) as archive:
            names = set(archive.namelist())
            if "pack.mcmeta" not in names:
                raise SystemExit(f"pack.mcmeta missing from {sorted(names)}")
            lang_name = "assets/alpha/lang/ru_ru.json"
            if lang_name not in names:
                raise SystemExit(f"{lang_name} missing from {sorted(names)}")
            translated = json.loads(archive.read(lang_name).decode("utf-8"))
            if translated.get("item.alpha.ruby") != "Рубин":
                raise SystemExit(f"unexpected translation: {translated}")

        # 4. GUI startup with automatic exit. Offscreen + software backend works on
        # headless CI runners and still exercises QML/WebEngine/Monaco loading.
        smoke_report = tmp / "gui_smoke.json"
        run_frozen(
            exe,
            ["gui", "--renderer", "opengl"],
            env={
                "QT_QPA_PLATFORM": "offscreen",
                "QT_QUICK_BACKEND": "software",
                "MC_LANG_PACK_SMOKE_EXIT_MS": "6000",
                "MC_LANG_PACK_SMOKE_REPORT": str(smoke_report),
            },
            timeout=45.0,
        )
        try:
            report = json.loads(smoke_report.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SystemExit(f"GUI smoke report missing: {exc}") from exc
        if not report.get("editorReady"):
            raise SystemExit(f"Monaco editor did not become ready: {report}")

    print(f"OK: frozen executable passed CLI and GUI smoke tests: {exe}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
