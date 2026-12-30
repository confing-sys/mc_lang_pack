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
  var documentPath = "";
  var reportTimer = null;
  var targetDecorationIds = [];
  var errorDecorationIds = [];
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

  function postStateNow() {
    if (!editor) {
      return;
    }
    var text = editor.getValue();
    var analyzed = analyze(text);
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

  function applyDocument(path, text) {
    if (!editor) {
      return;
    }
    documentPath = String(path || "");
    savedValue = String(text == null ? "" : text);
    editor.setValue(savedValue);
    editor.setScrollPosition({ scrollTop: 0, scrollLeft: 0 });
    editor.setPosition({ lineNumber: 1, column: 1 });
    editor.revealLine(1);
    clearTargetDecoration();
    clearErrorDecoration();
    if (reportTimer !== null) {
      clearTimeout(reportTimer);
      reportTimer = null;
    }
    postStateNow();
    setTimeout(function () {
      if (editor) {
        editor.layout();
        editor.focus();
      }
    }, 30);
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
        applyDocument(pending.path, pending.text);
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
    if (pendingDocument) {
      var pending = pendingDocument;
      pendingDocument = null;
      applyDocument(pending.path, pending.text);
    } else {
      postStateNow();
    }
    setTimeout(function () {
      if (editor) {
        editor.layout();
      }
    }, 0);
  }

  window.mcEditor = {
    setDocument: function (path, text) {
      if (!editor) {
        pendingDocument = { path: path, text: text };
        return;
      }
      applyDocument(path, text);
    },
    getText: function () {
      return editor ? editor.getValue() : "";
    },
    markSaved: function () {
      if (!editor) {
        return;
      }
      savedValue = editor.getValue();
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
    getState: function () {
      return state;
    },
    getPath: function () {
      return documentPath;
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

  // Right-click inside Monaco: keep the browser's default WebEngine menu out of
  // the way. Monaco's own context menu is handled by the editor widget.
  window.addEventListener(
    "contextmenu",
    function (event) {
      if (event.target && event.target.closest && event.target.closest(".monaco-editor")) {
        return;
      }
      event.preventDefault();
    },
    true
  );

  require.config({ paths: { vs: "vs" } });
  require(["vs/editor/editor.main"], function () {
    createEditor();
    connectBridge();
  });
})();
