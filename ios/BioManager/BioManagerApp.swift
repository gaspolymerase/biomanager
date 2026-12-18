import BackgroundTasks
import SwiftUI

/// BioManager for iPhone and iPad: a companion for the lab's BioManager server.
/// The first launch asks for the server's address; after that it opens straight
/// into BioManager. Change server, on the screen shown when the server
/// cannot be reached and on the offline screens, points it somewhere else.
/// Or a lab on this phone, with no server (Server.isLocal): chosen on the setup
/// screen, it opens straight into the phone's lab after that.
@main
struct BioManagerApp: App {
    /// What the app shows: the setup screen, the lab server's BioManager, or this phone's lab.
    enum Screen: Hashable {
        case setup, server(URL), phone
    }

    @State private var screen: Screen = BioManagerApp.firstScreen()
    @Environment(\.scenePhase) private var phase

    init() {
        // This phone's copy of the facility stays fresh (OfflineStore): when the
        // network comes back, and in the background when iOS allows.
        OfflineStore.shared.start()
        BGTaskScheduler.shared.register(forTaskWithIdentifier: OfflineStore.refreshTask, using: nil) { task in
            BioManagerApp.scheduleRefresh()
            let work = Task {
                await OfflineStore.shared.sync()
                task.setTaskCompleted(success: true)
            }
            task.expirationHandler = { work.cancel() }
        }
    }

    static func firstScreen() -> Screen {
        if Server.isLocal { return .phone }
        return Server.saved.map(Screen.server) ?? .setup
    }

    static func scheduleRefresh() {
        let request = BGAppRefreshTaskRequest(identifier: OfflineStore.refreshTask)
        request.earliestBeginDate = Date(timeIntervalSinceNow: 60 * 60)
        try? BGTaskScheduler.shared.submit(request)
    }

    var body: some Scene {
        WindowGroup {
            Group {
                switch screen {
                case .server(let server):
                    MainView(server: server) { screen = .setup }
                        .id(screen)   // a new server starts a fresh page
                case .phone:
                    MainView(server: nil) { screen = .setup }
                        .id(screen)
                case .setup:
                    // Change server: Cancel goes back to the server it has, or to this phone's lab.
                    SetupView(onConnected: { url in
                        screen = .server(url)
                        Task { await OfflineStore.shared.sync() }   // what came along from the old address
                    }, onLocal: {
                        screen = .phone
                    }, onCancel: BioManagerApp.firstScreen() == .setup ? nil : { screen = BioManagerApp.firstScreen() })
                }
            }
            .tint(Color.accentColor)
            .onChange(of: phase) { now in
                if now == .active { Task { await OfflineStore.shared.sync() } }
                if now == .background && !Server.isLocal { BioManagerApp.scheduleRefresh() }
            }
        }
    }
}
