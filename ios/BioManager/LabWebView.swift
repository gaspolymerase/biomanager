import SwiftUI
import UniformTypeIdentifiers
import WebKit

/// What the main screen needs to know about the page, and a handle to steer it.
@MainActor
final class LabPage: ObservableObject {
    @Published var progress: Double = 0
    @Published var loading = false
    @Published var offline = false
    @Published var download: URL?          // a finished download, to hand to the share sheet
    @Published var scanForPage = false     // the page (bench mode) asked for the scanner
    @Published var pageHasScan = false     // the page shows a Scan of its own (its phone tab bar)
    @Published var usingOffline = false    // the offline screens, on this phone's copy (OfflineStore)
    @Published var askedForSetup = false   // the offline screens' Change server
    weak var webView: WKWebView?

    /// What the scanner read, handed to the page that asked (window.bmScanned).
    func deliverScan(_ value: String) {
        guard let data = try? JSONSerialization.data(withJSONObject: [value]),
              let json = String(data: data, encoding: .utf8) else { return }
        webView?.evaluateJavaScript("window.bmScanned && window.bmScanned(\(json)[0])")
    }

    func load(_ url: URL) {
        offline = false
        webView?.load(URLRequest(url: url))
    }

    /// The offline screens the app carries (app/static/offline/), working on
    /// this phone's copy of the facility. False when there is no copy yet.
    @discardableResult
    func openOffline() -> Bool {
        guard OfflineStore.shared.hasCopy,
              let index = Bundle.main.url(forResource: "index", withExtension: "html", subdirectory: "offline")
        else { return false }
        offline = false
        usingOffline = true
        webView?.loadFileURL(index, allowingReadAccessTo: index.deletingLastPathComponent())
        return true
    }

    /// A lab on this phone: the same screens the app carries, on the phone's own
    /// lab (OfflineStore.localLab), with no copy or server needed.
    func openPhoneLab() {
        guard let index = Bundle.main.url(forResource: "index", withExtension: "html", subdirectory: "offline") else { return }
        offline = false
        usingOffline = true
        webView?.loadFileURL(index, allowingReadAccessTo: index.deletingLastPathComponent())
    }

    func reload() {
        offline = false
        guard webView?.url == nil else { webView?.reload(); return }
        if Server.isLocal { openPhoneLab() } else if let server = Server.saved { load(server) }
    }
}

/// The lab server's BioManager, full screen. Links to the server stay in the
/// app; anything else opens in Safari. Uploads use the system picker (built
/// into WKWebView); downloads go to the share sheet.
///
/// With no server (nil): a lab on this phone, whose screens are the offline
/// screens the app carries, and nothing is loaded from anywhere else.
struct LabWebView: UIViewRepresentable {
    let server: URL?
    @ObservedObject var page: LabPage

    func makeCoordinator() -> Coordinator { Coordinator(server: server, page: page) }

    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .default()      // stay signed in between launches
        config.allowsInlineMediaPlayback = true
        // Bench mode asks for the scanner: window.webkit.messageHandlers.bmScan.postMessage("scan").
        config.userContentController.add(context.coordinator, name: "bmScan")
        // The offline screens reach this phone's copy: window.webkit.messageHandlers.bmStore.
        config.userContentController.add(context.coordinator, name: "bmStore")
        let web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = context.coordinator
        web.uiDelegate = context.coordinator
        web.allowsBackForwardNavigationGestures = true
        web.customUserAgent = nil
        let version = Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "0"
        web.evaluateJavaScript("navigator.userAgent") { result, _ in
            if let agent = result as? String { web.customUserAgent = agent + " BioManagerIOS/" + version }
        }
        let refresh = UIRefreshControl()
        refresh.addTarget(context.coordinator, action: #selector(Coordinator.pulled(_:)), for: .valueChanged)
        web.scrollView.refreshControl = refresh
        context.coordinator.observe(web)
        page.webView = web
        if let server { web.load(URLRequest(url: server)) } else { page.openPhoneLab() }
        return web
    }

    func updateUIView(_ web: WKWebView, context: Context) {}

    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate, WKScriptMessageHandler {
        let server: URL?
        let page: LabPage
        private var progressWatch: NSKeyValueObservation?
        private var downloads: [WKDownload: URL] = [:]
        private var picking: BackupPicker?     // Restore's document picker, while it is open

        init(server: URL?, page: LabPage) {
            self.server = server
            self.page = page
        }

        /// Whether a link belongs to the lab server (a lab on this phone has none).
        private func ours(_ url: URL) -> Bool {
            server.map { Server.owns(url, server: $0) } ?? false
        }

        /// Where the web view starts again: the server's BioManager, or this phone's lab.
        @MainActor
        private func home(_ webView: WKWebView) {
            if let server { webView.load(URLRequest(url: server)) } else { page.openPhoneLab() }
        }

        /// Only the lab server's own pages may open the scanner. A page with the
        /// phone tab bar says "page-has-scan": it has a Scan of its own, which asks
        /// for the scanner here, so the app's floating button stays hidden.
        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
            if message.name == "bmStore" { return storeCall(message) }
            guard message.name == "bmScan", let server, message.frameInfo.securityOrigin.host == server.host else { return }
            let hasOwn = (message.body as? String) == "page-has-scan"
            Task { @MainActor in
                if hasOwn { page.pageHasScan = true } else { page.scanForPage = true }
            }
        }

        /// What the offline screens ask of this phone's copy (only the screens the
        /// app carries, from its own files): answered with window.BMStoreReply.
        private func storeCall(_ message: WKScriptMessage) {
            guard message.frameInfo.securityOrigin.protocol == "file",
                  let text = message.body as? String, let data = text.data(using: .utf8),
                  let call = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
                  let id = call["id"] as? Int, let name = call["name"] as? String,
                  let web = message.webView else { return }
            Task {
                var ok = true
                var value: [String: Any] = [:]
                do {
                    value = try await answer(name, call["arg"], web: web)
                } catch {
                    ok = false
                    value = ["error": error.localizedDescription]
                }
                let json = (try? JSONSerialization.data(withJSONObject: ["v": value]))
                    .flatMap { String(data: $0, encoding: .utf8) } ?? "{\"v\":null}"
                await MainActor.run {
                    web.evaluateJavaScript("window.BMStoreReply(\(id), \(ok), (\(json)).v)")
                }
            }
        }

        /// One call of the offline screens. A lab on this phone (Server.isLocal) has
        /// its own lab instead of the server's copy, and no queue.
        private func answer(_ name: String, _ arg: Any?, web: WKWebView) async throws -> [String: Any] {
            let store = OfflineStore.shared
            let local = Server.isLocal
            switch name {
            case "load":
                if local {
                    let lab: Any = store.localLab().map { $0 as Any } ?? NSNull()
                    return ["snapshot": lab, "queue": [Any](), "status": ["local": true]]
                }
                let snap: Any = store.snapshot().map { $0 as Any } ?? NSNull()
                return ["snapshot": snap, "queue": store.queue(), "status": store.status()]
            case "save":
                guard local else { throw OfflineStore.refusal("not a lab on this phone") }
                try store.saveLab(arg)
                return ["ok": true]
            case "export":
                let files = try store.stage((arg as? [String: Any])?["files"])
                return ["ok": true, "saved": await share(files, from: web)]
            case "restore":
                guard let url = await pickBackup(from: web) else { return ["cancelled": true] }
                return ["text": try store.readBackup(url)]
            case "add":
                guard !local else { throw OfflineStore.refusal("a lab on this phone keeps no queue") }
                let waiting = try store.add(arg as? [String: Any] ?? [:])
                return ["ok": true, "waiting": waiting]
            case "sync":
                if local { return ["ok": true, "status": ["local": true]] }
                return ["ok": true, "status": await store.sync()]
            case "status":
                if local { return ["online": false, "store": ["local": true]] }
                let online = await store.reachable()
                return ["online": online, "store": store.status()]
            case "strings":
                return store.strings()
            case "online":
                if let server {
                    await MainActor.run {
                        page.usingOffline = false
                        page.load(server)
                    }
                }
                return [:]
            case "change_server":
                await MainActor.run { page.askedForSetup = true }
                return [:]
            default:
                throw OfflineStore.refusal("unknown call")
            }
        }

        /// Export sheets and Back up: the share sheet (Save to Files, AirDrop, Mail…).
        /// How many files were handed over: none when it was closed without.
        @MainActor
        private func share(_ files: [URL], from web: WKWebView) async -> Int {
            guard !files.isEmpty, let top = web.window?.rootViewController?.topMost else { return 0 }
            return await withCheckedContinuation { done in
                var answered = false
                let sheet = UIActivityViewController(activityItems: files, applicationActivities: nil)
                sheet.popoverPresentationController?.sourceView = web
                sheet.popoverPresentationController?.sourceRect = CGRect(x: web.bounds.midX, y: web.bounds.maxY - 80,
                                                                         width: 1, height: 1)
                sheet.completionWithItemsHandler = { _, completed, _, _ in
                    guard !answered else { return }
                    answered = true
                    if let folder = files.first?.deletingLastPathComponent() {
                        try? FileManager.default.removeItem(at: folder)
                    }
                    done.resume(returning: completed ? files.count : 0)
                }
                top.present(sheet, animated: true)
            }
        }

        /// Restore: the backup its person picks (a copy of it), or nil when they pick none.
        @MainActor
        private func pickBackup(from web: WKWebView) async -> URL? {
            guard let top = web.window?.rootViewController?.topMost else { return nil }
            return await withCheckedContinuation { done in
                let chooser = UIDocumentPickerViewController(forOpeningContentTypes: [.json, .data, .item], asCopy: true)
                chooser.allowsMultipleSelection = false
                let picker = BackupPicker { [weak self] url in
                    self?.picking = nil
                    done.resume(returning: url)
                }
                picking = picker
                chooser.delegate = picker
                top.present(chooser, animated: true)
            }
        }

        func observe(_ web: WKWebView) {
            progressWatch = web.observe(\.estimatedProgress, options: .new) { [weak self] web, _ in
                Task { @MainActor in self?.page.progress = web.estimatedProgress }
            }
        }

        @objc func pulled(_ control: UIRefreshControl) {
            Task { @MainActor in
                page.reload()
                control.endRefreshing()
            }
        }

        // Links: the server's stay here, everything else goes to Safari.
        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            guard let url = action.request.url else { return decisionHandler(.cancel) }
            if url.isFileURL {          // the offline screens the app carries
                return decisionHandler(.allow)
            }
            if url.scheme == "about" || url.scheme == "blob" || url.scheme == "data" || ours(url) {
                return decisionHandler(action.shouldPerformDownload ? .download : .allow)
            }
            UIApplication.shared.open(url)
            decisionHandler(.cancel)
        }

        // A CSV export or a backup zip: download it instead of showing it.
        func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                     decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
            let disposition = (response.response as? HTTPURLResponse)?
                .value(forHTTPHeaderField: "Content-Disposition") ?? ""
            decisionHandler(disposition.lowercased().hasPrefix("attachment") || !response.canShowMIMEType
                            ? .download : .allow)
        }

        func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
            download.delegate = self
        }

        func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
            download.delegate = self
        }

        func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                      suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
            let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
            try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            let destination = folder.appendingPathComponent(suggestedFilename)
            downloads[download] = destination
            completionHandler(destination)
        }

        func downloadDidFinish(_ download: WKDownload) {
            let file = downloads.removeValue(forKey: download)
            Task { @MainActor in page.download = file }
        }

        func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
            downloads.removeValue(forKey: download)
        }

        func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
            Task { @MainActor in
                page.loading = true
                page.pageHasScan = false   // each page says again
            }
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            let onServer = webView.url.map(ours) ?? false
            Task { @MainActor in
                page.loading = false
                page.offline = false
                page.usingOffline = webView.url?.isFileURL == true
                // Signed in through the page: this phone gets its own device token to sync with.
                if onServer { OfflineStore.shared.registerIfNeeded(webView) }
            }
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            failed(webView, error)
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            failed(webView, error)
        }

        /// Only a server that cannot be reached shows the offline screen;
        /// anything else (a cancelled load, a form page that cannot be shown
        /// again) just starts over at home.
        private func failed(_ webView: WKWebView, _ error: Error) {
            let code = (error as? URLError)?.code
            Task { @MainActor in page.loading = false }
            switch code {
            case .cancelled?:
                return
            case .notConnectedToInternet?, .cannotFindHost?, .cannotConnectToHost?, .timedOut?,
                 .networkConnectionLost?, .dnsLookupFailed?, .secureConnectionFailed?,
                 .serverCertificateUntrusted?, .serverCertificateHasUnknownRoot?:
                // With a copy of the facility, the offline screens; without, "can't reach".
                Task { @MainActor in if !page.openOffline() { page.offline = true } }
            default:
                if (error as NSError).domain == "WebKitErrorDomain" { return }  // e.g. a download took over
                Task { @MainActor in home(webView) }
            }
        }

        // window.open / target=_blank to the server: open it here.
        func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                     for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
            if let url = action.request.url {
                if ours(url) { webView.load(action.request) } else { UIApplication.shared.open(url) }
            }
            return nil
        }

        // The app's confirm() prompts ("Sac 3 mice?").
        func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                     initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
            present(message: message, buttons: [("Cancel", .cancel, false), ("OK", .default, true)], webView: webView,
                    completion: completionHandler)
        }

        func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                     initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
            present(message: message, buttons: [("OK", .default, true)], webView: webView) { _ in completionHandler() }
        }

        private func present(message: String, buttons: [(String, UIAlertAction.Style, Bool)], webView: WKWebView,
                             completion: @escaping (Bool) -> Void) {
            guard let top = webView.window?.rootViewController?.topMost else { return completion(false) }
            let alert = UIAlertController(title: nil, message: message, preferredStyle: .alert)
            for (title, style, value) in buttons {
                alert.addAction(UIAlertAction(title: title, style: style) { _ in completion(value) })
            }
            top.present(alert, animated: true)
        }
    }
}

/// Restore's document picker answers once: the file picked, or nil.
final class BackupPicker: NSObject, UIDocumentPickerDelegate {
    private var answer: ((URL?) -> Void)?

    init(_ answer: @escaping (URL?) -> Void) {
        self.answer = answer
    }

    func documentPicker(_ controller: UIDocumentPickerViewController, didPickDocumentsAt urls: [URL]) {
        answer?(urls.first)
        answer = nil
    }

    func documentPickerWasCancelled(_ controller: UIDocumentPickerViewController) {
        answer?(nil)
        answer = nil
    }
}

extension UIViewController {
    var topMost: UIViewController { presentedViewController?.topMost ?? self }
}
