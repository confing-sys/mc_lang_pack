import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import QtWebEngine
import QtWebChannel
import "components"
import "components/Theme.js" as Theme

ApplicationWindow {
    id: root
    objectName: "mainWindow"
    width: 1360
    height: 880
    minimumWidth: 1060
    minimumHeight: 720
    visible: true
    title: "mc_lang_pack — редактор переводов модов Minecraft"
    color: Theme.bg

    // ------------------------------------------------------------------
    // Settings-backed state
    // ------------------------------------------------------------------
    property string modsDir: ""
    property string translationsPath: ""
    property string sourceLang: "en_us"
    property bool prune: false
    property bool skipTranslated: true
    property string lang: "ru_ru"
    property string mcVersion: "1.21.1"
    property string packFormat: ""
    property string outZip: ""
    property string copyTo: ""
    property string packName: "Mods Translation"
    property string description: ""
    property bool strict: false
    property real watchInterval: 1.0
    property string rendererSetting: "auto"

    // ------------------------------------------------------------------
    // UI state
    // ------------------------------------------------------------------
    property string page: "editor"
    property bool logCollapsed: false
    property bool watchEnabled: false
    property string watchMessage: "Автосборка выключена"
    property string toastMessage: ""
    property string toastLevel: "info"
    property var settingsSnapshot: ({})
    property bool closeConfirmed: false

    // Monaco editor state (live, reported from the web page)
    property bool editorReady: false
    property bool editorDirty: false
    property bool editorValid: false
    property int editorTotal: 0
    property int editorTranslated: 0
    property int editorPending: 0
    property int editorNamespaces: 0
    property string editorError: ""
    property string editorLoadError: ""
    property int editorLine: 1
    property int editorColumn: 1
    property bool saveInFlight: false

    // Compact format for neural networks (editor mode)
    property string editorMode: "json"   // "json" | "compact"
    property string compactBaseJson: ""
    property int compactEntries: 0

    property var statsData: ({
        exists: false, path: "", total: 0, translated: 0, pending: 0,
        namespaces: 0, progress: 0.0, error: ""
    })
    property var lastExtract: ({ present: false })
    property var lastBuild: ({
        present: false, source: "main", outPath: "", copiedTo: "", lang: "",
        namespaces: 0, translated: 0, skipped: 0, warnings: [],
        warningCount: 0, packLabel: "", packFormat: ""
    })

    readonly property int liveTotal: editorReady && editorValid ? editorTotal : (statsData.exists ? statsData.total : 0)
    readonly property int liveTranslated: editorReady && editorValid ? editorTranslated : (statsData.exists ? statsData.translated : 0)
    readonly property int livePending: editorReady && editorValid ? editorPending : (statsData.exists ? statsData.pending : 0)
    readonly property int liveNamespaces: editorReady && editorValid ? editorNamespaces : (statsData.exists ? statsData.namespaces : 0)
    readonly property real liveProgress: liveTotal > 0 ? liveTranslated / liveTotal : 0.0

    readonly property var langCodes: [
        "ru_ru", "uk_ua", "be_by", "kk_kz", "en_us", "de_de",
        "fr_fr", "es_es", "it_it", "pt_br", "pl_pl", "tr_tr",
        "zh_cn", "ja_jp", "ko_kr"
    ]
    readonly property var langLabels: [
        "Русский (ru_ru)", "Українська (uk_ua)", "Беларуская (be_by)",
        "Қазақша (kk_kz)", "English (en_us)", "Deutsch (de_de)",
        "Français (fr_fr)", "Español (es_es)", "Italiano (it_it)",
        "Português (pt_br)", "Polski (pl_pl)", "Türkçe (tr_tr)",
        "简体中文 (zh_cn)", "日本語 (ja_jp)", "한국어 (ko_kr)"
    ]
    readonly property var mcVersions: [
        "1.20.1", "1.20.4", "1.21.1", "1.21.4", "1.21.5",
        "1.21.6", "1.21.8", "1.21.9", "1.21.11",
        "26.1.2", "26.2", "26.3", "26.4.1"
    ]
    readonly property var sourceLangs: ["en_us", "en_en", "en_gb"]
    readonly property var rendererCodes: ["auto", "vulkan", "opengl"]
    readonly property var rendererLabels: [
        "Авто (Vulkan → OpenGL)", "Vulkan", "OpenGL"
    ]

    // ------------------------------------------------------------------
    // Helpers
    // ------------------------------------------------------------------
    function applySettings(s) {
        root.modsDir = s.modsDir || ""
        root.translationsPath = s.translationsPath || ""
        root.sourceLang = s.sourceLang || "en_us"
        root.prune = !!s.prune
        root.skipTranslated = s.skipTranslated === undefined ? true : !!s.skipTranslated
        root.lang = s.lang || "ru_ru"
        root.mcVersion = s.mcVersion === undefined ? "1.21.1" : s.mcVersion
        root.packFormat = s.packFormat || ""
        root.outZip = s.outZip || ""
        root.copyTo = s.copyTo || ""
        root.packName = s.packName || "Mods Translation"
        root.description = s.description || ""
        root.strict = !!s.strict
        root.watchInterval = Number(s.watchInterval) || 1.0
        root.rendererSetting = s.renderer || "auto"

        modsField.text = root.modsDir
        translationsField.text = root.translationsPath
        sourceLangField.text = root.sourceLang
        pruneCheck.checked = root.prune
        skipTranslatedCheck.checked = root.skipTranslated
        langField.text = root.lang
        mcVersionField.text = root.mcVersion
        packFormatField.text = root.packFormat
        outZipField.text = root.outZip
        copyToField.text = root.copyTo
        packNameField.text = root.packName
        descField.text = root.description
        strictCheck.checked = root.strict
        watchIntervalField.text = String(root.watchInterval)
    }

    function collectSettings() {
        return {
            modsDir: root.modsDir,
            translationsPath: root.translationsPath,
            sourceLang: root.sourceLang,
            prune: root.prune,
            skipTranslated: root.skipTranslated,
            lang: root.lang,
            mcVersion: root.mcVersion,
            packFormat: root.packFormat,
            outZip: root.outZip,
            copyTo: root.copyTo,
            packName: root.packName,
            description: root.description,
            strict: root.strict,
            watchInterval: root.watchInterval,
            renderer: root.rendererSetting
        }
    }

    function saveSettingsNow() {
        saveTimer.stop()
        root.settingsSnapshot = backend.saveSettings(root.collectSettings())
    }

    function scheduleSave() {
        saveTimer.restart()
    }

    function refreshStats() {
        root.statsData = backend.stats(root.translationsPath)
    }

    function scheduleStatsRefresh() {
        statsTimer.restart()
    }

    function busyLabel() {
        if (backend.busyKind === "extract") return "извлечение строк из модов"
        if (backend.busyKind === "build") return "сборка ресурспака"
        return "выполняется"
    }

    function pageTitle() {
        if (root.page === "extract") return "Извлечение строк"
        if (root.page === "build") return "Сборка и автосборка"
        return "Редактор переводов"
    }

    function pageSubtitle() {
        if (root.page === "extract") return "Собери английские строки из .jar-модов в один JSON — переводы сохраняются при повторном извлечении"
        if (root.page === "build") return "Готовый ресурспак с ru_ru.json и pack.mcmeta; можно включить пересборку при каждом сохранении"
        return "Редактируй mod_translations.json в Monaco Editor — том же редакторе, что и в VS Code"
    }

    function logColor(level) {
        if (level === "error") return Theme.error
        if (level === "warn") return Theme.warning
        if (level === "success") return Theme.success
        if (level === "info") return Theme.text
        return Theme.muted
    }

    function showToast(text, level) {
        root.toastMessage = text
        root.toastLevel = level || "info"
        toastTimer.restart()
    }

    function fileName(path) {
        var p = String(path || "")
        var i = Math.max(p.lastIndexOf("/"), p.lastIndexOf("\\"))
        return i >= 0 ? p.slice(i + 1) : p
    }

    function collectBuildOpts() {
        return {
            translationsPath: root.translationsPath,
            lang: root.lang,
            outZip: root.outZip,
            copyTo: root.copyTo,
            packName: root.packName,
            description: root.description,
            mcVersion: root.mcVersion,
            packFormat: root.packFormat,
            strict: root.strict,
            watchInterval: root.watchInterval
        }
    }

    // ------------------------------------------------------------------
    // Editor <-> Python file access
    // ------------------------------------------------------------------
    function pushEditorDocument(path, text) {
        if (!root.editorReady) return
        root.editorMode = "json"
        root.compactBaseJson = ""
        root.compactEntries = 0
        var js = "if (window.mcEditor) { window.mcEditor.setDocument(" +
            JSON.stringify(String(path || "")) + ", " +
            JSON.stringify(String(text || "")) + "); }"
        editorView.runJavaScript(js)
    }

    function loadEditorFromDisk(force, quiet) {
        if (!root.editorReady) return
        if (root.editorDirty && !force) {
            root.showToast("В редакторе есть несохранённые изменения. Сначала сохрани их (Ctrl+S) или нажми «Сбросить».", "warn")
            return
        }
        var info = backend.readEditorFile(root.translationsPath)
        root.editorMode = "json"
        root.compactBaseJson = ""
        root.compactEntries = 0
        if (!info.ok) {
            root.editorLoadError = info.error || "Не удалось прочитать файл перевода"
            root.editorDirty = false
            root.editorValid = false
            root.editorTotal = 0
            root.editorTranslated = 0
            root.editorPending = 0
            root.editorNamespaces = 0
            root.editorError = root.editorLoadError
            root.pushEditorDocument(info.path || root.translationsPath, "")
            if (!quiet) root.showToast(root.editorLoadError, "warn")
            return
        }
        root.editorLoadError = ""
        root.pushEditorDocument(info.path, info.text)
        root.editorDirty = false
        Qt.callLater(function() { editorView.forceActiveFocus() })
        if (!quiet) root.showToast("Файл загружен с диска", "info")
    }

    function saveEditorText(text) {
        var res = backend.saveEditorFile(root.translationsPath, String(text || ""))
        if (!res.ok) {
            root.showToast(res.error || "Не удалось сохранить файл", "error")
            logModel.append({ text: "Ошибка сохранения: " + (res.error || "неизвестная ошибка"), level: "error" })
            Qt.callLater(function() { logList.positionViewAtEnd() })
            return false
        }
        root.editorDirty = false
        root.editorValid = true
        root.editorError = ""
        root.editorLoadError = ""
        root.editorTotal = res.total
        root.editorTranslated = res.translated
        root.editorPending = res.pending
        root.editorNamespaces = res.namespaces
        editorView.runJavaScript("if (window.mcEditor) window.mcEditor.markSaved();")
        root.refreshStats()
        root.showToast("Сохранено: " + res.translated + " из " + res.total + " строк переведено", "success")
        return true
    }

    function saveJsonEditor(callback) {
        if (root.saveInFlight) {
            if (callback) callback(false)
            return
        }
        root.saveInFlight = true
        editorView.runJavaScript("window.mcEditor ? window.mcEditor.getText() : ''", function(result) {
            root.saveInFlight = false
            var ok = root.saveEditorText(typeof result === "string" ? result : "")
            if (callback) callback(ok)
        })
    }

    function saveEditor(callback) {
        if (!root.editorReady) {
            root.showToast("Редактор ещё загружается…", "warn")
            if (callback) callback(false)
            return
        }
        if (root.editorMode === "compact") {
            if (root.saveInFlight) {
                if (callback) callback(false)
                return
            }
            root.saveInFlight = true
            root.applyCompactToJson(function(ok) {
                root.saveInFlight = false
                if (!ok) {
                    if (callback) callback(false)
                    return
                }
                root.saveJsonEditor(callback)
            })
            return
        }
        root.saveJsonEditor(callback)
    }

    function compactModeBlocksAction() {
        if (root.editorMode === "compact") {
            root.showToast("Сначала заверши компактный формат: на вкладке «Редактор» нажми «В JSON» или «Назад».", "warn")
            return true
        }
        return false
    }

    function enterCompactMode(pendingOnly) {
        if (!root.editorReady || root.editorLoadError.length > 0) {
            root.showToast("Редактор ещё не загрузил файл перевода.", "warn")
            return
        }
        if (!root.editorValid) {
            root.showToast("Сначала исправь ошибку JSON — компактный формат можно получить только из корректного файла.", "error")
            root.gotoFirstError()
            return
        }
        editorView.runJavaScript("window.mcEditor ? window.mcEditor.getText() : ''", function(jsonText) {
            var res = backend.compactFromJson(String(jsonText || ""), !!pendingOnly)
            if (!res.ok) {
                root.showToast("Не удалось создать компактный формат: " + (res.error || "неизвестная ошибка"), "error")
                return
            }
            if (res.entries <= 0) {
                root.showToast(pendingOnly
                    ? "Нет строк с пустым translation — все строки уже переведены."
                    : "В файле перевода нет строк для компактного формата.", "warn")
                return
            }
            root.compactBaseJson = String(jsonText || "")
            root.compactEntries = res.entries
            root.editorMode = "compact"
            var js = "if (window.mcEditor) { window.mcEditor.setCompactDocument(" +
                JSON.stringify(root.translationsPath) + ", " +
                JSON.stringify(String(res.text || "")) + "); }"
            editorView.runJavaScript(js)
            Qt.callLater(function() { editorView.forceActiveFocus() })
            logModel.append({
                text: "Компактный формат для нейросети: строк " + res.entries + (pendingOnly ? " (только непереведённые)." : " (все строки)."),
                level: "info"
            })
            Qt.callLater(function() { logList.positionViewAtEnd() })
            root.showToast(
                "Компактный формат готов: строк " + res.entries +
                ". Выдели всё (Ctrl+A) и скопируй (Ctrl+C) или нажми «Копировать всё».",
                "success"
            )
        })
    }

    function exitCompactMode() {
        if (root.editorMode !== "compact") return
        var base = root.compactBaseJson
        root.editorMode = "json"
        root.compactBaseJson = ""
        root.compactEntries = 0
        var js = "if (window.mcEditor) { window.mcEditor.setJsonDocument(" +
            JSON.stringify(root.translationsPath) + ", " +
            JSON.stringify(String(base || "")) + "); }"
        editorView.runJavaScript(js)
        Qt.callLater(function() { editorView.forceActiveFocus() })
        root.showToast("Компактный режим закрыт без изменений — вернулся JSON.", "info")
    }

    function applyCompactToJson(callback) {
        if (!root.editorReady) {
            if (callback) callback(false)
            return
        }
        if (root.editorMode !== "compact") {
            if (callback) callback(false)
            return
        }
        editorView.runJavaScript("window.mcEditor ? window.mcEditor.getText() : ''", function(compactText) {
            var res = backend.jsonFromCompact(root.compactBaseJson, String(compactText || ""), false)
            if (!res.ok) {
                root.showToast("Ошибка компактного формата: " + (res.error || "неизвестная ошибка"), "error")
                logModel.append({ text: "Ошибка компактного формата: " + (res.error || "неизвестная ошибка"), level: "error" })
                Qt.callLater(function() { logList.positionViewAtEnd() })
                if (callback) callback(false)
                return
            }
            root.editorMode = "json"
            root.compactBaseJson = ""
            root.compactEntries = 0
            var js = "if (window.mcEditor) { window.mcEditor.setJsonDocument(" +
                JSON.stringify(root.translationsPath) + ", " +
                JSON.stringify(String(res.text || "")) + "); }"
            editorView.runJavaScript(js)
            Qt.callLater(function() { editorView.forceActiveFocus() })
            var summary = "JSON сгенерирован из компактного формата: строк " + res.total +
                ", namespace " + res.namespaces +
                ", добавлено " + res.added +
                ", обновлено " + res.updated +
                ", без изменений " + res.unchanged +
                ", сохранено прежних переводов " + res.kept + "."
            logModel.append({ text: summary, level: "success" })
            Qt.callLater(function() { logList.positionViewAtEnd() })
            root.showToast(summary + " Проверь JSON и нажми «Сохранить» (Ctrl+S).", "success")
            if (callback) callback(true)
        })
    }

    function copyCompactAll() {
        if (!root.editorReady) return
        editorView.runJavaScript("window.mcEditor ? window.mcEditor.getText() : ''", function(result) {
            backend.copyToClipboard(String(result || ""))
            root.showToast("Компактный текст скопирован в буфер обмена.", "success")
        })
    }

    function pasteClipboardIntoEditor() {
        if (!root.editorReady) return
        var text = backend.clipboardText()
        if (!text || text.length === 0) {
            root.showToast("Буфер обмена пуст — сначала скопируй ответ нейросети.", "warn")
            return
        }
        var js = "if (window.mcEditor) window.mcEditor.pasteText(" + JSON.stringify(text) + ");"
        editorView.runJavaScript(js)
        editorView.forceActiveFocus()
        root.showToast("Вставлено из буфера обмена.", "info")
    }

    function nextUntranslated() {
        if (!root.editorReady) return
        if (root.editorLoadError.length > 0) {
            root.page = "extract"
            return
        }
        editorView.runJavaScript("window.mcEditor ? window.mcEditor.nextUntranslated() : 0")
    }

    function gotoFirstError() {
        if (!root.editorReady || root.editorValid) return
        editorView.runJavaScript("window.mcEditor ? window.mcEditor.gotoFirstMarker() : false")
    }

    function beginExtract() {
        root.saveSettingsNow()
        backend.extract({
            modsDir: root.modsDir,
            translationsPath: root.translationsPath,
            sourceLang: root.sourceLang,
            prune: root.prune,
            skipTranslated: root.skipTranslated,
            targetLang: root.lang
        })
    }

    function startExtract() {
        if (root.compactModeBlocksAction()) return
        if (root.editorReady && root.editorDirty) {
            root.saveEditor(function(ok) {
                if (!ok) {
                    root.showToast("Извлечение отменено: сначала сохрани или исправь изменения в редакторе.", "warn")
                    return
                }
                root.beginExtract()
            })
        } else if (root.editorReady && !root.editorValid && root.editorLoadError.length === 0) {
            root.showToast("Извлечение отменено: в файле перевода ошибка JSON. Исправь её или загрузи другой файл.", "error")
        } else {
            root.beginExtract()
        }
    }

    function startBuild() {
        if (root.compactModeBlocksAction()) return
        root.saveSettingsNow()
        if (root.editorReady && root.editorLoadError.length === 0 && !root.editorValid) {
            root.showToast("Сборка отменена: в JSON есть ошибка — " + root.editorError, "error")
            return
        }
        if (root.editorReady && root.editorDirty) {
            root.saveEditor(function(ok) {
                if (!ok) {
                    root.showToast("Сборка отменена: не удалось сохранить файл перевода.", "warn")
                    return
                }
                backend.build(root.collectBuildOpts())
            })
        } else {
            backend.build(root.collectBuildOpts())
        }
    }

    function requestWatchToggle(enabled) {
        if (enabled && root.compactModeBlocksAction()) {
            watchSwitch.checked = false
            root.watchEnabled = false
            return
        }
        root.saveSettingsNow()
        if (enabled && root.editorReady && root.editorDirty) {
            root.saveEditor(function(ok) {
                if (!ok) {
                    watchSwitch.checked = false
                    root.watchEnabled = false
                    root.showToast("Автосборка не включена: не удалось сохранить файл перевода.", "warn")
                    return
                }
                backend.setWatch(true, root.collectBuildOpts())
            })
        } else {
            backend.setWatch(enabled, root.collectBuildOpts())
        }
    }

    // ------------------------------------------------------------------
    // Timers
    // ------------------------------------------------------------------
    Timer { id: saveTimer; interval: 450; onTriggered: root.saveSettingsNow() }
    Timer { id: statsTimer; interval: 250; onTriggered: root.refreshStats() }
    Timer {
        id: toastTimer
        interval: 6500
        onTriggered: root.toastMessage = ""
    }
    Timer {
        interval: 1500
        running: true
        repeat: true
        onTriggered: {
            if (!root.editorDirty) root.refreshStats()
        }
    }

    // ------------------------------------------------------------------
    // Monaco / QWebChannel events
    // ------------------------------------------------------------------
    Connections {
        target: editorBridge

        function onWebReady() {
            root.editorReady = true
            logModel.append({ text: "Редактор Monaco загружен (автономно, без интернета).", level: "info" })
            root.loadEditorFromDisk(true, true)
            Qt.callLater(function() { editorView.forceActiveFocus() })
        }

        function onStateChanged(dirty, valid, total, translated, pending, namespaces, error) {
            root.editorDirty = dirty
            root.editorValid = valid
            root.editorTotal = total
            root.editorTranslated = translated
            root.editorPending = pending
            root.editorNamespaces = namespaces
            root.editorError = error || ""
            if (valid && root.editorLoadError.length === 0) {
                root.statsData = {
                    exists: true,
                    path: root.translationsPath,
                    total: total,
                    translated: translated,
                    pending: pending,
                    namespaces: namespaces,
                    progress: total > 0 ? translated / total : 0.0,
                    error: ""
                }
            }
        }

        function onCursorChanged(line, column) {
            root.editorLine = line
            root.editorColumn = column
        }

        function onSaveRequested(text) {
            if (root.editorMode === "compact") {
                root.saveEditor()
                return
            }
            if (root.saveInFlight) return
            root.saveInFlight = true
            root.saveEditorText(text)
            root.saveInFlight = false
        }

        function onInfoMessage(message) {
            root.showToast(message, "info")
        }

        function onErrorReported(message) {
            root.showToast(message, "error")
            logModel.append({ text: message, level: "error" })
            Qt.callLater(function() { logList.positionViewAtEnd() })
        }

        function onDocumentPushed(path, text) {
            root.pushEditorDocument(path, text)
        }
    }

    // ------------------------------------------------------------------
    // Backend events
    // ------------------------------------------------------------------
    Connections {
        target: backend

        function onLogLine(text, level) {
            logModel.append({ text: text, level: level })
            if (logModel.count > 600) {
                logModel.remove(0, logModel.count - 600)
            }
            Qt.callLater(function() { logList.positionViewAtEnd() })
        }

        function onStatsChanged() {
            root.refreshStats()
        }

        function onBusyChanged() {
            if (!backend.busy) root.refreshStats()
        }

        function onExtractFinished(result) {
            root.lastExtract = {
                present: true,
                jarsTotal: result.jarsTotal,
                jarsWithLang: result.jarsWithLang,
                totalKeys: result.totalKeys,
                newKeys: result.newKeys,
                preserved: result.preserved,
                skippedTranslated: result.skippedTranslated,
                removedTranslated: result.removedTranslated,
                keptTranslated: result.keptTranslated,
                targetLang: result.targetLang,
                obsoleteKept: result.obsoleteKept,
                removed: result.removed,
                errors: result.errors,
                conflicts: result.conflicts,
                changed: result.changed,
                outPath: result.outPath
            }
            root.refreshStats()
            root.page = "editor"
            root.loadEditorFromDisk(true, true)
            root.showToast(
                "Извлечение завершено: нужно перевести строк — " + result.totalKeys +
                ", новых — " + result.newKeys +
                (result.skippedTranslated > 0 ? ", готовых пропущено — " + result.skippedTranslated : ""),
                "success"
            )
        }

        function onBuildFinished(result) {
            root.lastBuild = {
                present: true,
                source: result.source,
                outPath: result.outPath,
                copiedTo: result.copiedTo,
                lang: result.lang,
                namespaces: result.namespaces,
                translated: result.translated,
                skipped: result.skipped,
                warnings: result.warnings || [],
                warningCount: result.warningCount,
                packLabel: result.packLabel,
                packFormat: result.packFormat
            }
        }

        function onOperationFailed(kind, message) {
            var prefix = "Ошибка: "
            if (kind === "extract") prefix = "Ошибка извлечения: "
            else if (kind === "build") prefix = "Ошибка сборки: "
            logModel.append({ text: prefix + message, level: "error" })
            Qt.callLater(function() { logList.positionViewAtEnd() })
            root.showToast(prefix + message, "error")
        }

        function onWatchStateChanged(enabled, message) {
            root.watchEnabled = enabled
            if (watchSwitch.checked !== enabled) watchSwitch.checked = enabled
            root.watchMessage = message
        }
    }

    // ------------------------------------------------------------------
    // Window lifecycle
    // ------------------------------------------------------------------
    Shortcut {
        sequences: [StandardKey.Save]
        onActivated: root.saveEditor()
    }

    onClosing: function(close) {
        if (root.editorDirty && !root.closeConfirmed) {
            close.accepted = false
            closeDialog.open()
            return
        }
        saveSettingsNow()
        if (root.watchEnabled) backend.setWatch(false, root.collectBuildOpts())
    }

    Component.onCompleted: {
        editorChannel.registerObject("editorBridge", editorBridge)
        root.applySettings(backend.getSettings())
        root.refreshStats()
        logModel.append({ text: "mc_lang_pack готов. Графический backend: " + backend.rendererLabel + " (Qt Quick), редактор: Monaco.", level: "info" })
        logModel.append({ text: "Порядок работы: 1) извлеки строки → 2) отредактируй и сохрани (Ctrl+S) → 3) собери ресурспак или включи watch.", level: "muted" })
    }

    // ------------------------------------------------------------------
    // File dialogs
    // ------------------------------------------------------------------
    FolderDialog {
        id: modsFolderDialog
        title: "Выберите папку с модами (.jar)"
        onAccepted: {
            var p = backend.urlToPath(selectedFolder)
            root.modsDir = p
            modsField.text = p
            root.saveSettingsNow()
        }
    }

    FileDialog {
        id: translationsFileDialog
        title: "Файл перевода JSON"
        nameFilters: ["JSON (*.json)", "Все файлы (*)"]
        onAccepted: {
            var p = backend.urlToPath(selectedFile)
            root.translationsPath = p
            translationsField.text = p
            root.saveSettingsNow()
            root.refreshStats()
            root.loadEditorFromDisk(true, true)
        }
    }

    FolderDialog {
        id: copyToFolderDialog
        title: "Папка resourcepacks (куда копировать готовый zip)"
        onAccepted: {
            var p = backend.urlToPath(selectedFolder)
            root.copyTo = p
            copyToField.text = p
            root.saveSettingsNow()
        }
    }

    FileDialog {
        id: outZipDialog
        title: "Сохранить ресурспак как…"
        fileMode: FileDialog.SaveFile
        nameFilters: ["ZIP (*.zip)"]
        onAccepted: {
            var p = backend.urlToPath(selectedFile)
            if (!p.toLowerCase().endsWith(".zip")) p += ".zip"
            root.outZip = p
            outZipField.text = p
            root.saveSettingsNow()
        }
    }

    // ------------------------------------------------------------------
    // Main layout
    // ------------------------------------------------------------------
    RowLayout {
        anchors.fill: parent
        spacing: 0

        // ============================== SIDEBAR ==============================
        Rectangle {
            Layout.preferredWidth: 232
            Layout.fillHeight: true
            color: Theme.sidebar

            Rectangle {
                width: 1
                height: parent.height
                anchors.right: parent.right
                color: Theme.border
            }

            ColumnLayout {
                anchors.fill: parent
                anchors.leftMargin: 16
                anchors.rightMargin: 14
                anchors.topMargin: 20
                anchors.bottomMargin: 16
                spacing: 6

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    Rectangle {
                        width: 40
                        height: 40
                        radius: 11
                        color: Theme.accent
                        Text {
                            anchors.centerIn: parent
                            text: "A→Я"
                            color: "#ffffff"
                            font.pixelSize: 13
                            font.bold: true
                        }
                    }
                    ColumnLayout {
                        spacing: 0
                        Text { text: "mc_lang_pack"; color: Theme.text; font.pixelSize: 17; font.bold: true }
                        Text { text: "Minecraft · Monaco"; color: Theme.muted; font.pixelSize: 11 }
                    }
                    Item { Layout.fillWidth: true }
                }

                Item { Layout.preferredHeight: 14 }

                Text { text: "РАЗДЕЛЫ"; color: Theme.dim; font.pixelSize: 10; font.bold: true; leftPadding: 12 }

                NavButton {
                    Layout.fillWidth: true
                    text: "Редактор"
                    iconText: "✎"
                    active: root.page === "editor"
                    badge: root.livePending > 0 ? String(root.livePending) : ""
                    onClicked: root.page = "editor"
                }
                NavButton {
                    Layout.fillWidth: true
                    text: "Извлечение"
                    iconText: "⇩"
                    active: root.page === "extract"
                    badge: backend.busyKind === "extract" ? "…" : ""
                    onClicked: root.page = "extract"
                }
                NavButton {
                    Layout.fillWidth: true
                    text: "Сборка и watch"
                    iconText: "▣"
                    active: root.page === "build"
                    badge: root.watchEnabled ? "ON" : ""
                    onClicked: root.page = "build"
                }

                Item { Layout.fillHeight: true }

                // Graphics selector
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: rendererColumn.implicitHeight + 22
                    radius: 11
                    color: Theme.panel
                    border.width: 1
                    border.color: Theme.border

                    ColumnLayout {
                        id: rendererColumn
                        anchors.fill: parent
                        anchors.margins: 11
                        spacing: 7
                        RowLayout {
                            Layout.fillWidth: true
                            Text { text: "ГРАФИКА"; color: Theme.dim; font.pixelSize: 10; font.bold: true }
                            Item { Layout.fillWidth: true }
                            Rectangle {
                                width: 9; height: 9; radius: 5
                                color: backend.actualRenderer === "vulkan" ? "#ff7a45" : Theme.success
                                Layout.alignment: Qt.AlignVCenter
                            }
                            Text {
                                text: backend.rendererLabel
                                color: Theme.text
                                font.pixelSize: 11
                                font.bold: true
                            }
                        }
                        PresetCombo {
                            objectName: "rendererCombo"
                            Layout.fillWidth: true
                            implicitWidth: 180
                            implicitHeight: 34
                            font.pixelSize: 11
                            codes: root.rendererCodes
                            labels: root.rendererLabels
                            value: root.rendererSetting
                            onPicked: function(code) {
                                root.rendererSetting = code
                                root.scheduleSave()
                            }
                        }
                        Text {
                            visible: root.rendererSetting !== backend.rendererChoice
                            Layout.fillWidth: true
                            text: "Выбор применится после перезапуска окна"
                            color: Theme.warning
                            font.pixelSize: 10
                            wrapMode: Text.Wrap
                        }
                        Text {
                            Layout.fillWidth: true
                            text: "Qt Quick / " + backend.rendererLabel + " + WebEngine"
                            color: Theme.dim
                            font.pixelSize: 10
                            elide: Text.ElideRight
                        }
                    }
                }

                Text {
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignHCenter
                    text: "v" + backend.appVersion + " · Qt + Monaco Editor"
                    color: Theme.dim
                    font.pixelSize: 10
                }
            }
        }

        // ============================== RIGHT SIDE ==============================
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.leftMargin: 22
            Layout.rightMargin: 22
            Layout.topMargin: 18
            Layout.bottomMargin: 16
            spacing: 12

            // Header
            RowLayout {
                Layout.fillWidth: true
                spacing: 12

                ColumnLayout {
                    spacing: 2
                    Text {
                        text: root.pageTitle()
                        color: Theme.text
                        font.pixelSize: 24
                        font.bold: true
                    }
                    Text {
                        text: root.pageSubtitle()
                        color: Theme.muted
                        font.pixelSize: 12
                        elide: Text.ElideRight
                        Layout.maximumWidth: 720
                    }
                }
                Item { Layout.fillWidth: true }

                // Pending badge
                Rectangle {
                    implicitHeight: 34
                    implicitWidth: pendingRow.implicitWidth + 24
                    radius: 17
                    color: Theme.panel
                    border.width: 1
                    border.color: Theme.border

                    Row {
                        id: pendingRow
                        anchors.centerIn: parent
                        spacing: 7
                        Text {
                            text: "Ждут перевода:"
                            color: Theme.muted
                            font.pixelSize: 12
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Text {
                            text: root.liveTotal > 0 ? String(root.livePending) : "—"
                            color: root.livePending > 0 ? Theme.warning : Theme.success
                            font.pixelSize: 13
                            font.bold: true
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }
                }

                // Renderer badge
                Rectangle {
                    implicitHeight: 34
                    implicitWidth: rendererBadge.implicitWidth + 24
                    radius: 17
                    color: Theme.panel
                    border.width: 1
                    border.color: Theme.border
                    Row {
                        id: rendererBadge
                        anchors.centerIn: parent
                        spacing: 6
                        Rectangle {
                            width: 8; height: 8; radius: 4
                            color: backend.actualRenderer === "vulkan" ? Theme.accent : Theme.success
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Text {
                            text: "Графика: " + backend.rendererLabel
                            color: Theme.text
                            font.pixelSize: 12
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }
                }
            }

            // Pages
            StackLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                currentIndex: root.page === "editor" ? 0 : (root.page === "extract" ? 1 : 2)

                // ============================ EDITOR PAGE ============================
                ColumnLayout {
                    spacing: 10

                    // Editor toolbar
                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 54
                        radius: 12
                        color: Theme.panel
                        border.width: 1
                        border.color: Theme.border

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 14
                            anchors.rightMargin: 12
                            spacing: 9

                            Rectangle {
                                width: 30; height: 30; radius: 8
                                color: Theme.panel2
                                Text {
                                    anchors.centerIn: parent
                                    text: "{ }"
                                    color: Theme.accent
                                    font.pixelSize: 11
                                    font.bold: true
                                }
                            }

                            ColumnLayout {
                                spacing: 0
                                Layout.fillWidth: true
                                Layout.minimumWidth: 120
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 7
                                    Text {
                                        text: root.fileName(root.translationsPath)
                                        color: Theme.text
                                        font.pixelSize: 13
                                        font.bold: true
                                        elide: Text.ElideRight
                                        Layout.maximumWidth: 240
                                    }
                                    Rectangle {
                                        visible: root.editorDirty
                                        width: 7; height: 7; radius: 4
                                        color: Theme.warning
                                        Layout.alignment: Qt.AlignVCenter
                                    }
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: root.translationsPath
                                    color: Theme.dim
                                    font.pixelSize: 10
                                    elide: Text.ElideMiddle
                                }
                            }

                            // Status pill (click jumps to first JSON error)
                            Rectangle {
                                implicitHeight: 28
                                implicitWidth: statusText.implicitWidth + 26
                                radius: 14
                                color: !root.editorReady
                                    ? Theme.panel2
                                    : root.editorMode === "compact"
                                        ? (root.editorDirty ? Theme.warningSoft : Theme.infoSoft)
                                        : (!root.editorValid)
                                            ? Theme.errorSoft
                                            : (root.editorDirty ? Theme.warningSoft : Theme.successSoft)
                                border.width: 1
                                border.color: !root.editorReady
                                    ? Theme.border
                                    : root.editorMode === "compact"
                                        ? (root.editorDirty ? "#5e4d1f" : "#24466e")
                                        : (!root.editorValid)
                                            ? "#5b2b2f"
                                            : (root.editorDirty ? "#5e4d1f" : "#245b43")
                                Row {
                                    anchors.centerIn: parent
                                    spacing: 6
                                    Rectangle {
                                        width: 7; height: 7; radius: 4
                                        color: !root.editorReady
                                            ? Theme.muted
                                            : root.editorMode === "compact"
                                                ? (root.editorDirty ? Theme.warning : Theme.info)
                                                : (!root.editorValid)
                                                    ? Theme.error
                                                    : (root.editorDirty ? Theme.warning : Theme.success)
                                        anchors.verticalCenter: parent.verticalCenter
                                    }
                                    Text {
                                        id: statusText
                                        text: !root.editorReady
                                            ? "Загрузка Monaco…"
                                            : root.editorMode === "compact"
                                                ? (root.editorDirty ? "Компакт · есть изменения" : "Компактный формат")
                                                : root.editorLoadError.length > 0
                                                    ? "Файл не загружен"
                                                    : !root.editorValid
                                                        ? "Ошибка JSON"
                                                        : root.editorDirty
                                                            ? "Есть изменения"
                                                            : "Сохранено"
                                        color: !root.editorReady
                                            ? Theme.muted
                                            : root.editorMode === "compact"
                                                ? (root.editorDirty ? Theme.warning : Theme.info)
                                                : (!root.editorValid)
                                                    ? "#fca5a5"
                                                    : (root.editorDirty ? Theme.warning : Theme.success)
                                        font.pixelSize: 11
                                        font.bold: true
                                    }
                                }
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: root.editorReady && root.editorMode === "json" && !root.editorValid ? Qt.PointingHandCursor : Qt.ArrowCursor
                                    onClicked: {
                                        if (root.editorMode === "json") root.gotoFirstError()
                                    }
                                }
                            }

                            ActionButton {
                                visible: root.editorMode === "json"
                                text: "След. пустая"
                                iconText: "↓"
                                kind: "secondary"
                                compact: true
                                implicitWidth: 124
                                enabled: root.editorReady && root.editorLoadError.length === 0
                                onClicked: root.nextUntranslated()
                            }
                            ActionButton {
                                visible: root.editorMode === "json"
                                text: "С диска"
                                iconText: "↻"
                                kind: "ghost"
                                compact: true
                                implicitWidth: 92
                                enabled: root.editorReady && !root.editorDirty
                                onClicked: root.loadEditorFromDisk(true, false)
                            }
                            ActionButton {
                                visible: root.editorMode === "json"
                                text: "Сбросить"
                                kind: "ghost"
                                compact: true
                                implicitWidth: 92
                                enabled: root.editorReady && root.editorDirty
                                onClicked: root.loadEditorFromDisk(true, false)
                            }
                            ActionButton {
                                visible: root.editorMode === "json"
                                text: root.saveInFlight ? "Сохраняю…" : "Сохранить"
                                iconText: "✓"
                                kind: "primary"
                                compact: true
                                implicitWidth: 112
                                enabled: root.editorReady && root.editorDirty && !root.saveInFlight
                                onClicked: root.saveEditor()
                            }
                        }
                    }

                    // JSON live stats + progress
                    Rectangle {
                        visible: root.editorMode === "json"
                        Layout.fillWidth: true
                        implicitHeight: 42
                        radius: 10
                        color: Theme.panel
                        border.width: 1
                        border.color: Theme.border

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 14
                            anchors.rightMargin: 14
                            spacing: 12

                            Text {
                                text: "Строк"
                                color: Theme.muted
                                font.pixelSize: 11
                            }
                            Text {
                                text: root.editorLoadError.length > 0 ? "—" : String(root.liveTotal)
                                color: Theme.text
                                font.pixelSize: 12
                                font.bold: true
                            }
                            Rectangle { width: 1; height: 16; color: Theme.border }

                            Text { text: "Переведено"; color: Theme.muted; font.pixelSize: 11 }
                            Text {
                                text: root.editorLoadError.length > 0 ? "—" : (String(root.liveTranslated) + " (" + Math.round(root.liveProgress * 100) + "%)")
                                color: Theme.success
                                font.pixelSize: 12
                                font.bold: true
                            }
                            Rectangle { width: 1; height: 16; color: Theme.border }

                            Text { text: "Осталось"; color: Theme.muted; font.pixelSize: 11 }
                            Text {
                                text: root.editorLoadError.length > 0 ? "—" : String(root.livePending)
                                color: root.livePending > 0 ? Theme.warning : Theme.success
                                font.pixelSize: 12
                                font.bold: true
                            }
                            Rectangle { width: 1; height: 16; color: Theme.border }

                            Text { text: "Namespace"; color: Theme.muted; font.pixelSize: 11 }
                            Text {
                                text: root.editorLoadError.length > 0 ? "—" : String(root.liveNamespaces)
                                color: Theme.info
                                font.pixelSize: 12
                                font.bold: true
                            }

                            McProgressBar {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 80
                                value: root.liveProgress
                            }

                            Text {
                                visible: root.editorReady
                                text: "Стр " + root.editorLine + ", стлб " + root.editorColumn
                                color: Theme.dim
                                font.pixelSize: 10
                                Layout.preferredWidth: 100
                                horizontalAlignment: Text.AlignRight
                            }
                        }
                    }

                    // Compact format stats
                    Rectangle {
                        visible: root.editorMode === "compact"
                        Layout.fillWidth: true
                        implicitHeight: 42
                        radius: 10
                        color: Theme.panel
                        border.width: 1
                        border.color: Theme.border

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 14
                            anchors.rightMargin: 14
                            spacing: 12
                            Text {
                                text: "Компактный формат для нейросети"
                                color: Theme.info
                                font.pixelSize: 12
                                font.bold: true
                            }
                            Rectangle { width: 1; height: 16; color: Theme.border }
                            Text { text: "Строк"; color: Theme.muted; font.pixelSize: 11 }
                            Text {
                                text: String(root.editorTotal)
                                color: Theme.text
                                font.pixelSize: 12
                                font.bold: true
                            }
                            Rectangle { width: 1; height: 16; color: Theme.border }
                            Text { text: "Namespace"; color: Theme.muted; font.pixelSize: 11 }
                            Text {
                                text: String(root.editorNamespaces)
                                color: Theme.text
                                font.pixelSize: 12
                                font.bold: true
                            }
                            Text {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: "Заполни translation и нажми «В JSON»"
                                color: Theme.dim
                                font.pixelSize: 11
                                elide: Text.ElideRight
                            }
                            Text {
                                text: "Стр " + root.editorLine + ", стлб " + root.editorColumn
                                color: Theme.dim
                                font.pixelSize: 10
                                Layout.preferredWidth: 100
                                horizontalAlignment: Text.AlignRight
                            }
                        }
                    }

                    // Neural-network compact workflow bar
                    Rectangle {
                        visible: root.editorReady && root.editorLoadError.length === 0
                        Layout.fillWidth: true
                        implicitHeight: 40
                        radius: 10
                        color: root.editorMode === "compact" ? Theme.infoSoft : Theme.panel
                        border.width: 1
                        border.color: root.editorMode === "compact" ? "#24466e" : Theme.border

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 12
                            anchors.rightMargin: 6
                            spacing: 8

                            Text {
                                text: "ИИ"
                                color: root.editorMode === "compact" ? Theme.info : Theme.accent
                                font.pixelSize: 12
                                font.bold: true
                            }
                            Text {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: root.editorMode === "compact"
                                    ? "Ctrl+A → Ctrl+C, ответ → Ctrl+V, затем «В JSON»."
                                    : "Компактный формат для нейросети: отправить в чат и вставить ответ обратно."
                                color: root.editorMode === "compact" ? Theme.text : Theme.muted
                                font.pixelSize: 11
                                elide: Text.ElideRight
                            }
                            ActionButton {
                                objectName: "compactPendingButton"
                                visible: root.editorMode === "json"
                                enabled: root.editorReady && root.editorValid && root.editorPending > 0
                                text: "Только непереведённые"
                                iconText: "→"
                                kind: "secondary"
                                compact: true
                                implicitWidth: 190
                                onClicked: root.enterCompactMode(true)
                            }
                            ActionButton {
                                objectName: "compactAllButton"
                                visible: root.editorMode === "json"
                                enabled: root.editorReady && root.editorValid
                                text: "Все строки"
                                kind: "secondary"
                                compact: true
                                implicitWidth: 100
                                onClicked: root.enterCompactMode(false)
                            }
                            ActionButton {
                                objectName: "compactCopyButton"
                                visible: root.editorMode === "compact"
                                text: "Копировать всё"
                                iconText: "⧉"
                                kind: "secondary"
                                compact: true
                                implicitWidth: 152
                                onClicked: root.copyCompactAll()
                            }
                            ActionButton {
                                objectName: "compactPasteButton"
                                visible: root.editorMode === "compact"
                                text: "Вставить"
                                iconText: "⇩"
                                kind: "secondary"
                                compact: true
                                implicitWidth: 104
                                onClicked: root.pasteClipboardIntoEditor()
                            }
                            ActionButton {
                                objectName: "compactCancelButton"
                                visible: root.editorMode === "compact"
                                text: "Назад"
                                kind: "ghost"
                                compact: true
                                implicitWidth: 72
                                onClicked: root.exitCompactMode()
                            }
                            ActionButton {
                                objectName: "compactApplyButton"
                                visible: root.editorMode === "compact"
                                text: "В JSON"
                                iconText: "✓"
                                kind: "primary"
                                compact: true
                                implicitWidth: 96
                                enabled: !root.saveInFlight
                                onClicked: root.applyCompactToJson()
                            }
                        }
                    }

                    // Error banner for JSON/schema problem
                    Rectangle {
                        visible: root.editorReady && root.editorMode === "json" && root.editorLoadError.length === 0 && !root.editorValid
                        Layout.fillWidth: true
                        implicitHeight: errorBannerText.implicitHeight + 18
                        radius: 9
                        color: Theme.errorSoft
                        border.width: 1
                        border.color: "#5b2b2f"

                        Text {
                            id: errorBannerText
                            anchors.fill: parent
                            anchors.margins: 9
                            text: "Ошибка в файле: " + root.editorError
                            color: "#fca5a5"
                            font.pixelSize: 11
                            wrapMode: Text.Wrap
                            elide: Text.ElideRight
                            maximumLineCount: 2
                        }
                    }

                    // Monaco editor container
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        radius: 12
                        color: "#141925"
                        border.width: 1
                        border.color: editorView.activeFocus ? Theme.borderLight : Theme.border

                        WebChannel {
                            id: editorChannel
                        }

                        WebEngineView {
                            id: editorView
                            objectName: "editorView"
                            anchors.fill: parent
                            anchors.margins: 2
                            webChannel: editorChannel
                            url: backend.monacoUrl
                            backgroundColor: "#141925"
                            focus: true

                            onLoadingChanged: function(loadRequest) {
                                if (loadRequest.status === WebEngineView.LoadFailedStatus) {
                                    root.editorLoadError = "Не удалось загрузить редактор Monaco: " + loadRequest.errorString
                                    root.showToast(root.editorLoadError, "error")
                                }
                            }
                            onJavaScriptConsoleMessage: function(level, message, lineNumber, sourceID) {
                                if (level >= 2) {
                                    console.log("Monaco JS:", level, message, "line", lineNumber)
                                }
                            }
                        }

                        // Loading overlay
                        Rectangle {
                            anchors.fill: parent
                            visible: !root.editorReady
                            color: "#141925"
                            radius: 12
                            ColumnLayout {
                                anchors.centerIn: parent
                                spacing: 12
                                BusyIndicator { running: !root.editorReady; Layout.alignment: Qt.AlignHCenter }
                                Text {
                                    text: "Загрузка Monaco Editor…"
                                    color: Theme.muted
                                    font.pixelSize: 13
                                    Layout.alignment: Qt.AlignHCenter
                                }
                            }
                        }

                        // Missing/unreadable translation file overlay
                        Rectangle {
                            anchors.fill: parent
                            visible: root.editorReady && root.editorLoadError.length > 0
                            color: "#f0141925"
                            radius: 12
                            ColumnLayout {
                                anchors.centerIn: parent
                                width: Math.min(parent.width - 80, 520)
                                spacing: 12
                                Text {
                                    Layout.alignment: Qt.AlignHCenter
                                    text: "Файл перевода не загружен"
                                    color: Theme.text
                                    font.pixelSize: 17
                                    font.bold: true
                                }
                                Text {
                                    Layout.fillWidth: true
                                    horizontalAlignment: Text.AlignHCenter
                                    text: root.editorLoadError
                                    color: Theme.muted
                                    font.pixelSize: 12
                                    wrapMode: Text.Wrap
                                }
                                RowLayout {
                                    Layout.alignment: Qt.AlignHCenter
                                    spacing: 10
                                    ActionButton {
                                        text: "Перейти к извлечению"
                                        kind: "primary"
                                        onClicked: root.page = "extract"
                                    }
                                    ActionButton {
                                        text: "Повторить загрузку"
                                        kind: "secondary"
                                        onClicked: root.loadEditorFromDisk(true, false)
                                    }
                                }
                            }
                        }
                    }
                }

                // ============================ EXTRACT PAGE ============================
                ScrollView {
                    id: extractScroll
                    clip: true
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

                    ColumnLayout {
                        width: extractScroll.availableWidth
                        spacing: 14

                        Card {
                            Layout.fillWidth: true
                            title: "Файлы проекта"
                            iconText: "▸"
                            subtitle: "папка с модами и JSON-файл перевода"

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                Text { text: "Папка с модами"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 132 }
                                InputField {
                                    id: modsField
                                    Layout.fillWidth: true
                                    placeholderText: ".minecraft/mods"
                                    selectByMouse: true
                                    font.pixelSize: 13
                                    onTextEdited: {
                                        root.modsDir = text
                                        root.scheduleSave()
                                    }
                                }
                                ActionButton {
                                    text: "Обзор…"
                                    kind: "secondary"
                                    compact: true
                                    implicitWidth: 92
                                    onClicked: modsFolderDialog.open()
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                Text { text: "Файл перевода"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 132 }
                                InputField {
                                    id: translationsField
                                    Layout.fillWidth: true
                                    placeholderText: "mod_translations.json"
                                    selectByMouse: true
                                    font.pixelSize: 13
                                    onTextEdited: {
                                        root.translationsPath = text
                                        root.scheduleSave()
                                        root.scheduleStatsRefresh()
                                    }
                                    onEditingFinished: {
                                        root.refreshStats()
                                        root.loadEditorFromDisk(true, true)
                                    }
                                }
                                ActionButton {
                                    text: "Обзор…"
                                    kind: "secondary"
                                    compact: true
                                    implicitWidth: 92
                                    onClicked: translationsFileDialog.open()
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                Text { text: "Исходный язык"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 132 }
                                InputField {
                                    id: sourceLangField
                                    Layout.preferredWidth: 100
                                    selectByMouse: true
                                    font.pixelSize: 13
                                    onTextEdited: {
                                        root.sourceLang = text
                                        root.scheduleSave()
                                    }
                                }
                                PresetCombo {
                                    objectName: "sourceLangCombo"
                                    Layout.preferredWidth: 160
                                    implicitWidth: 160
                                    codes: root.sourceLangs
                                    labels: root.sourceLangs
                                    value: root.sourceLang
                                    placeholder: "Язык мода"
                                    onPicked: function(code) {
                                        root.sourceLang = code
                                        sourceLangField.text = code
                                        root.scheduleSave()
                                    }
                                }
                                CheckBoxField {
                                    id: pruneCheck
                                    text: "Удалять устаревшие ключи"
                                    font.pixelSize: 12
                                    onToggled: {
                                        root.prune = checked
                                        root.scheduleSave()
                                    }
                                }
                                Item { Layout.fillWidth: true }
                                ActionButton {
                                    text: backend.busyKind === "extract" ? "Извлекаю…" : "Извлечь строки"
                                    iconText: "⇩"
                                    kind: "primary"
                                    enabled: !backend.busy
                                    onClicked: root.startExtract()
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                CheckBoxField {
                                    id: skipTranslatedCheck
                                    text: "Пропускать строки, у которых в jar уже есть перевод"
                                    font.pixelSize: 12
                                    onToggled: {
                                        root.skipTranslated = checked
                                        root.scheduleSave()
                                    }
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: "целевой язык: " + root.lang + " (из раздела «Сборка и watch»)"
                                    color: Theme.dim
                                    font.pixelSize: 11
                                    elide: Text.ElideRight
                                }
                            }

                            Text {
                                visible: root.lastExtract.present
                                Layout.fillWidth: true
                                text: root.lastExtract.present
                                    ? ("Последнее извлечение: jar — " + root.lastExtract.jarsTotal +
                                       ", с lang — " + root.lastExtract.jarsWithLang +
                                       ", нужно перевести — " + root.lastExtract.totalKeys +
                                       " (новых " + root.lastExtract.newKeys +
                                       ", сохранено переводов " + root.lastExtract.preserved +
                                       ", готовых пропущено " + (root.lastExtract.skippedTranslated || 0) + ")" +
                                       (root.lastExtract.conflicts > 0 ? " · конфликтов: " + root.lastExtract.conflicts : "") +
                                       (root.lastExtract.errors > 0 ? " · ошибок чтения: " + root.lastExtract.errors : ""))
                                    : ""
                                color: Theme.success
                                font.pixelSize: 11
                                elide: Text.ElideRight
                            }
                        }

                        Card {
                            Layout.fillWidth: true
                            title: "Текущий перевод"
                            iconText: "≡"
                            subtitle: root.translationsPath

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                StatTile {
                                    Layout.fillWidth: true
                                    label: "Всего строк"
                                    value: root.liveTotal > 0 ? String(root.liveTotal) : "—"
                                }
                                StatTile {
                                    Layout.fillWidth: true
                                    label: "Переведено"
                                    value: root.liveTotal > 0 ? String(root.liveTranslated) : "—"
                                    valueColor: Theme.success
                                }
                                StatTile {
                                    Layout.fillWidth: true
                                    label: "Ждут перевода"
                                    value: root.liveTotal > 0 ? String(root.livePending) : "—"
                                    valueColor: root.livePending > 0 ? Theme.warning : Theme.success
                                }
                                StatTile {
                                    Layout.fillWidth: true
                                    label: "Модов (namespace)"
                                    value: root.liveTotal > 0 ? String(root.liveNamespaces) : "—"
                                    valueColor: Theme.info
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                Text { text: "Готовность"; color: Theme.muted; font.pixelSize: 12 }
                                McProgressBar {
                                    Layout.fillWidth: true
                                    value: root.liveProgress
                                }
                                Text {
                                    text: root.liveTotal > 0 ? Math.round(root.liveProgress * 100) + "%" : "—"
                                    color: Theme.text
                                    font.pixelSize: 12
                                    font.bold: true
                                    Layout.preferredWidth: 44
                                    horizontalAlignment: Text.AlignRight
                                }
                            }

                            Text {
                                visible: root.statsData.error.length > 0 || root.editorLoadError.length > 0
                                Layout.fillWidth: true
                                text: root.editorLoadError.length > 0 ? root.editorLoadError : root.statsData.error
                                color: Theme.warning
                                font.pixelSize: 11
                                wrapMode: Text.Wrap
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                Item { Layout.fillWidth: true }
                                ActionButton {
                                    text: "Открыть в редакторе"
                                    iconText: "✎"
                                    kind: "secondary"
                                    onClicked: root.page = "editor"
                                }
                            }
                        }

                        Card {
                            Layout.fillWidth: true
                            title: "Как это работает"
                            iconText: "i"
                            subtitle: ""

                            Text {
                                Layout.fillWidth: true
                                text: "• Извлечение читает assets/<namespace>/lang/en_us.json из всех .jar в выбранной папке и складывает в mod_translations.json только строки, для которых в jar ещё нет перевода на целевой язык (по умолчанию ru_ru).\n• Пропуск готовых строк можно отключить галочкой «Пропускать строки, у которых в jar уже есть перевод».\n• Повторное извлечение сохраняет уже заполненные поля \"translation\" и добавляет только новые ключи. Устаревшие ключи остаются, если не включена галочка «Удалять устаревшие ключи».\n• Если в редакторе есть несохранённые изменения, перед извлечением они сначала сохраняются на диск.\n• После извлечения файл автоматически откроется в Monaco Editor."
                                color: Theme.muted
                                font.pixelSize: 12
                                lineHeight: 1.35
                                wrapMode: Text.Wrap
                            }
                        }

                        Item { Layout.preferredHeight: 4 }
                    }
                }

                // ============================ BUILD PAGE ============================
                ScrollView {
                    id: buildScroll
                    clip: true
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

                    ColumnLayout {
                        width: buildScroll.availableWidth
                        spacing: 14

                        Card {
                            Layout.fillWidth: true
                            title: "Параметры ресурспака"
                            iconText: "▣"
                            subtitle: "zip с pack.mcmeta и assets/<namespace>/lang/<язык>.json"

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                Text { text: "Файл перевода"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 150 }
                                Text {
                                    Layout.fillWidth: true
                                    text: root.translationsPath
                                    color: Theme.text
                                    font.pixelSize: 12
                                    elide: Text.ElideMiddle
                                }
                                Text { text: "язык: " + root.lang; color: Theme.muted; font.pixelSize: 12 }
                                ActionButton {
                                    text: "Редактор"
                                    kind: "ghost"
                                    compact: true
                                    onClicked: root.page = "editor"
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                Text { text: "Версия Minecraft"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 150 }
                                PresetCombo {
                                    objectName: "mcVersionCombo"
                                    Layout.preferredWidth: 160
                                    implicitWidth: 160
                                    codes: root.mcVersions
                                    labels: root.mcVersions
                                    value: root.mcVersion
                                    placeholder: "Пресет версии"
                                    onPicked: function(code) {
                                        root.mcVersion = code
                                        mcVersionField.text = code
                                        root.scheduleSave()
                                    }
                                }
                                InputField {
                                    id: mcVersionField
                                    Layout.preferredWidth: 120
                                    selectByMouse: true
                                    font.pixelSize: 13
                                    placeholderText: "1.21.1"
                                    onTextEdited: {
                                        root.mcVersion = text
                                        root.scheduleSave()
                                    }
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: "для 1.21.9+ и 26.x pack.mcmeta использует min_format/max_format"
                                    color: Theme.dim
                                    font.pixelSize: 11
                                    elide: Text.ElideRight
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                Text { text: "pack_format вручную"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 150 }
                                InputField {
                                    id: packFormatField
                                    Layout.preferredWidth: 150
                                    selectByMouse: true
                                    font.pixelSize: 13
                                    placeholderText: "авто (по версии)"
                                    onTextEdited: {
                                        root.packFormat = text
                                        root.scheduleSave()
                                    }
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: "необязательно: 34 для 1.21.1, 104.0 для 26.4.1; переопределяет версию"
                                    color: Theme.dim
                                    font.pixelSize: 11
                                    elide: Text.ElideRight
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                Text { text: "Целевой язык"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 150 }
                                PresetCombo {
                                    objectName: "langCombo"
                                    Layout.preferredWidth: 230
                                    codes: root.langCodes
                                    labels: root.langLabels
                                    value: root.lang
                                    placeholder: "Пресет языка"
                                    onPicked: function(code) {
                                        root.lang = code
                                        langField.text = code
                                        root.scheduleSave()
                                    }
                                }
                                InputField {
                                    id: langField
                                    Layout.preferredWidth: 110
                                    selectByMouse: true
                                    font.pixelSize: 13
                                    placeholderText: "ru_ru"
                                    onTextEdited: {
                                        root.lang = text
                                        root.scheduleSave()
                                    }
                                }
                                Item { Layout.fillWidth: true }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                Text { text: "Выходной zip"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 150 }
                                InputField {
                                    id: outZipField
                                    Layout.fillWidth: true
                                    selectByMouse: true
                                    font.pixelSize: 13
                                    placeholderText: "по умолчанию: build/ModsTranslation-" + root.lang + ".zip"
                                    onTextEdited: {
                                        root.outZip = text
                                        root.scheduleSave()
                                    }
                                }
                                ActionButton {
                                    text: "Обзор…"
                                    kind: "secondary"
                                    compact: true
                                    implicitWidth: 92
                                    onClicked: outZipDialog.open()
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                Text { text: "Копировать в"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 150 }
                                InputField {
                                    id: copyToField
                                    Layout.fillWidth: true
                                    selectByMouse: true
                                    font.pixelSize: 13
                                    placeholderText: "необязательно: папка .minecraft/resourcepacks"
                                    onTextEdited: {
                                        root.copyTo = text
                                        root.scheduleSave()
                                    }
                                }
                                ActionButton {
                                    text: "Обзор…"
                                    kind: "secondary"
                                    compact: true
                                    implicitWidth: 92
                                    onClicked: copyToFolderDialog.open()
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                Text { text: "Название pack"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 150 }
                                InputField {
                                    id: packNameField
                                    Layout.preferredWidth: 250
                                    selectByMouse: true
                                    font.pixelSize: 13
                                    onTextEdited: {
                                        root.packName = text
                                        root.scheduleSave()
                                    }
                                }
                                Text { text: "Описание"; color: Theme.muted; font.pixelSize: 12 }
                                InputField {
                                    id: descField
                                    Layout.fillWidth: true
                                    selectByMouse: true
                                    font.pixelSize: 13
                                    placeholderText: "необязательно"
                                    onTextEdited: {
                                        root.description = text
                                        root.scheduleSave()
                                    }
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                CheckBoxField {
                                    id: strictCheck
                                    text: "Строгий режим: отменять сборку, если перевод сломал плейсхолдеры"
                                    font.pixelSize: 12
                                    onToggled: {
                                        root.strict = checked
                                        root.scheduleSave()
                                    }
                                }
                                Item { Layout.fillWidth: true }
                                ActionButton {
                                    text: "Открыть папку"
                                    kind: "ghost"
                                    enabled: root.lastBuild.present
                                    onClicked: backend.openFolder(root.outZip.trim() !== "" ? root.outZip : root.lastBuild.outPath)
                                }
                                ActionButton {
                                    text: backend.busyKind === "build" ? "Собираю…" : "Собрать ресурспак"
                                    iconText: "▣"
                                    kind: "primary"
                                    enabled: !backend.busy
                                    onClicked: root.startBuild()
                                }
                            }
                            McProgressBar {
                                Layout.fillWidth: true
                                visible: backend.busyKind === "build"
                                indeterminate: true
                            }
                        }

                        Card {
                            Layout.fillWidth: true
                            title: "Автосборка (watch)"
                            iconText: "↻"
                            subtitle: "пересобирает zip при каждом сохранении файла перевода"

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 12
                                Switch {
                                    id: watchSwitch
                                    checked: false
                                    onClicked: root.requestWatchToggle(checked)
                                }
                                ColumnLayout {
                                    spacing: 1
                                    Text { text: "Следить за файлом перевода"; color: Theme.text; font.pixelSize: 13 }
                                    Text { text: root.watchMessage; color: root.watchEnabled ? Theme.success : Theme.dim; font.pixelSize: 11 }
                                }
                                Item { Layout.fillWidth: true }
                                Text { text: "интервал, с"; color: Theme.muted; font.pixelSize: 12 }
                                InputField {
                                    id: watchIntervalField
                                    Layout.preferredWidth: 64
                                    horizontalAlignment: TextInput.AlignHCenter
                                    font.pixelSize: 13
                                    validator: DoubleValidator { bottom: 0.2; top: 60.0; decimals: 1 }
                                    onTextEdited: {
                                        var v = parseFloat(text.replace(",", "."))
                                        if (!isNaN(v)) root.watchInterval = v
                                        root.scheduleSave()
                                    }
                                }
                            }
                            Text {
                                Layout.fillWidth: true
                                text: "Изменения из редактора попадают на диск после сохранения (Ctrl+S). После каждого сохранения watch пересобирает zip; если в файле ошибка, watch пишет её в журнал и продолжает следить."
                                color: Theme.dim
                                font.pixelSize: 11
                                wrapMode: Text.Wrap
                            }
                        }

                        Card {
                            Layout.fillWidth: true
                            title: "Последняя сборка"
                            iconText: "✓"
                            subtitle: root.lastBuild.present && root.lastBuild.source === "watch" ? "обновлено автосборкой" : ""

                            Text {
                                visible: !root.lastBuild.present
                                text: "Сборка ещё не выполнялась. Нажми «Собрать ресурспак» — результат появится здесь."
                                color: Theme.dim
                                font.pixelSize: 12
                            }

                            ColumnLayout {
                                visible: root.lastBuild.present
                                Layout.fillWidth: true
                                spacing: 6

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 10
                                    Text { text: "Ресурспак"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 120 }
                                    Text { text: root.lastBuild.outPath; color: Theme.text; font.pixelSize: 12; font.weight: Font.Medium; elide: Text.ElideMiddle; Layout.fillWidth: true }
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 10
                                    Text { text: "Скопировано"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 120; visible: root.lastBuild.copiedTo.length > 0 }
                                    Text { text: root.lastBuild.copiedTo; color: Theme.success; font.pixelSize: 12; elide: Text.ElideMiddle; Layout.fillWidth: true; visible: root.lastBuild.copiedTo.length > 0 }
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 14
                                    Text { text: "Язык: " + root.lastBuild.lang; color: Theme.text; font.pixelSize: 12 }
                                    Text { text: "namespace: " + root.lastBuild.namespaces; color: Theme.text; font.pixelSize: 12 }
                                    Text { text: "строк: " + root.lastBuild.translated; color: Theme.success; font.pixelSize: 12; font.bold: true }
                                    Text { text: "пропущено пустых: " + root.lastBuild.skipped; color: Theme.muted; font.pixelSize: 12 }
                                    Text { text: root.lastBuild.packLabel + " · format " + root.lastBuild.packFormat; color: Theme.info; font.pixelSize: 12 }
                                }
                                Text {
                                    visible: root.lastBuild.warningCount > 0
                                    Layout.fillWidth: true
                                    text: "Предупреждений о плейсхолдерах: " + root.lastBuild.warningCount + (root.lastBuild.warningCount > 6 ? " (показаны первые 6)" : "")
                                    color: Theme.warning
                                    font.pixelSize: 11
                                    font.bold: true
                                }
                                Repeater {
                                    model: root.lastBuild.warnings.slice(0, 6)
                                    Text {
                                        Layout.fillWidth: true
                                        text: "• " + modelData
                                        color: "#e6cf9a"
                                        font.pixelSize: 11
                                        wrapMode: Text.Wrap
                                    }
                                }
                            }
                        }

                        Item { Layout.preferredHeight: 4 }
                    }
                }
            }

            // ============================== LOG PANEL ==============================
            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: root.logCollapsed ? 38 : 128
                color: Theme.panel
                radius: 12
                border.width: 1
                border.color: Theme.border

                ColumnLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 14
                    anchors.rightMargin: 12
                    anchors.topMargin: 6
                    anchors.bottomMargin: 6
                    spacing: 4

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Text { text: "Журнал"; color: Theme.text; font.pixelSize: 12; font.bold: true }
                        Rectangle {
                            visible: backend.busy
                            width: busyIndicator.implicitWidth + 18
                            height: 22
                            radius: 11
                            color: Theme.accentSoft
                            Row {
                                id: busyIndicator
                                anchors.centerIn: parent
                                spacing: 5
                                Rectangle {
                                    width: 7; height: 7; radius: 4
                                    color: Theme.accent
                                    anchors.verticalCenter: parent.verticalCenter
                                    SequentialAnimation on opacity {
                                        loops: Animation.Infinite
                                        NumberAnimation { from: 0.25; to: 1.0; duration: 550 }
                                        NumberAnimation { from: 1.0; to: 0.25; duration: 550 }
                                    }
                                }
                                Text {
                                    text: root.busyLabel()
                                    color: Theme.accent
                                    font.pixelSize: 11
                                    anchors.verticalCenter: parent.verticalCenter
                                }
                            }
                        }
                        Item { Layout.fillWidth: true }
                        ActionButton {
                            text: "Очистить"
                            kind: "ghost"
                            compact: true
                            implicitWidth: 74
                            onClicked: logModel.clear()
                        }
                        ActionButton {
                            text: root.logCollapsed ? "Развернуть" : "Свернуть"
                            kind: "ghost"
                            compact: true
                            implicitWidth: 86
                            onClicked: root.logCollapsed = !root.logCollapsed
                        }
                    }

                    ListView {
                        id: logList
                        visible: !root.logCollapsed
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        model: ListModel { id: logModel }
                        spacing: 2
                        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                        delegate: Text {
                            width: Math.max(100, logList.width - 14)
                            text: model.text
                            color: root.logColor(model.level)
                            font.pixelSize: 11
                            font.family: "monospace"
                            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                        }
                    }
                }
            }
        }
    }

    // ------------------------------------------------------------------
    // Close confirmation when there are unsaved edits
    // ------------------------------------------------------------------
    Dialog {
        id: closeDialog
        modal: true
        anchors.centerIn: Overlay.overlay
        width: 480
        padding: 20
        closePolicy: Popup.CloseOnEscape

        background: Rectangle {
            color: Theme.panel
            radius: 14
            border.width: 1
            border.color: Theme.borderLight
        }

        contentItem: ColumnLayout {
            spacing: 12
            Text {
                text: "Есть несохранённые изменения"
                color: Theme.text
                font.pixelSize: 16
                font.bold: true
            }
            Text {
                Layout.fillWidth: true
                text: "В файле перевода остались несохранённые правки. Что сделать перед закрытием?"
                color: Theme.muted
                font.pixelSize: 12
                wrapMode: Text.Wrap
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 9
                ActionButton {
                    text: "Отмена"
                    kind: "secondary"
                    compact: true
                    onClicked: closeDialog.close()
                }
                Item { Layout.fillWidth: true }
                ActionButton {
                    text: "Закрыть без сохранения"
                    kind: "danger"
                    compact: true
                    onClicked: {
                        closeDialog.close()
                        root.closeConfirmed = true
                        root.close()
                    }
                }
                ActionButton {
                    text: "Сохранить и закрыть"
                    kind: "primary"
                    compact: true
                    onClicked: {
                        closeDialog.close()
                        root.saveEditor(function(ok) {
                            if (ok) {
                                root.closeConfirmed = true
                                root.close()
                            }
                        })
                    }
                }
            }
        }
    }

    // ------------------------------------------------------------------
    // Global toast
    // ------------------------------------------------------------------
    Rectangle {
        id: toastBox
        visible: root.toastMessage.length > 0
        z: 100
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 22
        width: Math.min(parent.width - 80, toastText.implicitWidth + 36)
        height: toastText.implicitHeight + 22
        radius: 11
        color: root.toastLevel === "error"
            ? Theme.errorSoft
            : (root.toastLevel === "success" ? Theme.successSoft
               : (root.toastLevel === "warn" ? Theme.warningSoft : Theme.panel3))
        border.width: 1
        border.color: root.toastLevel === "error"
            ? "#6b2f36"
            : (root.toastLevel === "success" ? "#2a6a4c"
               : (root.toastLevel === "warn" ? "#6a5724" : Theme.borderLight))

        Text {
            id: toastText
            anchors.centerIn: parent
            width: Math.min(implicitWidth, toastBox.width - 36)
            text: root.toastMessage
            color: root.toastLevel === "error"
                ? "#fca5a5"
                : (root.toastLevel === "success" ? "#9ff0c4" : "#f3e3a8")
            font.pixelSize: 12
            wrapMode: Text.Wrap
        }

        Behavior on opacity { NumberAnimation { duration: 130 } }
    }
}
