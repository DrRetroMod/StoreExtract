// StoreExtract.app: a native macOS window around StoreExtract.
//
// It starts the local engine (Resources/run.sh, which runs the Python app on
// 127.0.0.1 with a per-launch token) and shows its interface in a native
// window (WKWebView), with no browser involved. Folder and file choosers are
// native panels, files dropped on the window are added as inputs, and
// quitting the app stops the engine. Engine output goes to
// ~/Library/Logs/StoreExtract.log.
import Cocoa
import WebKit

final class DropWebView: WKWebView {
    var onDrop: (([String]) -> Void)?

    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation {
        return fileURLs(sender).isEmpty ? super.draggingEntered(sender) : .copy
    }
    override func draggingUpdated(_ sender: NSDraggingInfo) -> NSDragOperation {
        return fileURLs(sender).isEmpty ? super.draggingUpdated(sender) : .copy
    }
    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        let urls = fileURLs(sender)
        if urls.isEmpty { return super.performDragOperation(sender) }
        onDrop?(urls.map { $0.path })
        return true
    }
    private func fileURLs(_ info: NSDraggingInfo) -> [URL] {
        let opts: [NSPasteboard.ReadingOptionKey: Any] = [.urlReadingFileURLsOnly: true]
        return (info.draggingPasteboard.readObjects(forClasses: [NSURL.self], options: opts) as? [URL]) ?? []
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate,
                         WKScriptMessageHandlerWithReply {
    var child: Process?
    var url: URL?
    var quitting = false
    var log: FileHandle?
    var logPath = ""
    var buffer = ""
    var tail = ""
    var window: NSWindow!
    var web: DropWebView!

    func applicationDidFinishLaunching(_ note: Notification) {
        buildMenu()
        buildWindow()
        start()
    }

    // MARK: engine

    func start() {
        let fm = FileManager.default
        let logs = fm.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs")
        try? fm.createDirectory(at: logs, withIntermediateDirectories: true)
        logPath = logs.appendingPathComponent("StoreExtract.log").path
        fm.createFile(atPath: logPath, contents: nil)
        log = FileHandle(forWritingAtPath: logPath)

        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/bash")
        p.arguments = [Bundle.main.resourcePath! + "/run.sh", "--no-browser"]
        var env = ProcessInfo.processInfo.environment
        env["ROMEXTRACTOR_APP"] = "1"
        env["PYTHONUNBUFFERED"] = "1"
        p.environment = env
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = pipe
        pipe.fileHandleForReading.readabilityHandler = { [weak self] h in
            let d = h.availableData
            if d.isEmpty { h.readabilityHandler = nil; return }
            DispatchQueue.main.async { self?.received(d) }
        }
        p.terminationHandler = { [weak self] proc in
            DispatchQueue.main.async { self?.ended(proc.terminationStatus) }
        }
        do {
            try p.run()
            child = p
        } catch {
            fail("Couldn't start StoreExtract: \(error.localizedDescription)")
        }
    }

    func received(_ d: Data) {
        log?.write(d)
        let s = String(decoding: d, as: UTF8.self)
        buffer += s
        tail = String((tail + s).suffix(4000))
        while let r = buffer.range(of: "\n") {
            let line = String(buffer[..<r.lowerBound])
            buffer.removeSubrange(..<r.upperBound)
            if let m = line.range(of: "http://127.0.0.1:"),
               let u = URL(string: String(line[m.lowerBound...]).trimmingCharacters(in: .whitespaces)) {
                let first = url == nil
                url = u
                if first { web.load(URLRequest(url: u)) }   // after a restart the page reloads itself
            }
        }
    }

    func ended(_ status: Int32) {
        if quitting { return }
        var msg = "StoreExtract stopped unexpectedly (code \(status)).\n\nDetails are in \(logPath)."
        if url == nil && (tail.contains("xcode-select") || tail.contains("developer tools") || tail.contains("No such file")) {
            msg = "StoreExtract needs Python 3, which comes with Apple's Command Line Tools.\n\nInstall them when macOS offers to (or run 'xcode-select --install' in Terminal), then open StoreExtract again."
        }
        fail(msg)
    }

    func fail(_ msg: String) {
        NSApp.activate(ignoringOtherApps: true)
        let a = NSAlert()
        a.messageText = "StoreExtract"
        a.informativeText = msg
        a.alertStyle = .warning
        a.runModal()
        quitting = true
        NSApp.terminate(nil)
    }

    func applicationWillTerminate(_ note: Notification) {
        quitting = true
        if let c = child, c.isRunning {
            c.terminate()
            let deadline = Date().addingTimeInterval(3)
            while c.isRunning && Date() < deadline { usleep(50_000) }
            if c.isRunning { kill(c.processIdentifier, SIGKILL) }
        }
    }

    // MARK: window

    func buildWindow() {
        let cfg = WKWebViewConfiguration()
        cfg.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "romextract")
        cfg.userContentController.addUserScript(WKUserScript(
            source: "window.ROMEXTRACT_NATIVE = true; document.documentElement.classList.add('native');",
            injectionTime: .atDocumentStart, forMainFrameOnly: true))
        web = DropWebView(frame: .zero, configuration: cfg)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.setValue(false, forKey: "drawsBackground")   // no white flash before the page paints
        web.onDrop = { [weak self] paths in self?.addInputs(paths) }

        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1280, height: 860),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "StoreExtract"
        window.minSize = NSSize(width: 820, height: 560)
        window.contentView = web
        window.isReleasedWhenClosed = false
        window.center()
        window.setFrameAutosaveName("StoreExtractMain")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func addInputs(_ paths: [String]) {
        guard let data = try? JSONSerialization.data(withJSONObject: paths),
              let json = String(data: data, encoding: .utf8) else { return }
        web.evaluateJavaScript("window.nativeAddInputs && window.nativeAddInputs(\(json))")
    }

    @objc func showWindow() {
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc func reload() { web.reload() }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        showWindow()
        return false
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    // MARK: native choosers (window.webkit.messageHandlers.romextract.postMessage)

    func userContentController(_ ucc: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?, String?) -> Void) {
        guard let body = message.body as? [String: Any], body["op"] as? String == "pick" else {
            replyHandler(nil, "unknown request"); return
        }
        let kind = body["kind"] as? String ?? "folder"
        let panel = NSOpenPanel()
        panel.message = body["prompt"] as? String ?? "Choose"
        panel.canChooseDirectories = kind == "folder" || kind == "any"
        panel.canChooseFiles = kind != "folder"
        panel.allowsMultipleSelection = kind == "files" || kind == "any"
        panel.canCreateDirectories = kind == "folder"
        panel.beginSheetModal(for: window) { resp in
            replyHandler(resp == .OK ? panel.urls.map { $0.path } : [], nil)
        }
    }

    // MARK: web view behaviour

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let u = action.request.url else { return decisionHandler(.cancel) }
        if u.host == "127.0.0.1" && u.port == url?.port { return decisionHandler(.allow) }
        if u.scheme == "about" { return decisionHandler(.allow) }
        if u.isFileURL { addInputs([u.path]); return decisionHandler(.cancel) }
        if u.scheme == "http" || u.scheme == "https" { NSWorkspace.shared.open(u) }   // links open in your browser
        decisionHandler(.cancel)
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let u = action.request.url, u.scheme == "http" || u.scheme == "https" { NSWorkspace.shared.open(u) }
        return nil
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { webView.reload() }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let a = NSAlert()
        a.messageText = message
        a.beginSheetModal(for: window) { _ in completionHandler() }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let a = NSAlert()
        a.messageText = message
        a.addButton(withTitle: "OK")
        a.addButton(withTitle: "Cancel")
        a.beginSheetModal(for: window) { r in completionHandler(r == .alertFirstButtonReturn) }
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String,
                 defaultText: String?, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping (String?) -> Void) {
        let a = NSAlert()
        a.messageText = prompt
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 360, height: 24))
        field.stringValue = defaultText ?? ""
        a.accessoryView = field
        a.addButton(withTitle: "OK")
        a.addButton(withTitle: "Cancel")
        a.window.initialFirstResponder = field
        a.beginSheetModal(for: window) { r in completionHandler(r == .alertFirstButtonReturn ? field.stringValue : nil) }
    }

    // MARK: menus

    func buildMenu() {
        let main = NSMenu()
        func menu(_ title: String, _ items: [NSMenuItem]) {
            let top = NSMenuItem()
            let m = NSMenu(title: title)
            items.forEach { m.addItem($0) }
            top.submenu = m
            main.addItem(top)
        }
        func item(_ t: String, _ a: Selector, _ k: String, _ target: AnyObject? = nil,
                  _ mods: NSEvent.ModifierFlags = .command) -> NSMenuItem {
            let i = NSMenuItem(title: t, action: a, keyEquivalent: k)
            i.keyEquivalentModifierMask = mods
            i.target = target
            return i
        }
        menu("StoreExtract", [
            item("About StoreExtract", #selector(NSApplication.orderFrontStandardAboutPanel(_:)), ""),
            .separator(),
            item("Hide StoreExtract", #selector(NSApplication.hide(_:)), "h"),
            item("Hide Others", #selector(NSApplication.hideOtherApplications(_:)), "h", nil, [.command, .option]),
            item("Show All", #selector(NSApplication.unhideAllApplications(_:)), ""),
            .separator(),
            item("Quit StoreExtract", #selector(NSApplication.terminate(_:)), "q"),
        ])
        menu("Edit", [
            item("Undo", Selector(("undo:")), "z"),
            item("Redo", Selector(("redo:")), "z", nil, [.command, .shift]),
            .separator(),
            item("Cut", #selector(NSText.cut(_:)), "x"),
            item("Copy", #selector(NSText.copy(_:)), "c"),
            item("Paste", #selector(NSText.paste(_:)), "v"),
            item("Select All", #selector(NSText.selectAll(_:)), "a"),
        ])
        menu("View", [
            item("Reload", #selector(reload), "r", self),
            .separator(),
            item("Enter Full Screen", #selector(NSWindow.toggleFullScreen(_:)), "f", nil, [.command, .control]),
        ])
        let windowMenu = [
            item("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"),
            item("Zoom", #selector(NSWindow.performZoom(_:)), ""),
            item("Close", #selector(NSWindow.performClose(_:)), "w"),
            .separator(),
            item("StoreExtract", #selector(showWindow), "1", self),
        ]
        menu("Window", windowMenu)
        NSApp.mainMenu = main
        NSApp.windowsMenu = main.items.last?.submenu
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
