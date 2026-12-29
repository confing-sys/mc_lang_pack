import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts
import QtQuick.Dialogs
import "components"
import "components/Theme.js" as Theme

ApplicationWindow {
    id: root
    width: 1240
    height: 840
    minimumWidth: 1020
    minimumHeight: 700
    visible: true
    title: "mc_lang_pack — перевод модов Minecraft через Mistral AI"
    color: Theme.bg
    Material.theme: Material.Dark
    Material.accent: Theme.accent
    Material.primary: Theme.accent
    Material.background: Theme.panel
    Material.foreground: Theme.text

    // ------------------------------------------------------------------
    // Settings-backed state (no secrets are ever stored here)
    // ------------------------------------------------------------------
    property string modsDir: ""
    property string translationsPath: ""
    property string sourceLang: "en_us"
    property bool prune: false
    property string lang: "ru_ru"
    property string model: "mistral-small-latest"
    property int batchSize: 20
    property int limit: 0
    property bool force: false
    property real timeout: 120
    property int retries: 4
    property string keyBackend: "auto"
    property bool verifyKey: true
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
    property string page: "translate"
    property bool logCollapsed: false
    property bool watchEnabled: false
    property string watchMessage: "Автосборка выключена"
    property bool keyFromEnv: false
    property string keyActionMessage: ""
    property bool keyActionOk: true
    property string toastMessage: ""
    property string toastLevel: "info"
    property string pendingTranslatePurpose: ""
    property var pendingTranslateOpts: ({})
    property var settingsSnapshot: ({})

    property var statsData: ({
        exists: false, path: "", total: 0, translated: 0, pending: 0,
        namespaces: 0, progress: 0.0, error: ""
    })
    property var keyInfo: ({
        envSet: false, envName: "MISTRAL_API_KEY", keyringAvailable: false,
        keyringBackend: "", keyringHasKey: false, vaultPath: "",
        vaultExists: false, vaultPermWarning: "", activeSource: "none",
        vaultNeedsPassword: false, vaultMinPasswordLen: 10
    })
    property var progress: ({
        batch: 0, batches: 0, batchSize: 0, translatedInBatch: 0,
        failedInBatch: 0, translatedTotal: 0, selected: 0, usage: {}
    })
    property var lastExtract: ({ present: false })
    property var lastTranslate: ({
        present: false, pendingTotal: 0, selected: 0, translated: 0,
        failedCount: 0, failures: [], usage: {}, dryRun: false,
        cancelled: false, model: "", lang: "", batchSize: 20
    })
    property var lastBuild: ({
        present: false, source: "main", outPath: "", copiedTo: "", lang: "",
        namespaces: 0, translated: 0, skipped: 0, warnings: [],
        warningCount: 0, packLabel: "", packFormat: ""
    })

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
    readonly property var modelCodes: [
        "mistral-small-latest", "open-mistral-nemo",
        "mistral-large-latest", "mistral-medium-latest"
    ]
    readonly property var modelLabels: [
        "mistral-small-latest — быстрая и экономная",
        "open-mistral-nemo — бесплатная/лёгкая",
        "mistral-large-latest — максимальное качество",
        "mistral-medium-latest — баланс"
    ]
    readonly property var mcVersions: [
        "1.20.1", "1.20.4", "1.21.1", "1.21.4", "1.21.5",
        "1.21.6", "1.21.8", "1.21.9", "1.21.11",
        "26.1.2", "26.2", "26.3", "26.4.1"
    ]
    readonly property var sourceLangs: ["en_us", "en_en", "en_gb"]
    readonly property var backendCodes: ["auto", "keyring", "vault"]
    readonly property var backendLabels: [
        "Авто (keyring → vault)", "Системный keyring",
        "Зашифрованное хранилище (vault)"
    ]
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
        root.lang = s.lang || "ru_ru"
        root.model = s.model || "mistral-small-latest"
        root.batchSize = Number(s.batchSize) || 20
        root.limit = Number(s.limit) || 0
        root.force = !!s.force
        root.timeout = Number(s.timeout) || 120
        root.retries = Number(s.retries) || 4
        root.keyBackend = s.keyBackend || "auto"
        root.verifyKey = s.verifyKey !== false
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
        langField.text = root.lang
        modelField.text = root.model
        batchSlider.value = root.batchSize
        limitField.text = String(root.limit)
        forceCheck.checked = root.force
        timeoutField.text = String(root.timeout)
        retriesField.text = String(root.retries)
        verifyCheck.checked = root.verifyKey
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
            lang: root.lang,
            model: root.model,
            batchSize: root.batchSize,
            limit: root.limit,
            force: root.force,
            timeout: root.timeout,
            retries: root.retries,
            keyBackend: root.keyBackend,
            verifyKey: root.verifyKey,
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
        if (backend.busyKind === "translate") return "перевод через Mistral AI"
        if (backend.busyKind === "extract") return "извлечение строк из модов"
        if (backend.busyKind === "build") return "сборка ресурспака"
        if (backend.busyKind === "key") return "операция с ключом"
        return "выполняется"
    }

    function pageTitle() {
        if (root.page === "key") return "Ключ Mistral"
        if (root.page === "build") return "Сборка и автосборка"
        return "Перевод модов"
    }

    function pageSubtitle() {
        if (root.page === "key") return "Безопасное хранение и проверка API-ключа: ключ никогда не показывается и не пишется в проект"
        if (root.page === "build") return "Готовый ресурспак с ru_ru.json и pack.mcmeta; можно включить пересборку при каждом сохранении"
        return "Извлеки строки из .jar-модов, переведи их через Mistral AI и собери ресурспак"
    }

    function logColor(level) {
        if (level === "error") return Theme.error
        if (level === "warn") return Theme.warning
        if (level === "success") return Theme.success
        if (level === "info") return Theme.text
        return Theme.muted
    }

    function needsVaultPassword() {
        if (root.keyBackend === "vault") return true
        if (root.keyBackend === "auto" && !root.keyInfo.keyringAvailable) return true
        return false
    }

    function keyBackendHint() {
        if (root.keyBackend === "vault") return "Ключ будет зашифрован мастер-паролем (AES-256-GCM + scrypt) и сохранён в ~/.config/mc_lang_pack/mistral_api_key.vault."
        if (root.keyBackend === "keyring") {
            if (root.keyInfo.keyringAvailable) return "Ключ будет сохранён в системном хранилище: " + root.keyInfo.keyringBackend
            return "Системный keyring недоступен — выбери «Авто» или «Зашифрованное хранилище»."
        }
        if (root.keyInfo.keyringAvailable) return "Сначала попробуем системный keyring; если он откажет — понадобится мастер-пароль для зашифрованного хранилища."
        return "Системный keyring недоступен, поэтому ключ будет сохранён в зашифрованное локальное хранилище."
    }

    function resetSecretFields() {
        keyField.text = ""
        vaultPwField.text = ""
        vaultPw2Field.text = ""
        root.keyFromEnv = false
    }

    function startTranslate(dryRun) {
        saveSettingsNow()
        if (!root.translationsPath.trim()) {
            root.showToast("Сначала укажи файл перевода", "warn")
            return
        }
        var opts = {
            translationsPath: root.translationsPath,
            lang: root.lang,
            model: root.model,
            batchSize: root.batchSize,
            limit: root.limit,
            force: root.force,
            timeout: root.timeout,
            retries: root.retries,
            dryRun: dryRun
        }
        root.pendingTranslateOpts = opts
        if (dryRun) {
            root.progress = ({
                batch: 0, batches: 0, batchSize: 0, translatedInBatch: 0,
                failedInBatch: 0, translatedTotal: 0, selected: 0, usage: {}
            })
        } else {
            root.progress = ({
                batch: 0, batches: 0, batchSize: root.batchSize,
                translatedInBatch: 0, failedInBatch: 0, translatedTotal: 0,
                selected: 0, usage: {}
            })
        }
        backend.startTranslate(opts, "")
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

    function saveKey() {
        saveSettingsNow()
        var fromEnv = root.keyFromEnv
        var apiKey = fromEnv ? "" : keyField.text
        if (!fromEnv && !apiKey.trim()) {
            root.showToast("Введи API-ключ или отметь «Взять из MISTRAL_API_KEY»", "warn")
            return
        }
        if (root.needsVaultPassword()) {
            if (vaultPwField.text.length < root.keyInfo.vaultMinPasswordLen) {
                root.showToast("Мастер-пароль должен быть не короче " + root.keyInfo.vaultMinPasswordLen + " символов", "warn")
                return
            }
            if (vaultPwField.text !== vaultPw2Field.text) {
                root.showToast("Мастер-пароли не совпадают", "warn")
                return
            }
        }
        root.keyActionMessage = ""
        backend.saveKey({
            fromEnv: fromEnv,
            apiKey: apiKey,
            backend: root.keyBackend,
            verify: root.verifyKey,
            vaultPassword: vaultPwField.text,
            vaultPassword2: vaultPw2Field.text
        })
    }

    function showToast(text, level) {
        root.toastMessage = text
        root.toastLevel = level || "info"
        toastTimer.restart()
    }

    // ------------------------------------------------------------------
    // Timers
    // ------------------------------------------------------------------
    Timer { id: saveTimer; interval: 450; onTriggered: root.saveSettingsNow() }
    Timer { id: statsTimer; interval: 250; onTriggered: root.refreshStats() }
    Timer {
        id: toastTimer
        interval: 7000
        onTriggered: {
            root.toastMessage = ""
            root.keyActionMessage = ""
        }
    }
    Timer {
        interval: 1200
        running: true
        repeat: true
        onTriggered: {
            if (!root.logCollapsed) root.refreshStats()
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

        function onKeyStatusChanged() {
            root.keyInfo = backend.keyStatus()
            if (!root.keyInfo.envSet && root.keyFromEnv) {
                root.keyFromEnv = false
            }
        }

        function onExtractFinished(result) {
            root.lastExtract = {
                present: true,
                jarsTotal: result.jarsTotal,
                jarsWithLang: result.jarsWithLang,
                totalKeys: result.totalKeys,
                newKeys: result.newKeys,
                preserved: result.preserved,
                obsoleteKept: result.obsoleteKept,
                removed: result.removed,
                errors: result.errors,
                conflicts: result.conflicts,
                changed: result.changed,
                outPath: result.outPath
            }
            root.refreshStats()
        }

        function onTranslateProgress(p) {
            root.progress = {
                batch: p.batch,
                batches: p.batches,
                batchSize: p.batch_size,
                translatedInBatch: p.translated_in_batch,
                failedInBatch: p.failed_in_batch,
                translatedTotal: p.translated_total,
                selected: p.selected,
                usage: p.usage || {}
            }
        }

        function onTranslationFinished(result) {
            root.lastTranslate = {
                present: true,
                pendingTotal: result.pendingTotal,
                selected: result.selected,
                translated: result.translated,
                failedCount: result.failedCount,
                failures: result.failures || [],
                usage: result.usage || {},
                dryRun: result.dryRun,
                cancelled: result.cancelled,
                model: result.model,
                lang: result.lang,
                batchSize: result.batchSize
            }
            if (!result.dryRun) root.refreshStats()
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
            var prefix = ""
            if (kind === "extract") prefix = "Ошибка извлечения: "
            else if (kind === "translate") prefix = "Ошибка перевода: "
            else if (kind === "build") prefix = "Ошибка сборки: "
            else prefix = "Ошибка: "
            logModel.append({ text: prefix + message, level: "error" })
            Qt.callLater(function() { logList.positionViewAtEnd() })
        }

        function onKeyActionFinished(ok, message) {
            root.keyActionOk = ok
            root.keyActionMessage = message
            if (ok) {
                root.resetSecretFields()
            }
            root.showToast(message, ok ? "success" : "error")
        }

        function onVaultPasswordRequired(purpose, message) {
            if (purpose === "translate") {
                root.pendingTranslatePurpose = "translate"
            } else {
                root.pendingTranslatePurpose = "key_check"
            }
            vaultDialog.openFor(purpose, message)
        }

        function onWatchStateChanged(enabled, message) {
            root.watchEnabled = enabled
            watchSwitch.checked = enabled
            root.watchMessage = message
        }
    }

    Connections {
        target: backend
        function onBusyChanged() {
            if (!backend.busy) root.refreshStats()
        }
    }

    // ------------------------------------------------------------------
    // Window close
    // ------------------------------------------------------------------
    onClosing: function(close) {
        saveSettingsNow()
        if (backend.busyKind === "translate") backend.cancelTranslate()
        if (root.watchEnabled) backend.setWatch(false, root.collectBuildOpts())
    }

    Component.onCompleted: {
        root.applySettings(backend.getSettings())
        root.keyInfo = backend.keyStatus()
        backend.refreshKeyStatus()
        root.refreshStats()
        logModel.append({ text: "mc_lang_pack готов. Графический backend: " + backend.rendererLabel + " (Qt Quick).", level: "info" })
        logModel.append({ text: "Порядок работы: 1) извлеки строки → 2) сохрани ключ Mistral → 3) переведи → 4) собери ресурспак.", level: "muted" })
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
            border.width: 0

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
                        Text { text: "Minecraft · Mistral AI"; color: Theme.muted; font.pixelSize: 11 }
                    }
                    Item { Layout.fillWidth: true }
                }

                Item { Layout.preferredHeight: 14 }

                Text { text: "РАЗДЕЛЫ"; color: Theme.dim; font.pixelSize: 10; font.bold: true; leftPadding: 12 }

                NavButton {
                    Layout.fillWidth: true
                    text: "Перевод"
                    iconText: "A→Я"
                    active: root.page === "translate"
                    badge: root.statsData.pending > 0 ? String(root.statsData.pending) : ""
                    onClicked: root.page = "translate"
                }
                NavButton {
                    Layout.fillWidth: true
                    text: "Ключ Mistral"
                    iconText: "★"
                    active: root.page === "key"
                    badge: root.keyInfo.activeSource === "none" ? "!" : ""
                    onClicked: root.page = "key"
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
                            text: "Rendering: Qt Quick / " + backend.rendererLabel
                            color: Theme.dim
                            font.pixelSize: 10
                            elide: Text.ElideRight
                        }
                    }
                }

                Text {
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignHCenter
                    text: "Ключ никогда не показывается"
                    color: Theme.dim
                    font.pixelSize: 10
                    topPadding: 4
                }
                Text {
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignHCenter
                    text: "v" + backend.appVersion + " · Python + PySide6"
                    color: Theme.dim
                    font.pixelSize: 10
                }
            }
        }

        // ============================== RIGHT SIDE ==============================
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.leftMargin: 24
            Layout.rightMargin: 24
            Layout.topMargin: 20
            Layout.bottomMargin: 18
            spacing: 14

            // Header
            RowLayout {
                Layout.fillWidth: true
                spacing: 12

                ColumnLayout {
                    spacing: 2
                    Text {
                        text: root.pageTitle()
                        color: Theme.text
                        font.pixelSize: 25
                        font.bold: true
                    }
                    Text {
                        text: root.pageSubtitle()
                        color: Theme.muted
                        font.pixelSize: 12
                        elide: Text.ElideRight
                        Layout.maximumWidth: 640
                    }
                }
                Item { Layout.fillWidth: true }

                // Key badge
                Rectangle {
                    implicitHeight: 36
                    implicitWidth: keyBadgeRow.implicitWidth + 24
                    radius: 18
                    color: root.keyInfo.activeSource === "none" ? Theme.errorSoft : Theme.panel
                    border.width: 1
                    border.color: root.keyInfo.activeSource === "none" ? "#553033" : Theme.border

                    Row {
                        id: keyBadgeRow
                        anchors.centerIn: parent
                        spacing: 7
                        Rectangle {
                            width: 8; height: 8; radius: 4
                            color: root.keyInfo.activeSource === "none" ? Theme.error : Theme.sourceColor(root.keyInfo.activeSource)
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Text {
                            text: "Ключ: " + Theme.sourceLabel(root.keyInfo.activeSource)
                            color: root.keyInfo.activeSource === "none" ? "#fca5a5" : Theme.text
                            font.pixelSize: 12
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.page = "key"
                    }
                }

                // Pending badge
                Rectangle {
                    implicitHeight: 36
                    implicitWidth: pendingRow.implicitWidth + 24
                    radius: 18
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
                            text: root.statsData.exists ? String(root.statsData.pending) : "—"
                            color: root.statsData.pending > 0 ? Theme.warning : Theme.success
                            font.pixelSize: 13
                            font.bold: true
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }
                }
            }

            // Pages
            StackLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                currentIndex: root.page === "translate" ? 0 : (root.page === "key" ? 1 : 2)

                // ============================ TRANSLATE PAGE ============================
                ScrollView {
                    id: translateScroll
                    clip: true
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

                    ColumnLayout {
                        width: translateScroll.availableWidth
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
                                Text { text: "Исходный язык"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 96 }
                                InputField {
                                    id: sourceLangField
                                    Layout.preferredWidth: 92
                                    selectByMouse: true
                                    font.pixelSize: 13
                                    onTextEdited: {
                                        root.sourceLang = text
                                        root.scheduleSave()
                                    }
                                }
                                PresetCombo {
                                    Layout.preferredWidth: 150
                                    implicitWidth: 150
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
                                    onClicked: {
                                        root.saveSettingsNow()
                                        backend.extract({
                                            modsDir: root.modsDir,
                                            translationsPath: root.translationsPath,
                                            sourceLang: root.sourceLang,
                                            prune: root.prune
                                        })
                                    }
                                }
                            }

                            Text {
                                visible: root.lastExtract.present
                                Layout.fillWidth: true
                                text: root.lastExtract.present
                                    ? ("Последнее извлечение: jar — " + root.lastExtract.jarsTotal +
                                       ", с lang — " + root.lastExtract.jarsWithLang +
                                       ", строк — " + root.lastExtract.totalKeys +
                                       " (новых " + root.lastExtract.newKeys +
                                       ", сохранено переводов " + root.lastExtract.preserved + ")" +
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
                            title: "Статистика перевода"
                            iconText: "≡"
                            subtitle: root.statsData.exists ? root.statsData.path : ""

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                StatTile {
                                    Layout.fillWidth: true
                                    label: "Всего строк"
                                    value: root.statsData.exists ? String(root.statsData.total) : "—"
                                }
                                StatTile {
                                    Layout.fillWidth: true
                                    label: "Переведено"
                                    value: root.statsData.exists ? String(root.statsData.translated) : "—"
                                    valueColor: Theme.success
                                }
                                StatTile {
                                    Layout.fillWidth: true
                                    label: "Ждут перевода"
                                    value: root.statsData.exists ? String(root.statsData.pending) : "—"
                                    valueColor: root.statsData.pending > 0 ? Theme.warning : Theme.success
                                }
                                StatTile {
                                    Layout.fillWidth: true
                                    label: "Модов (namespace)"
                                    value: root.statsData.exists ? String(root.statsData.namespaces) : "—"
                                    valueColor: Theme.info
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                Text { text: "Готовность"; color: Theme.muted; font.pixelSize: 12 }
                                ProgressBar {
                                    Layout.fillWidth: true
                                    from: 0
                                    to: 1
                                    value: root.statsData.exists ? root.statsData.progress : 0
                                }
                                Text {
                                    text: root.statsData.exists ? Math.round(root.statsData.progress * 100) + "%" : "—"
                                    color: Theme.text
                                    font.pixelSize: 12
                                    font.bold: true
                                    Layout.preferredWidth: 44
                                    horizontalAlignment: Text.AlignRight
                                }
                            }

                            Text {
                                visible: !root.statsData.exists || root.statsData.error.length > 0
                                Layout.fillWidth: true
                                text: root.statsData.error.length > 0
                                    ? root.statsData.error
                                    : "Файл перевода ещё не создан — нажми «Извлечь строки»."
                                color: root.statsData.error.length > 0 ? Theme.warning : Theme.dim
                                font.pixelSize: 11
                                wrapMode: Text.Wrap
                            }
                        }

                        Card {
                            Layout.fillWidth: true
                            title: "Перевод через Mistral AI"
                            iconText: "✦"
                            subtitle: "уже заполненные translation пропускаются"

                            GridLayout {
                                Layout.fillWidth: true
                                columns: 4
                                columnSpacing: 10
                                rowSpacing: 10

                                Text { text: "Модель"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 116 }
                                PresetCombo {
                                    Layout.preferredWidth: 230
                                    codes: root.modelCodes
                                    labels: root.modelLabels
                                    value: root.model
                                    placeholder: "Пресет модели"
                                    onPicked: function(code) {
                                        root.model = code
                                        modelField.text = code
                                        root.scheduleSave()
                                    }
                                }
                                InputField {
                                    id: modelField
                                    Layout.fillWidth: true
                                    Layout.columnSpan: 2
                                    selectByMouse: true
                                    font.pixelSize: 13
                                    placeholderText: "mistral-small-latest"
                                    onTextEdited: {
                                        root.model = text
                                        root.scheduleSave()
                                    }
                                }

                                Text { text: "Целевой язык"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 116 }
                                PresetCombo {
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
                                    Layout.fillWidth: true
                                    Layout.columnSpan: 2
                                    selectByMouse: true
                                    font.pixelSize: 13
                                    placeholderText: "ru_ru"
                                    onTextEdited: {
                                        root.lang = text
                                        root.scheduleSave()
                                    }
                                }

                                Text { text: "Размер пакета"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 116 }
                                RowLayout {
                                    Layout.columnSpan: 3
                                    Layout.fillWidth: true
                                    spacing: 10
                                    Slider {
                                        id: batchSlider
                                        Layout.preferredWidth: 260
                                        from: 1
                                        to: 60
                                        stepSize: 1
                                        value: root.batchSize
                                        onMoved: {
                                            root.batchSize = Math.round(value)
                                            batchValue.text = String(root.batchSize)
                                            root.scheduleSave()
                                        }
                                    }
                                    Text {
                                        id: batchValue
                                        text: String(root.batchSize)
                                        color: Theme.text
                                        font.pixelSize: 13
                                        font.bold: true
                                        Layout.preferredWidth: 30
                                    }
                                    Text {
                                        text: "строк в одном запросе к API (1–100)"
                                        color: Theme.dim
                                        font.pixelSize: 11
                                    }
                                    Item { Layout.fillWidth: true }
                                }

                                Text { text: "Лимит и повторы"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 116 }
                                RowLayout {
                                    Layout.columnSpan: 3
                                    Layout.fillWidth: true
                                    spacing: 10
                                    Text { text: "строк за запуск"; color: Theme.dim; font.pixelSize: 11 }
                                    InputField {
                                        id: limitField
                                        Layout.preferredWidth: 74
                                        horizontalAlignment: TextInput.AlignHCenter
                                        font.pixelSize: 13
                                        validator: IntValidator { bottom: 0; top: 1000000 }
                                        onTextEdited: {
                                            var v = parseInt(text)
                                            root.limit = isNaN(v) ? 0 : v
                                            root.scheduleSave()
                                        }
                                    }
                                    Text { text: "(0 — без лимита)"; color: Theme.dim; font.pixelSize: 11 }
                                    Item { Layout.preferredWidth: 10 }
                                    Text { text: "таймаут, с"; color: Theme.dim; font.pixelSize: 11 }
                                    InputField {
                                        id: timeoutField
                                        Layout.preferredWidth: 68
                                        horizontalAlignment: TextInput.AlignHCenter
                                        font.pixelSize: 13
                                        validator: IntValidator { bottom: 1; top: 3600 }
                                        onTextEdited: {
                                            var v = parseInt(text)
                                            if (!isNaN(v)) root.timeout = v
                                            root.scheduleSave()
                                        }
                                    }
                                    Text { text: "повторы"; color: Theme.dim; font.pixelSize: 11 }
                                    InputField {
                                        id: retriesField
                                        Layout.preferredWidth: 54
                                        horizontalAlignment: TextInput.AlignHCenter
                                        font.pixelSize: 13
                                        validator: IntValidator { bottom: 1; top: 20 }
                                        onTextEdited: {
                                            var v = parseInt(text)
                                            if (!isNaN(v)) root.retries = v
                                            root.scheduleSave()
                                        }
                                    }
                                    Item { Layout.fillWidth: true }
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                CheckBoxField {
                                    id: forceCheck
                                    text: "Переводить заново даже заполненные переводы (--force)"
                                    font.pixelSize: 12
                                    onToggled: {
                                        root.force = checked
                                        root.scheduleSave()
                                    }
                                }
                                Item { Layout.fillWidth: true }
                                ActionButton {
                                    text: "Пробный запуск (dry-run)"
                                    kind: "secondary"
                                    enabled: !backend.busy && root.statsData.exists
                                    onClicked: root.startTranslate(true)
                                }
                                ActionButton {
                                    text: backend.busyKind === "translate" ? "Перевожу…" : "Перевести"
                                    iconText: "▶"
                                    kind: "primary"
                                    enabled: !backend.busy && root.statsData.exists
                                    onClicked: root.startTranslate(false)
                                }
                                ActionButton {
                                    text: "Остановить"
                                    kind: "danger"
                                    visible: backend.busyKind === "translate"
                                    enabled: backend.busyKind === "translate"
                                    onClicked: backend.cancelTranslate()
                                }
                            }

                            Text {
                                visible: root.keyInfo.activeSource === "none"
                                Layout.fillWidth: true
                                text: "⚠ Ключ Mistral не настроен — перейди на вкладку «Ключ Mistral» слева. Без ключа dry-run работает, а перевод — нет."
                                color: Theme.warning
                                font.pixelSize: 11
                                wrapMode: Text.Wrap
                            }

                            // Progress block
                            Rectangle {
                                visible: backend.busyKind === "translate" || root.lastTranslate.present
                                Layout.fillWidth: true
                                implicitHeight: progressColumn.implicitHeight + 24
                                radius: 10
                                color: Theme.panel2
                                border.width: 1
                                border.color: Theme.border

                                ColumnLayout {
                                    id: progressColumn
                                    anchors.fill: parent
                                    anchors.margins: 12
                                    spacing: 7

                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 8
                                        Text {
                                            text: backend.busyKind === "translate" ? "Идёт перевод…" : (root.lastTranslate.dryRun ? "Пробный запуск" : (root.lastTranslate.cancelled ? "Перевод остановлен" : "Перевод завершён"))
                                            color: Theme.text
                                            font.pixelSize: 12
                                            font.bold: true
                                        }
                                        Item { Layout.fillWidth: true }
                                        Text {
                                            visible: root.lastTranslate.present && !root.lastTranslate.dryRun
                                            text: root.lastTranslate.present
                                                ? ("переведено " + root.lastTranslate.translated + " из " + root.lastTranslate.selected +
                                                   (root.lastTranslate.failedCount > 0 ? " · ошибок: " + root.lastTranslate.failedCount : "") +
                                                   " · токенов: " + ((root.lastTranslate.usage.prompt_tokens || 0) + (root.lastTranslate.usage.completion_tokens || 0)))
                                                : ""
                                            color: root.lastTranslate.failedCount > 0 ? Theme.warning : Theme.muted
                                            font.pixelSize: 11
                                        }
                                    }

                                    ProgressBar {
                                        Layout.fillWidth: true
                                        visible: backend.busyKind === "translate" && root.progress.batches > 0
                                        from: 0
                                        to: Math.max(1, root.progress.batches)
                                        value: root.progress.batch
                                    }
                                    Text {
                                        visible: backend.busyKind === "translate" && root.progress.batches > 0
                                        Layout.fillWidth: true
                                        text: "Пакет " + root.progress.batch + " из " + root.progress.batches +
                                              " · переведено " + root.progress.translatedTotal + " из " + root.progress.selected
                                        color: Theme.muted
                                        font.pixelSize: 11
                                    }
                                    Text {
                                        visible: root.lastTranslate.present && root.lastTranslate.dryRun
                                        Layout.fillWidth: true
                                        text: root.lastTranslate.present
                                            ? ("Dry-run: будет выбрано строк — " + root.lastTranslate.selected +
                                               " из ожидающих " + root.lastTranslate.pendingTotal +
                                               ". Ключ не запрашивался, запросы к API не отправлялись.")
                                            : ""
                                        color: Theme.muted
                                        font.pixelSize: 11
                                        wrapMode: Text.Wrap
                                    }
                                    Rectangle {
                                        visible: root.lastTranslate.present && root.lastTranslate.failedCount > 0
                                        Layout.fillWidth: true
                                        implicitHeight: failuresColumn.implicitHeight + 16
                                        radius: 8
                                        color: Theme.warningSoft
                                        ColumnLayout {
                                            id: failuresColumn
                                            anchors.fill: parent
                                            anchors.margins: 8
                                            spacing: 4
                                            Text {
                                                text: "Не удалось перевести строк: " + root.lastTranslate.failedCount + " (остались пустыми; запусти перевод ещё раз, чтобы повторить только их)"
                                                color: Theme.warning
                                                font.pixelSize: 11
                                                font.bold: true
                                                wrapMode: Text.Wrap
                                                Layout.fillWidth: true
                                            }
                                            Repeater {
                                                model: root.lastTranslate.failures.slice(0, 6)
                                                Text {
                                                    text: "• " + modelData.namespace + "/" + modelData.key + " — " + modelData.reason
                                                    color: "#e6cf9a"
                                                    font.pixelSize: 10
                                                    wrapMode: Text.Wrap
                                                    Layout.fillWidth: true
                                                }
                                            }
                                            Text {
                                                visible: root.lastTranslate.failures.length > 6
                                                text: "… и ещё " + Math.max(0, root.lastTranslate.failedCount - 6)
                                                color: "#e6cf9a"
                                                font.pixelSize: 10
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        Item { Layout.preferredHeight: 4 }
                    }
                }

                // ============================== KEY PAGE ==============================
                ScrollView {
                    id: keyScroll
                    clip: true
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

                    ColumnLayout {
                        width: keyScroll.availableWidth
                        spacing: 14

                        Card {
                            Layout.fillWidth: true
                            title: "Источники ключа"
                            iconText: "★"
                            subtitle: "ключ не выводится и не хранится в открытом виде"

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                Text { text: "Сейчас используется:"; color: Theme.muted; font.pixelSize: 12 }
                                Rectangle {
                                    implicitHeight: 24
                                    implicitWidth: activeKeyText.implicitWidth + 20
                                    radius: 12
                                    color: root.keyInfo.activeSource === "none" ? Theme.errorSoft : Theme.panel2
                                    border.width: 1
                                    border.color: root.keyInfo.activeSource === "none" ? "#553033" : Theme.border
                                    Text {
                                        id: activeKeyText
                                        anchors.centerIn: parent
                                        text: Theme.sourceLabel(root.keyInfo.activeSource)
                                        color: root.keyInfo.activeSource === "none" ? "#fca5a5" : Theme.sourceColor(root.keyInfo.activeSource)
                                        font.pixelSize: 11
                                        font.bold: true
                                    }
                                }
                                Item { Layout.fillWidth: true }
                                ActionButton {
                                    text: "Обновить"
                                    kind: "secondary"
                                    compact: true
                                    onClicked: backend.refreshKeyStatus()
                                }
                            }

                            Rectangle {
                                Layout.fillWidth: true
                                implicitHeight: sourceColumn.implicitHeight + 20
                                radius: 10
                                color: Theme.panel2
                                border.width: 1
                                border.color: Theme.border

                                ColumnLayout {
                                    id: sourceColumn
                                    anchors.fill: parent
                                    anchors.margins: 10
                                    spacing: 8

                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 9
                                        Rectangle {
                                            width: 8; height: 8; radius: 4
                                            color: root.keyInfo.envSet ? Theme.warning : Theme.dim
                                        }
                                        Text { text: "1. Переменная окружения " + root.keyInfo.envName; color: Theme.text; font.pixelSize: 12; font.weight: Font.Medium }
                                        Item { Layout.fillWidth: true }
                                        Text {
                                            text: root.keyInfo.envSet ? "задана · приоритетнее хранилищ" : "не задана"
                                            color: root.keyInfo.envSet ? Theme.warning : Theme.dim
                                            font.pixelSize: 11
                                        }
                                    }
                                    Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border }

                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 9
                                        Rectangle {
                                            width: 8; height: 8; radius: 4
                                            color: root.keyInfo.keyringHasKey ? Theme.success : (root.keyInfo.keyringAvailable ? Theme.muted : Theme.dim)
                                        }
                                        Text { text: "2. Системное хранилище ОС (keyring)"; color: Theme.text; font.pixelSize: 12; font.weight: Font.Medium }
                                        Item { Layout.fillWidth: true }
                                        Text {
                                            text: root.keyInfo.keyringAvailable
                                                ? (root.keyInfo.keyringHasKey ? "ключ сохранён" : "доступно, ключа нет") + " · " + root.keyInfo.keyringBackend
                                                : "недоступно в этой системе"
                                            color: root.keyInfo.keyringHasKey ? Theme.success : (root.keyInfo.keyringAvailable ? Theme.muted : Theme.dim)
                                            font.pixelSize: 11
                                            elide: Text.ElideRight
                                            Layout.maximumWidth: 480
                                        }
                                    }
                                    Rectangle { Layout.fillWidth: true; height: 1; color: Theme.border }

                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 9
                                        Rectangle {
                                            width: 8; height: 8; radius: 4
                                            color: root.keyInfo.vaultExists ? Theme.info : Theme.dim
                                        }
                                        Text { text: "3. Зашифрованное локальное хранилище (AES-256-GCM)"; color: Theme.text; font.pixelSize: 12; font.weight: Font.Medium }
                                        Item { Layout.fillWidth: true }
                                        Text {
                                            text: root.keyInfo.vaultExists ? "файл есть · " + root.keyInfo.vaultPath : "файла нет · " + root.keyInfo.vaultPath
                                            color: root.keyInfo.vaultExists ? Theme.info : Theme.dim
                                            font.pixelSize: 11
                                            elide: Text.ElideMiddle
                                            Layout.maximumWidth: 460
                                        }
                                    }
                                    Text {
                                        visible: root.keyInfo.vaultPermWarning.length > 0
                                        Layout.fillWidth: true
                                        text: "Внимание: у файла хранилища " + root.keyInfo.vaultPermWarning
                                        color: Theme.error
                                        font.pixelSize: 11
                                        wrapMode: Text.Wrap
                                    }
                                    Text {
                                        Layout.fillWidth: true
                                        text: "Порядок поиска: переменная окружения → keyring → зашифрованное хранилище. Если ничего не найдено, перевод попросит сохранить ключ."
                                        color: Theme.dim
                                        font.pixelSize: 11
                                        wrapMode: Text.Wrap
                                    }
                                }
                            }
                        }

                        Card {
                            Layout.fillWidth: true
                            title: "Сохранить или заменить ключ"
                            iconText: "＋"
                            subtitle: "ввод скрыт; ключ не попадает в файлы проекта и журнал"

                            CheckBoxField {
                                id: fromEnvCheck
                                text: "Взять ключ из переменной " + root.keyInfo.envName + (root.keyInfo.envSet ? "" : " (сейчас не задана)")
                                font.pixelSize: 12
                                enabled: root.keyInfo.envSet
                                checked: root.keyFromEnv
                                onToggled: root.keyFromEnv = checked
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                Text { text: "API-ключ"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 116 }
                                InputField {
                                    id: keyField
                                    Layout.fillWidth: true
                                    echoMode: TextInput.Password
                                    placeholderText: root.keyFromEnv ? "Берётся из переменной окружения" : "Вставь ключ Mistral (ввод скрыт)"
                                    enabled: !root.keyFromEnv
                                    selectByMouse: true
                                    font.pixelSize: 13
                                    onAccepted: root.saveKey()
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                Text { text: "Хранилище"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 116 }
                                PresetCombo {
                                    Layout.preferredWidth: 280
                                    codes: root.backendCodes
                                    labels: root.backendLabels
                                    value: root.keyBackend
                                    onPicked: function(code) {
                                        root.keyBackend = code
                                        root.scheduleSave()
                                    }
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: root.keyBackendHint()
                                    color: Theme.dim
                                    font.pixelSize: 11
                                    wrapMode: Text.Wrap
                                }
                            }

                            // Vault passwords (shown only when a vault will be created)
                            Rectangle {
                                visible: root.needsVaultPassword()
                                Layout.fillWidth: true
                                implicitHeight: vaultPwColumn.implicitHeight + 22
                                radius: 10
                                color: Theme.infoSoft
                                border.width: 1
                                border.color: "#2c4266"

                                ColumnLayout {
                                    id: vaultPwColumn
                                    anchors.fill: parent
                                    anchors.margins: 11
                                    spacing: 8

                                    Text {
                                        Layout.fillWidth: true
                                        text: "Мастер-пароль хранилища (минимум " + root.keyInfo.vaultMinPasswordLen + " символов). Он не сохраняется и не восстанавливается: без него ключ из файла достать нельзя."
                                        color: "#b9d4ff"
                                        font.pixelSize: 11
                                        wrapMode: Text.Wrap
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 10
                                        Text { text: "Мастер-пароль"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 116 }
                                        InputField {
                                            id: vaultPwField
                                            Layout.fillWidth: true
                                            echoMode: TextInput.Password
                                            placeholderText: "Придумай мастер-пароль"
                                            font.pixelSize: 13
                                        }
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 10
                                        Text { text: "Повтори пароль"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 116 }
                                        InputField {
                                            id: vaultPw2Field
                                            Layout.fillWidth: true
                                            echoMode: TextInput.Password
                                            placeholderText: "Повтори мастер-пароль"
                                            font.pixelSize: 13
                                            onAccepted: root.saveKey()
                                        }
                                    }
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                CheckBoxField {
                                    id: verifyCheck
                                    text: "Проверять ключ перед сохранением (GET /v1/models)"
                                    font.pixelSize: 12
                                    onToggled: {
                                        root.verifyKey = checked
                                        root.scheduleSave()
                                    }
                                }
                                Item { Layout.fillWidth: true }
                                ActionButton {
                                    text: backend.busyKind === "key" ? "Сохраняю…" : "Сохранить ключ"
                                    iconText: "✓"
                                    kind: "primary"
                                    enabled: !backend.busy
                                    onClicked: root.saveKey()
                                }
                            }
                        }

                        Card {
                            Layout.fillWidth: true
                            title: "Проверка и удаление"
                            iconText: "⚙"
                            subtitle: "проверка делает один дешёвый запрос GET /v1/models"

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                ActionButton {
                                    text: "Проверить сохранённый ключ"
                                    kind: "secondary"
                                    enabled: !backend.busy
                                    onClicked: {
                                        root.keyActionMessage = ""
                                        backend.checkStoredKey("")
                                    }
                                }
                                ActionButton {
                                    text: "Удалить сохранённые ключи"
                                    kind: "danger"
                                    enabled: !backend.busy
                                    onClicked: deleteConfirmDialog.open()
                                }
                                Item { Layout.fillWidth: true }
                            }

                            Rectangle {
                                visible: root.keyActionMessage.length > 0
                                Layout.fillWidth: true
                                implicitHeight: keyMsgText.implicitHeight + 20
                                radius: 9
                                color: root.keyActionOk ? Theme.successSoft : Theme.errorSoft
                                border.width: 1
                                border.color: root.keyActionOk ? "#245b43" : "#5b2b2f"
                                Text {
                                    id: keyMsgText
                                    anchors.fill: parent
                                    anchors.margins: 10
                                    text: root.keyActionMessage
                                    color: root.keyActionOk ? "#9ff0c4" : "#fca5a5"
                                    font.pixelSize: 12
                                    wrapMode: Text.Wrap
                                }
                            }
                        }

                        Card {
                            Layout.fillWidth: true
                            title: "Как защищён ключ"
                            iconText: "⚿"
                            subtitle: ""

                            Text {
                                Layout.fillWidth: true
                                text: "• Ключ не принимается аргументом командной строки и не пишется в mod_translations.json, настройки GUI или логи.\n• Keyring ОС — штатное хранилище секретов (Windows Credential Manager, macOS Keychain, Secret Service в Linux).\n• Зашифрованное хранилище: AES-256-GCM, ключ шифрования выводится через scrypt из мастер-пароля; файл создаётся с правами 0600, папка — 0700.\n• При неверном пароле хранилище не расшифровывается; пароль нигде не хранится. При переводе пароль спрашивается один раз для запуска.\n• Ошибки очищаются от значения ключа, отладочные HTTP-логи Mistral SDK отключены. Скрытые поля можно вставлять из менеджера паролей."
                                color: Theme.muted
                                font.pixelSize: 12
                                lineHeight: 1.35
                                wrapMode: Text.Wrap
                            }
                        }

                        Item { Layout.preferredHeight: 4 }
                    }
                }

                // ============================== BUILD PAGE ==============================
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
                                    text: "Изменить"
                                    kind: "ghost"
                                    compact: true
                                    onClicked: root.page = "translate"
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 10
                                Text { text: "Версия Minecraft"; color: Theme.muted; font.pixelSize: 12; Layout.preferredWidth: 150 }
                                PresetCombo {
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
                                    Layout.preferredWidth: 260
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
                                    onClicked: {
                                        root.saveSettingsNow()
                                        backend.build(root.collectBuildOpts())
                                    }
                                }
                            }
                            ProgressBar {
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
                                    onToggled: {
                                        root.watchEnabled = checked
                                        if (checked) {
                                            root.saveSettingsNow()
                                            backend.setWatch(true, root.collectBuildOpts())
                                        } else {
                                            backend.setWatch(false, root.collectBuildOpts())
                                        }
                                    }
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
                                text: "Во время перевода автосборка ждёт, чтобы не пересобирать zip после каждого пакета; после завершения перевода ресурспак обновится автоматически."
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
                Layout.preferredHeight: root.logCollapsed ? 42 : 186
                color: Theme.panel
                radius: 12
                border.width: 1
                border.color: Theme.border

                ColumnLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 14
                    anchors.rightMargin: 12
                    anchors.topMargin: 8
                    anchors.bottomMargin: 8
                    spacing: 5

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
    // Modals
    // ------------------------------------------------------------------
    Dialog {
        id: vaultDialog
        modal: true
        anchors.centerIn: Overlay.overlay
        width: 460
        padding: 20
        closePolicy: Popup.CloseOnEscape

        property string purpose: ""
        property string infoText: ""
        property string errorText: ""

        function openFor(purposeValue, message) {
            purpose = purposeValue
            infoText = message
            errorText = message.toLowerCase().indexOf("неверн") >= 0 ? message : ""
            vaultInput.text = ""
            open()
            Qt.callLater(function() { vaultInput.forceActiveFocus() })
        }

        background: Rectangle {
            color: Theme.panel
            radius: 14
            border.width: 1
            border.color: Theme.borderLight
        }

        contentItem: ColumnLayout {
            spacing: 12

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Rectangle {
                    width: 36; height: 36; radius: 10
                    color: Theme.infoSoft
                    Text { anchors.centerIn: parent; text: "⚿"; color: Theme.info; font.pixelSize: 18 }
                }
                ColumnLayout {
                    spacing: 1
                    Text {
                        text: vaultDialog.purpose === "key_check" ? "Проверка ключа из хранилища" : "Запуск перевода"
                        color: Theme.text
                        font.pixelSize: 16
                        font.bold: true
                    }
                    Text {
                        text: "Ключ хранится в зашифрованном файле"
                        color: Theme.muted
                        font.pixelSize: 11
                    }
                }
            }

            Text {
                Layout.fillWidth: true
                text: vaultDialog.errorText.length > 0
                    ? vaultDialog.errorText
                    : "Введи мастер-пароль хранилища. Он нужен только для расшифровки ключа в памяти и нигде не сохраняется."
                color: vaultDialog.errorText.length > 0 ? Theme.error : Theme.muted
                font.pixelSize: 12
                wrapMode: Text.Wrap
            }

            InputField {
                id: vaultInput
                Layout.fillWidth: true
                echoMode: TextInput.Password
                placeholderText: "Мастер-пароль хранилища"
                font.pixelSize: 13
                onAccepted: vaultDialog.submit()
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Item { Layout.fillWidth: true }
                ActionButton {
                    text: "Отмена"
                    kind: "secondary"
                    onClicked: vaultDialog.close()
                }
                ActionButton {
                    text: "Продолжить"
                    kind: "primary"
                    enabled: vaultInput.text.length > 0
                    onClicked: vaultDialog.submit()
                }
            }
        }

        function submit() {
            var pw = vaultInput.text
            var p = purpose
            var opts = root.pendingTranslateOpts
            close()
            vaultInput.text = ""
            if (p === "key_check") {
                backend.checkStoredKey(pw)
            } else {
                root.startTranslateWithPassword(opts, pw)
            }
        }

        onClosed: {
            vaultInput.text = ""
        }
    }

    function startTranslateWithPassword(opts, pw) {
        root.pendingTranslateOpts = opts
        backend.startTranslate(opts, pw)
    }

    Dialog {
        id: deleteConfirmDialog
        modal: true
        anchors.centerIn: Overlay.overlay
        width: 440
        padding: 20
        title: ""

        background: Rectangle {
            color: Theme.panel
            radius: 14
            border.width: 1
            border.color: Theme.borderLight
        }

        contentItem: ColumnLayout {
            spacing: 12
            Text { text: "Удалить сохранённые ключи?"; color: Theme.text; font.pixelSize: 16; font.bold: true }
            Text {
                Layout.fillWidth: true
                text: "Будут удалены копии ключа из системного keyring и зашифрованного локального хранилища. Переменная окружения MISTRAL_API_KEY не затрагивается."
                color: Theme.muted
                font.pixelSize: 12
                wrapMode: Text.Wrap
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Item { Layout.fillWidth: true }
                ActionButton {
                    text: "Отмена"
                    kind: "secondary"
                    onClicked: deleteConfirmDialog.close()
                }
                ActionButton {
                    text: "Удалить"
                    kind: "danger"
                    onClicked: {
                        deleteConfirmDialog.close()
                        backend.deleteKeys()
                    }
                }
            }
        }
    }

    // ------------------------------------------------------------------
    // Global toast (validation / key status notifications on any page)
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
