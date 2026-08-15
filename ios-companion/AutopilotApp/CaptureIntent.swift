import AppIntents

struct CaptureTaskIntent: AppIntent {
    static let title: LocalizedStringResource = "Capture an Autopilot task"
    static let description = IntentDescription("Save an obligation immediately and let Autopilot schedule it.")
    static let openAppWhenRun = false

    @Parameter(title: "What do you need to do?")
    var text: String

    func perform() async throws -> some IntentResult & ProvidesDialog {
        guard CompanionKeychain.readToken() != nil else {
            return .result(dialog: "Pair the Autopilot companion first.")
        }
        _ = try await AutopilotAPI.shared.capture(text, source: "voice")
        return .result(dialog: "Captured. Autopilot will find the time.")
    }
}

struct AutopilotShortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(
            intent: CaptureTaskIntent(),
            phrases: [
                "Capture in \(.applicationName)",
                "Add a task to \(.applicationName)",
                "Tell \(.applicationName) what I need to do",
            ],
            shortTitle: "Capture task",
            systemImageName: "brain.head.profile"
        )
    }
}
