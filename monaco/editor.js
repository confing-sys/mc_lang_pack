/*
 * Monaco Editor integration for mc_lang_pack.
 *
 * Loads the bundled Monaco build (offline, from the loopback asset server),
 * creates the JSON editor and exposes a small API on window.mcEditor for QML
 * plus a QWebChannel bridge object named "editorBridge".
 */
(function () {
  "use strict";

  var editor = null;
  var monaco = null;
  var bridge = null;
  var pendingDocument = null;
  var savedValue = "";
  var jsonSavedValue = "";
  var documentPath = "";
  var currentMode = "json";
  var reportTimer = null;
  var targetDecorationIds = [];
  var errorDecorationIds = [];
  var contextMenuEl = null;
  var bridgeRetries = 0;

  var state = {
    valid: false,
    dirty: false,
    total: 0,
    translated: 0,
    pending: 0,
    namespaces: 0,
    error: "",
  };

  var NAMESPACE_RE = /^[a-z0-9_.-]+$/;

  function analyze(text) {
    var result = {
      valid: true,
      total: 0,
      translated: 0,
      pending: 0,
      namespaces: 0,
      error: "",
    };
    var data;
    try {
      data = JSON.parse(text);
    } catch (err) {
      result.valid = false;
      result.error =
        "Некорректный JSON: " + (err && err.message ? err.message : String(err));
      return result;
    }
    if (data === null || typeof data !== "object" || Array.isArray(data)) {
      result.valid = false;
      result.error = "Корень файла должен быть JSON-объектом";
      return result;
    }
    var namespaces = Object.keys(data);
    result.namespaces = namespaces.length;
    for (var i = 0; i < namespaces.length; i++) {
      var namespace = namespaces[i];
      var entries = data[namespace];
      if (!NAMESPACE_RE.test(namespace)) {
        result.valid = false;
        result.error = "Недопустимый namespace: " + JSON.stringify(namespace);
        return result;
      }
      if (entries === null || typeof entries !== "object" || Array.isArray(entries)) {
        result.valid = false;
        result.error = 'Namespace "' + namespace + '" должен быть объектом';
        return result;
      }
      var keys = Object.keys(entries);
      for (var j = 0; j < keys.length; j++) {
        var key = keys[j];
        if (!key) {
          result.valid = false;
          result.error = "Пустой ключ в namespace " + JSON.stringify(namespace);
          return result;
        }
        var value = entries[key];
        var source = "";
        var translation = "";
        if (typeof value === "string") {
          translation = value;
        } else if (value !== null && typeof value === "object" && !Array.isArray(value)) {
          if (value.source !== undefined && typeof value.source !== "string") {
            result.valid = false;
            result.error = namespace + "/" + key + ": source должен быть строкой";
            return result;
          }
          if (value.translation !== undefined && typeof value.translation !== "string") {
            result.valid = false;
            result.error = namespace + "/" + key + ": translation должен быть строкой";
            return result;
          }
          source = typeof value.source === "string" ? value.source : "";
          translation =
            typeof value.translation === "string" ? value.translation : "";
        } else {
          result.valid = false;
          result.error =
            namespace +
            "/" +
            key +
            ': ожидалась строка или объект {"source": "...", "translation": "..."}';
          return result;
        }
        result.total += 1;
        if (translation.trim() !== "") {
          result.translated += 1;
        } else if (source.trim() !== "") {
          result.pending += 1;
        }
      }
    }
    return result;
  }

  function analyzeCompact(text) {
    var result = {
      valid: true,
      total: 0,
      translated: 0,
      pending: 0,
      namespaces: 0,
      error: "",
    };
    var namespaces = {};
    var lines = String(text || "").split(/\r?\n/);
    for (var i = 0; i < lines.length; i++) {
      var line = lines[i].trim();
      if (!line || line.charAt(0) === "#" || line.indexOf("```") === 0) {
        continue;
      }
      if (line.charAt(0) === "[" && line.charAt(line.length - 1) === "]") {
        namespaces[line.slice(1, -1).trim()] = true;
        continue;
      }
      result.total += 1;
    }
    result.namespaces = Object.keys(namespaces).length;
    return result;
  }

  function postStateNow() {
    if (!editor) {
      return;
    }
    var text = editor.getValue();
    var analyzed = currentMode === "compact" ? analyzeCompact(text) : analyze(text);
    state = {
      valid: analyzed.valid,
      dirty: text !== savedValue,
      total: analyzed.total,
      translated: analyzed.translated,
      pending: analyzed.pending,
      namespaces: analyzed.namespaces,
      error: analyzed.error,
    };
    if (bridge) {
      try {
        bridge.reportState(
          state.dirty,
          state.valid,
          state.total,
          state.translated,
          state.pending,
          state.namespaces,
          state.error
        );
      } catch (err) {
        // Ignore transient channel errors while the page is unloading.
      }
    }
  }

  function scheduleReport() {
    if (reportTimer !== null) {
      clearTimeout(reportTimer);
    }
    reportTimer = setTimeout(function () {
      reportTimer = null;
      postStateNow();
    }, 140);
  }

  function requestSave() {
    if (!editor) {
      return;
    }
    if (bridge) {
      bridge.requestSave(editor.getValue());
    }
  }

  function hideLoading() {
    var loading = document.getElementById("loading");
    if (loading) {
      loading.classList.add("hidden");
      loading.style.display = "none";
    }
  }

  function setEditorLanguage(language) {
    if (!editor || !monaco) {
      return;
    }
    var model = editor.getModel();
    if (model) {
      monaco.editor.setModelLanguage(model, language);
    }
  }

  function resetEditorView() {
    editor.setScrollPosition({ scrollTop: 0, scrollLeft: 0 });
    editor.setPosition({ lineNumber: 1, column: 1 });
    editor.revealLine(1);
    clearTargetDecoration();
    clearErrorDecoration();
    if (reportTimer !== null) {
      clearTimeout(reportTimer);
      reportTimer = null;
    }
  }

  function applyJsonDocument(path, text, resetBaseline) {
    if (!editor) {
      return;
    }
    currentMode = "json";
    documentPath = String(path || "");
    var value = String(text == null ? "" : text);
    if (resetBaseline) {
      jsonSavedValue = value;
      savedValue = value;
    } else {
      savedValue = jsonSavedValue;
    }
    setEditorLanguage("json");
    editor.setValue(value);
    resetEditorView();
    postStateNow();
    setTimeout(function () {
      if (editor && currentMode === "json") {
        editor.layout();
        editor.focus();
      }
    }, 30);
  }

  function applyCompactDocument(path, text) {
    if (!editor) {
      return;
    }
    currentMode = "compact";
    documentPath = String(path || "");
    var value = String(text == null ? "" : text);
    savedValue = value;
    setEditorLanguage("plaintext");
    editor.setValue(value);
    resetEditorView();
    postStateNow();
    setTimeout(function () {
      if (editor && currentMode === "compact") {
        editor.layout();
        editor.focus();
        var model = editor.getModel();
        if (model) {
          editor.setSelection(model.getFullModelRange());
        }
      }
    }, 30);
  }

  function applyPendingDocument(pending) {
    if (!pending) {
      return;
    }
    if (pending.mode === "compact") {
      applyCompactDocument(pending.path, pending.text);
    } else if (pending.resetBaseline === false) {
      applyJsonDocument(pending.path, pending.text, false);
    } else {
      applyJsonDocument(pending.path, pending.text, true);
    }
  }

  function clearTargetDecoration() {
    if (editor && targetDecorationIds.length) {
      targetDecorationIds = editor.deltaDecorations(targetDecorationIds, []);
    }
  }

  function clearErrorDecoration() {
    if (editor && errorDecorationIds.length) {
      errorDecorationIds = editor.deltaDecorations(errorDecorationIds, []);
    }
  }

  function highlightLine(lineNumber, withTargetDecoration) {
    if (!editor) {
      return;
    }
    if (withTargetDecoration) {
      clearTargetDecoration();
      targetDecorationIds = editor.deltaDecorations(targetDecorationIds, [
        {
          range: {
            startLineNumber: lineNumber,
            startColumn: 1,
            endLineNumber: lineNumber,
            endColumn: 1,
          },
          options: {
            isWholeLine: true,
            className: "mc-target-line",
            overviewRuler: {
              color: "#ff7a45",
              position: 1,
            },
          },
        },
      ]);
      setTimeout(function () {
        if (editor) {
          clearTargetDecoration();
        }
      }, 1400);
    }
  }

  function nextUntranslated() {
    if (!editor) {
      return 0;
    }
    var model = editor.getModel();
    if (!model) {
      return 0;
    }
    var lineCount = model.getLineCount();
    var current = editor.getPosition();
    var startLine = current && current.lineNumber ? current.lineNumber : 1;
    var pattern = /"translation"\s*:\s*"\s*"/;
    var foundLine = 0;
    var foundColumn = 1;

    function search(from, to) {
      for (var line = from; line <= to; line++) {
        var content = model.getLineContent(line);
        var match = pattern.exec(content);
        if (match) {
          var segment = content.slice(match.index);
          var colon = segment.indexOf(":");
          var firstQuote = segment.indexOf('"', colon + 1);
          foundLine = line;
          foundColumn =
            firstQuote >= 0 ? match.index + firstQuote + 2 : 1;
          return true;
        }
      }
      return false;
    }

    if (!search(startLine + 1, lineCount) && !search(1, startLine)) {
      if (bridge) {
        bridge.reportInfo("Пустых translation не осталось — всё переведено.");
      }
      return 0;
    }
    editor.setPosition({ lineNumber: foundLine, column: foundColumn });
    editor.revealLineInCenterIfOutsideViewport(foundLine);
    highlightLine(foundLine, true);
    editor.focus();
    return foundLine;
  }

  function gotoFirstMarker() {
    if (!editor || !monaco) {
      return false;
    }
    var model = editor.getModel();
    if (!model) {
      return false;
    }
    var markers = monaco.editor.getModelMarkers({ resource: model.uri });
    if (!markers || !markers.length) {
      return false;
    }
    var first = markers[0];
    editor.setPosition({
      lineNumber: first.startLineNumber,
      column: first.startColumn,
    });
    editor.revealLineInCenterIfOutsideViewport(first.startLineNumber);
    editor.focus();
    return true;
  }

  function connectBridge() {
    if (bridge) {
      return;
    }
    if (typeof QWebChannel !== "function" || !window.qt || !qt.webChannelTransport) {
      if (bridgeRetries++ < 80) {
        setTimeout(connectBridge, 100);
      }
      return;
    }
    new QWebChannel(qt.webChannelTransport, function (channel) {
      bridge = channel.objects.editorBridge;
      if (!bridge) {
        return;
      }
      try {
        bridge.markWebReady();
      } catch (err) {
        // Ignore.
      }
      if (pendingDocument && editor) {
        var pending = pendingDocument;
        pendingDocument = null;
        applyPendingDocument(pending);
      } else {
        postStateNow();
      }
    });
  }

  function createEditor() {
    monaco = window.monaco;
    if (!monaco) {
      return;
    }
    monaco.editor.defineTheme("mcpack-dark", {
      base: "vs-dark",
      inherit: true,
      rules: [
        { token: "string.key.json", foreground: "9ecbff" },
        { token: "string.value.json", foreground: "f6c177" },
        { token: "number", foreground: "ff9e64" },
        { token: "keyword.json", foreground: "c792ea" },
      ],
      colors: {
        "editor.background": "#141925",
        "editor.foreground": "#e6edf7",
        "editorLineNumber.foreground": "#55617a",
        "editorLineNumber.activeForeground": "#ff9a6b",
        "editor.selectionBackground": "#35547d99",
        "editor.inactiveSelectionBackground": "#2a416066",
        "editor.lineHighlightBackground": "#1a2130",
        "editor.lineHighlightBorder": "#00000000",
        "editorCursor.foreground": "#ff7a45",
        "editorIndentGuide.background1": "#293247",
        "editorIndentGuide.activeBackground1": "#40506f",
        "editorWhitespace.foreground": "#33405c",
        "editorBracketMatch.background": "#ff7a4522",
        "editorBracketMatch.border": "#ff7a4599",
        "editorWidget.background": "#171c29",
        "editorWidget.border": "#2a3247",
        "editorSuggestWidget.background": "#171c29",
        "editorSuggestWidget.border": "#2a3247",
        "editorSuggestWidget.selectedBackground": "#2a334a",
        "editorHoverWidget.background": "#171c29",
        "editorHoverWidget.border": "#2a3247",
        "scrollbarSlider.background": "#3a456055",
        "scrollbarSlider.hoverBackground": "#4b5a7d88",
        "scrollbarSlider.activeBackground": "#5d6f96aa",
        "editorOverviewRuler.border": "#00000000",
        "editorError.foreground": "#f87171",
        "editorWarning.foreground": "#f6c453",
        "editorGutter.background": "#141925",
        "focusBorder": "#ff7a45",
      },
    });

    editor = monaco.editor.create(document.getElementById("editor"), {
      value: "",
      language: "json",
      theme: "mcpack-dark",
      automaticLayout: true,
      fontSize: 14,
      lineHeight: 21,
      fontFamily:
        "'JetBrains Mono', 'Fira Code', 'Cascadia Code', 'SFMono-Regular', Consolas, 'Liberation Mono', monospace",
      fontLigatures: true,
      minimap: { enabled: false },
      wordWrap: "on",
      wrappingIndent: "indent",
      scrollBeyondLastLine: false,
      smoothScrolling: true,
      cursorBlinking: "smooth",
      cursorSmoothCaretAnimation: "on",
      renderWhitespace: "selection",
      renderLineHighlight: "all",
      lineNumbersMinChars: 4,
      glyphMargin: false,
      folding: true,
      showFoldingControls: "mouseover",
      bracketPairColorization: { enabled: true },
      guides: { bracketPairs: true, indentation: true },
      padding: { top: 12, bottom: 28 },
      scrollbar: {
        verticalScrollbarSize: 12,
        horizontalScrollbarSize: 12,
        useShadows: false,
      },
      suggest: { showWords: false },
      quickSuggestions: { other: true, comments: false, strings: true },
      fixedOverflowWidgets: true,
      stickyScroll: { enabled: false },
      overviewRulerLanes: 2,
      hideCursorInOverviewRuler: true,
      contextmenu: false,
      selectOnLineNumbers: true,
      mouseWheelZoom: false,
    });

    editor.onDidChangeModelContent(function () {
      clearErrorDecoration();
      scheduleReport();
    });
    editor.onDidChangeCursorPosition(function (event) {
      if (bridge && event && event.position) {
        try {
          bridge.reportCursor(event.position.lineNumber, event.position.column);
        } catch (err) {
          // Ignore.
        }
      }
    });

    hideLoading();
    setupContextMenu();
    if (pendingDocument) {
      var pending = pendingDocument;
      pendingDocument = null;
      applyPendingDocument(pending);
    } else {
      postStateNow();
    }
    setTimeout(function () {
      if (editor) {
        editor.layout();
      }
    }, 0);
  }

  function selectAllText() {
    if (!editor) {
      return;
    }
    var model = editor.getModel();
    if (!model) {
      return;
    }
    editor.setSelection(model.getFullModelRange());
    editor.focus();
  }

  function insertTextAtSelection(text) {
    if (!editor || !text) {
      return;
    }
    var model = editor.getModel();
    if (!model) {
      return;
    }
    var selection = editor.getSelection();
    if (!selection) {
      var position = editor.getPosition() || { lineNumber: 1, column: 1 };
      selection = new monaco.Range(
        position.lineNumber,
        position.column,
        position.lineNumber,
        position.column
      );
    }
    var value = String(text);
    var startOffset = model.getOffsetAt(selection.getStartPosition());
    editor.pushUndoStop();
    editor.executeEdits("mc-paste", [
      { range: selection, text: value, forceMoveMarkers: true },
    ]);
    var endPosition = model.getPositionAt(
      Math.min(model.getValueLength(), startOffset + value.length)
    );
    editor.setPosition(endPosition);
    editor.revealPositionInCenterIfOutsideViewport(endPosition);
    editor.pushUndoStop();
    editor.focus();
  }

  function writeClipboardText(text) {
    var value = String(text == null ? "" : text);
    var handled = false;
    if (bridge && typeof bridge.copyToClipboard === "function") {
      try {
        bridge.copyToClipboard(value);
        handled = true;
      } catch (err) {
        // Fall through to the browser clipboard below.
      }
    }
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      try {
        navigator.clipboard.writeText(value).catch(function () {});
        handled = true;
      } catch (err) {
        // Ignore and use the execCommand fallback if needed.
      }
    }
    if (!handled) {
      var area = document.createElement("textarea");
      area.value = value;
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.appendChild(area);
      area.select();
      try {
        document.execCommand("copy");
      } catch (err) {
        // Ignore.
      }
      document.body.removeChild(area);
      if (editor) {
        editor.focus();
      }
    }
  }

  function readClipboardText(callback) {
    var done = false;
    function finish(text) {
      if (done) {
        return;
      }
      done = true;
      callback(typeof text === "string" ? text : "");
    }
    if (bridge && typeof bridge.clipboardText === "function") {
      try {
        bridge.clipboardText(function (text) {
          finish(text);
        });
        return;
      } catch (err) {
        // Fall through to the browser clipboard below.
      }
    }
    if (navigator.clipboard && typeof navigator.clipboard.readText === "function") {
      try {
        navigator.clipboard
          .readText()
          .then(function (text) {
            finish(text);
          })
          .catch(function () {
            finish("");
          });
        return;
      } catch (err) {
        // Ignore.
      }
    }
    finish("");
  }

  function hideContextMenu() {
    if (contextMenuEl) {
      contextMenuEl.classList.remove("open");
      contextMenuEl.setAttribute("aria-hidden", "true");
    }
  }

  function positionInSelection(selection, position) {
    if (!selection || !position) {
      return false;
    }
    var model = editor.getModel();
    if (!model) {
      return false;
    }
    var offset = model.getOffsetAt(position);
    var start = model.getOffsetAt(selection.getStartPosition());
    var end = model.getOffsetAt(selection.getEndPosition());
    return offset >= start && offset <= end;
  }

  function runContextMenuAction(action) {
    if (!editor) {
      return;
    }
    var model = editor.getModel();
    if (action === "selectAll") {
      selectAllText();
      return;
    }
    if (!model) {
      return;
    }
    if (action === "copy") {
      var selection = editor.getSelection();
      if (selection && !selection.isEmpty()) {
        writeClipboardText(model.getValueInRange(selection));
      }
      editor.focus();
      return;
    }
    if (action === "cut") {
      var cutSelection = editor.getSelection();
      if (cutSelection && !cutSelection.isEmpty()) {
        writeClipboardText(model.getValueInRange(cutSelection));
        editor.pushUndoStop();
        editor.executeEdits("mc-cut", [{ range: cutSelection, text: "" }]);
        editor.pushUndoStop();
      }
      editor.focus();
      return;
    }
    if (action === "paste") {
      readClipboardText(function (text) {
        if (text) {
          insertTextAtSelection(text);
        } else if (editor) {
          editor.focus();
        }
      });
    }
  }

  function setupContextMenu() {
    if (contextMenuEl) {
      return;
    }
    var menu = document.createElement("div");
    menu.id = "mc-context-menu";
    menu.className = "mc-context-menu";
    menu.setAttribute("role", "menu");
    menu.setAttribute("aria-hidden", "true");
    var entries = [
      { action: "cut", label: "Вырезать", shortcut: "Ctrl+X" },
      { action: "copy", label: "Копировать", shortcut: "Ctrl+C" },
      { action: "paste", label: "Вставить", shortcut: "Ctrl+V" },
      { action: "selectAll", label: "Выделить всё", shortcut: "Ctrl+A" },
    ];
    entries.forEach(function (entry, index) {
      if (index === 3) {
        var separator = document.createElement("div");
        separator.className = "mc-context-menu-separator";
        menu.appendChild(separator);
      }
      var button = document.createElement("button");
      button.type = "button";
      button.setAttribute("role", "menuitem");
      button.setAttribute("data-action", entry.action);
      var label = document.createElement("span");
      label.textContent = entry.label;
      var shortcut = document.createElement("span");
      shortcut.className = "shortcut";
      shortcut.textContent = entry.shortcut;
      button.appendChild(label);
      button.appendChild(shortcut);
      menu.appendChild(button);
    });
    menu.addEventListener("mousedown", function (event) {
      event.preventDefault();
      event.stopPropagation();
    });
    menu.addEventListener("contextmenu", function (event) {
      event.preventDefault();
      event.stopPropagation();
    });
    menu.addEventListener("click", function (event) {
      event.preventDefault();
      event.stopPropagation();
      var button = event.target.closest("button[data-action]");
      if (!button || button.disabled) {
        return;
      }
      hideContextMenu();
      runContextMenuAction(button.getAttribute("data-action"));
    });
    document.body.appendChild(menu);
    contextMenuEl = menu;

    document.addEventListener(
      "mousedown",
      function (event) {
        if (
          contextMenuEl &&
          contextMenuEl.classList.contains("open") &&
          !contextMenuEl.contains(event.target)
        ) {
          hideContextMenu();
        }
      },
      true
    );
    window.addEventListener("blur", hideContextMenu);
    window.addEventListener("resize", hideContextMenu);
    document.addEventListener("scroll", hideContextMenu, true);
    document.addEventListener(
      "keydown",
      function (event) {
        if (event.key === "Escape") {
          hideContextMenu();
        }
      },
      true
    );
  }

  function showContextMenu(x, y) {
    if (!editor) {
      return;
    }
    setupContextMenu();
    if (!contextMenuEl) {
      return;
    }
    var selection = editor.getSelection();
    var hasSelection = !!(selection && !selection.isEmpty());
    var cutButton = contextMenuEl.querySelector('button[data-action="cut"]');
    var copyButton = contextMenuEl.querySelector('button[data-action="copy"]');
    if (cutButton) {
      cutButton.disabled = !hasSelection;
    }
    if (copyButton) {
      copyButton.disabled = !hasSelection;
    }
    contextMenuEl.classList.add("open");
    contextMenuEl.setAttribute("aria-hidden", "false");
    var rect = contextMenuEl.getBoundingClientRect();
    var left = Math.max(6, Math.min(x, window.innerWidth - rect.width - 6));
    var top = Math.max(6, Math.min(y, window.innerHeight - rect.height - 6));
    contextMenuEl.style.left = left + "px";
    contextMenuEl.style.top = top + "px";
  }

  window.mcEditor = {
    setDocument: function (path, text) {
      if (!editor) {
        pendingDocument = { path: path, text: text, mode: "json", resetBaseline: true };
        return;
      }
      applyJsonDocument(path, text, true);
    },
    setJsonDocument: function (path, text) {
      if (!editor) {
        pendingDocument = { path: path, text: text, mode: "json", resetBaseline: false };
        return;
      }
      applyJsonDocument(path, text, false);
    },
    setCompactDocument: function (path, text) {
      if (!editor) {
        pendingDocument = { path: path, text: text, mode: "compact", resetBaseline: false };
        return;
      }
      applyCompactDocument(path, text);
    },
    getText: function () {
      return editor ? editor.getValue() : "";
    },
    markSaved: function () {
      if (!editor) {
        return;
      }
      savedValue = editor.getValue();
      if (currentMode === "json") {
        jsonSavedValue = savedValue;
      }
      postStateNow();
    },
    nextUntranslated: function () {
      return nextUntranslated();
    },
    gotoFirstMarker: function () {
      return gotoFirstMarker();
    },
    focus: function () {
      if (editor) {
        editor.focus();
      }
    },
    layout: function () {
      if (editor) {
        editor.layout();
      }
    },
    selectAll: function () {
      selectAllText();
    },
    pasteText: function (text) {
      insertTextAtSelection(String(text == null ? "" : text));
    },
    copySelection: function () {
      runContextMenuAction("copy");
    },
    cutSelection: function () {
      runContextMenuAction("cut");
    },
    paste: function () {
      runContextMenuAction("paste");
    },
    showContextMenu: function (x, y) {
      showContextMenu(Number(x) || 0, Number(y) || 0);
    },
    getState: function () {
      return state;
    },
    getPath: function () {
      return documentPath;
    },
    getMode: function () {
      return currentMode;
    },
  };

  // Global Ctrl+S / Cmd+S works even when focus is outside the editor textarea.
  window.addEventListener(
    "keydown",
    function (event) {
      var mod = event.ctrlKey || event.metaKey;
      if (
        mod &&
        !event.shiftKey &&
        !event.altKey &&
        String(event.key || "").toLowerCase() === "s"
      ) {
        event.preventDefault();
        event.stopPropagation();
        requestSave();
      }
    },
    true
  );

  // Right-click inside Monaco opens a compact menu that uses Qt's clipboard
  // through the WebChannel bridge, so copy/paste works under every backend.
  document.addEventListener(
    "contextmenu",
    function (event) {
      var target = event.target;
      if (
        !editor ||
        !target ||
        !target.closest ||
        !target.closest(".monaco-editor")
      ) {
        event.preventDefault();
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      try {
        var info = editor.getTargetAtClientPoint(event.clientX, event.clientY);
        if (info && info.position) {
          var selection = editor.getSelection();
          if (!selection || selection.isEmpty() || !positionInSelection(selection, info.position)) {
            editor.setPosition(info.position);
          }
        }
      } catch (err) {
        // Ignore hit-testing errors; the menu still works with the cursor.
      }
      showContextMenu(event.clientX, event.clientY);
    },
    true
  );

  require.config({ paths: { vs: "vs" } });
  require(["vs/editor/editor.main"], function () {
    createEditor();
    connectBridge();
  });
})();
