import SwiftUI

/// Asks for the lab server's address and checks it is a BioManager server before saving it.
/// As Change server, it can be cancelled, and asks first before leaving changes behind.
/// Or, with no server, a lab on this phone (Start a lab on this phone, or Open this
/// phone's lab once there is one).
struct SetupView: View {
    var onConnected: (URL) -> Void
    var onLocal: () -> Void
    var onCancel: (() -> Void)? = nil

    @State private var address = Server.saved?.absoluteString ?? ""
    @State private var checking = false
    @State private var problem: String?
    @State private var leaving: Leaving?
    @State private var hasLocal = OfflineStore.shared.hasLocalLab
    @FocusState private var focused: Bool

    /// Changes waiting for the old server, which the new one can't take.
    struct Leaving {
        let to: URL
        let from: URL
        let waiting: Int
    }

    var body: some View {
        NavigationStack { form }
    }

    private var form: some View {
        ScrollView {
            VStack(spacing: 18) {
                Image("Logo")
                    .resizable()
                    .frame(width: 88, height: 88)
                    .clipShape(RoundedRectangle(cornerRadius: 20, style: .continuous))
                    .padding(.top, 48)
                    .accessibilityHidden(true)

                Text("Connect to your lab")
                    .font(.title.bold())

                Text("BioManager on your iPhone opens your lab's BioManager server. Ask your lab's BioManager admin for its address.")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)

                TextField("biomanager.example.edu", text: $address)
                    .textContentType(.URL)
                    .keyboardType(.URL)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .submitLabel(.go)
                    .focused($focused)
                    .onSubmit(connect)
                    .padding(.horizontal, 14)
                    .frame(height: 50)
                    .background(Color(.secondarySystemBackground), in: RoundedRectangle(cornerRadius: 12))
                    .padding(.top, 8)

                if let problem {
                    Text(problem)
                        .font(.footnote)
                        .foregroundStyle(.red)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }

                Button(action: connect) {
                    HStack {
                        if checking { ProgressView().tint(.white) }
                        Text(checking ? "Checking…" : "Connect").bold()
                    }
                    .frame(maxWidth: .infinity, minHeight: 50)
                }
                .buttonStyle(.borderedProminent)
                .buttonBorderShape(.capsule)
                .disabled(checking)

                Divider().padding(.top, 16)

                Text("No server? Keep your lab on this phone instead: its cages, mice, fish and vials stay here and are sent nowhere. Export sheets moves it to a computer or server later.")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)

                Button(action: useLocal) {
                    Text(hasLocal ? "Open this phone's lab" : "Start a lab on this phone")
                        .bold()
                        .frame(maxWidth: .infinity, minHeight: 50)
                }
                .buttonStyle(.bordered)
                .buttonBorderShape(.capsule)
                .disabled(checking)

                Text("Using the BioManager desktop app on your own computer? That copy only works on that computer. To share one lab between a computer and phones, your lab needs a BioManager server.")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
                    .padding(.top, 24)
            }
            .padding(.horizontal, 28)
            .frame(maxWidth: 520)
            .frame(maxWidth: .infinity)
        }
        .scrollDismissesKeyboard(.interactively)
        // No keyboard at first: it would cover the other choice, a lab on this phone.
        .onAppear { if onCancel != nil { focused = true } }
        .toolbar {
            if let onCancel {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel", action: onCancel) }
            }
        }
        .toolbar(onCancel == nil ? .hidden : .visible, for: .navigationBar)
        .alert(leaving.map(Self.title) ?? "", isPresented: Binding(get: { leaving != nil }, set: { if !$0 { leaving = nil } }),
               presenting: leaving) { gone in
            Button("Change server") { use(gone.to) }
            Button("Cancel", role: .cancel) {}
        } message: { gone in
            Text("\(Self.place(gone.to)) doesn't know this phone, so they can't go there. "
                 + "They stay on this phone, and go to \(Self.place(gone.from)) if you change back to it.")
        }
    }

    /// An address as people read it: its host, and its port when it has one.
    private static func place(_ url: URL) -> String {
        guard let host = url.host else { return url.absoluteString }
        return url.port.map { "\(host):\($0)" } ?? host
    }

    private static func title(_ gone: Leaving) -> String {
        gone.waiting == 1 ? "1 change made offline hasn't reached the lab"
                          : "\(gone.waiting) changes made offline haven't reached the lab"
    }

    private func connect() {
        guard !checking else { return }  // Return and the button can both arrive
        guard let url = Server.normalise(address) else {
            problem = "Type your lab server's address."
            return
        }
        problem = nil
        checking = true
        Task {
            do {
                try await Server.probe(url)
                // Changes still waiting go along when the new address is the same lab;
                // otherwise ask before leaving them behind.
                let waiting = OfflineStore.shared.queue().count
                if let old = Server.saved, old != url, waiting > 0, !(await OfflineStore.shared.follow(to: url)) {
                    checking = false
                    leaving = Leaving(to: url, from: old, waiting: waiting)
                    return
                }
                checking = false
                use(url)
            } catch {
                checking = false
                problem = error.localizedDescription
            }
        }
    }

    private func use(_ url: URL) {
        Server.saved = url
        Server.setLocal(false)   // the phone's own lab stays, to come back to
        onConnected(url)
    }

    /// A lab on this phone: no server, nothing sent anywhere.
    private func useLocal() {
        Server.setLocal(true)
        onLocal()
    }
}
