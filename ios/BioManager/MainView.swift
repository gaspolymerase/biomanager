import SwiftUI

/// BioManager full screen, with a Scan button for cage cards and an offline screen.
/// With no server (nil): a lab on this phone, on the offline screens the app
/// carries, with nothing to sync and nothing loaded from anywhere else.
struct MainView: View {
    let server: URL?
    var onChangeServer: () -> Void

    @StateObject private var page = LabPage()
    @State private var scanning = false
    @State private var scanForPage = false    // this scan goes back to the page that asked, not to a link
    @State private var notice: String?
    @State private var keyboardUp = false

    var body: some View {
        ZStack(alignment: .bottomTrailing) {
            LabWebView(server: server, page: page)
                .ignoresSafeArea(.container, edges: .bottom)

            if page.loading && page.progress < 1 {
                VStack {
                    ProgressView(value: page.progress).tint(.accentColor)
                    Spacer()
                }
            }

            if page.offline, let server {
                OfflineView(server: server, retry: page.reload, changeServer: onChangeServer)
            }

            if !page.offline && !keyboardUp && !page.pageHasScan {
                Button { scanForPage = false; startScan() } label: {
                    Image(systemName: "qrcode.viewfinder")
                        .font(.system(size: 22, weight: .semibold))
                        .foregroundStyle(.white)
                        .frame(width: 56, height: 56)
                        .background(Color.accentColor, in: Circle())
                        .shadow(color: .black.opacity(0.25), radius: 6, y: 3)
                }
                .accessibilityLabel("Scan a cage card")
                // Before walking into a facility with no signal: a fresh copy, or its screens now.
                // And Change server while the server answers (a lab that moved, or back to one).
                .contextMenu {
                    if server == nil {
                        // A lab on this phone: a server to move to, when the lab has one.
                        Button(action: onChangeServer) { Label("Connect to a lab server", systemImage: "server.rack") }
                    } else {
                        Button { getReady() } label: { Label("Get ready for the facility", systemImage: "arrow.down.circle") }
                        Button { if !page.openOffline() { notice = noCopy } } label: {
                            Label("Work offline", systemImage: "wifi.slash")
                        }
                        Button(action: onChangeServer) { Label("Change server", systemImage: "server.rack") }
                    }
                }
                .padding(20)
            }
        }
        .modifier(KeepFresh(on: server != nil))
        .sheet(isPresented: $scanning) {
            NavigationStack {
                QRScanner { value in
                    scanning = false
                    if scanForPage {
                        scanForPage = false
                        page.deliverScan(value)
                    } else {
                        open(scanned: value)
                    }
                }
                .ignoresSafeArea()
                .navigationTitle("Scan a cage card")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { scanning = false } } }
            }
        }
        .sheet(item: Binding(get: { page.download.map(SharedFile.init) }, set: { _ in page.download = nil })) { file in
            ShareSheet(items: [file.url])
        }
        .alert(notice ?? "", isPresented: Binding(get: { notice != nil }, set: { if !$0 { notice = nil } })) {
            Button("OK", role: .cancel) {}
        }
        // Change server on the offline screens: a lab that moved is followed from there too.
        .onChange(of: page.askedForSetup) { wanted in
            guard wanted else { return }
            page.askedForSetup = false
            onChangeServer()
        }
        .onChange(of: page.scanForPage) { wanted in
            guard wanted else { return }
            page.scanForPage = false
            scanForPage = true
            startScan()
        }
        .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillShowNotification)) { _ in keyboardUp = true }
        .onReceive(NotificationCenter.default.publisher(for: UIResponder.keyboardWillHideNotification)) { _ in keyboardUp = false }
    }

    private func startScan() {
        if QRScanner.isAvailable {
            scanning = true
        } else {
            notice = "Scanning needs a camera this iPhone lets BioManager use. The Camera app can scan cage cards too."
        }
    }

    private let noCopy = "This phone has no copy of the lab yet. Open BioManager once with a signal, signed in, and it keeps one."

    private func getReady() {
        Task {
            let status = await OfflineStore.shared.sync()
            if (status["has_copy"] as? Bool) == true && (status["online"] as? Bool) == true {
                notice = "Ready: this phone has a fresh copy of the lab to work on without a signal."
            } else {
                notice = (status["error"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? noCopy
            }
        }
    }

    private func open(scanned value: String) {
        // The offline screens (and a lab on this phone) open the card themselves.
        guard let server, !page.usingOffline else {
            page.deliverScan(value)
            return
        }
        guard let url = URL(string: value.trimmingCharacters(in: .whitespacesAndNewlines)), url.host != nil else {
            notice = "That code isn't a BioManager link."
            return
        }
        if Server.owns(url, server: server) {
            page.load(url)
        } else {
            notice = "That code is for a different server: \(url.host ?? value)"
        }
    }
}

/// This phone's copy of the facility stays fresh while the app is open
/// (a lab on this phone has nothing to catch up with).
private struct KeepFresh: ViewModifier {
    let on: Bool

    func body(content: Content) -> some View {
        if on {
            content.onReceive(Timer.publish(every: 15 * 60, on: .main, in: .common).autoconnect()) { _ in
                Task { await OfflineStore.shared.sync() }
            }
        } else {
            content
        }
    }
}

struct OfflineView: View {
    let server: URL
    var retry: () -> Void
    var changeServer: () -> Void

    var body: some View {
        VStack(spacing: 14) {
            Image(systemName: "wifi.exclamationmark")
                .font(.system(size: 40))
                .foregroundStyle(.secondary)
            Text("Can't reach the lab server").font(.title2.bold())
            Text("Couldn't reach \(server.host ?? server.absoluteString). Check the address, and that your phone is on the lab's network or VPN.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
            Button("Try again", action: retry)
                .buttonStyle(.borderedProminent)
                .buttonBorderShape(.capsule)
                .padding(.top, 8)
            Button("Change server", action: changeServer)
        }
        .padding(32)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color(.systemBackground))
    }
}

struct SharedFile: Identifiable {
    let url: URL
    var id: URL { url }
}

struct ShareSheet: UIViewControllerRepresentable {
    let items: [Any]
    func makeUIViewController(context: Context) -> UIActivityViewController {
        UIActivityViewController(activityItems: items, applicationActivities: nil)
    }
    func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
}
