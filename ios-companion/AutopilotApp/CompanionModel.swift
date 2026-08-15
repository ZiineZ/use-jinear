import ActivityKit
import Foundation
import UIKit
import UserNotifications

@MainActor
final class CompanionModel: ObservableObject {
    @Published var today: TodayResponse?
    @Published var captureText = ""
    @Published var isBusy = false
    @Published var errorMessage: String?
    @Published var isPaired = CompanionKeychain.readToken() != nil

    var activeBlock: ScheduleBlock? { today?.currentBlock ?? today?.nextBlock }

    func pair(code: String, serverRoot: String) async {
        isBusy = true
        errorMessage = nil
        CompanionConfiguration.serverRoot = serverRoot
        do {
            let deviceName = UIDevice.current.name
            let result = try await AutopilotAPI.shared.exchangePairingCode(code, deviceName: deviceName)
            try CompanionKeychain.saveToken(result.token)
            CompanionConfiguration.workspaceId = result.workspaceId
            isPaired = true
            await refresh()
        } catch {
            errorMessage = "Pairing failed. Check the server address and code."
        }
        isBusy = false
    }

    func refresh() async {
        guard isPaired else { return }
        do {
            let response = try await AutopilotAPI.shared.today()
            today = response
            await LiveActivityCoordinator.update(for: response.currentBlock ?? response.nextBlock)
            await BlockNotificationCoordinator.schedule(for: response.currentBlock ?? response.nextBlock)
        } catch {
            errorMessage = "Could not reach Autopilot."
        }
    }

    func capture(source: String = "voice") async {
        let text = captureText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        isBusy = true
        do {
            _ = try await AutopilotAPI.shared.capture(text, source: source)
            captureText = ""
            await refresh()
        } catch {
            errorMessage = "The capture could not be saved."
        }
        isBusy = false
    }

    func act(_ operation: String) async {
        guard let block = activeBlock else { return }
        isBusy = true
        do {
            _ = try await AutopilotAPI.shared.updateBlock(block.blockId, operation: operation)
            await refresh()
        } catch {
            errorMessage = "The block could not be updated."
        }
        isBusy = false
    }

    func disconnect() {
        CompanionKeychain.clearToken()
        isPaired = false
        today = nil
    }
}

enum LiveActivityCoordinator {
    static func update(for block: ScheduleBlock?) async {
        for activity in Activity<AutopilotActivityAttributes>.activities {
            guard let block else {
                await activity.end(nil, dismissalPolicy: .immediate)
                continue
            }
            if activity.attributes.blockId != block.blockId {
                await activity.end(nil, dismissalPolicy: .immediate)
            } else {
                await activity.update(
                    ActivityContent(
                        state: .init(title: block.title, start: block.start, end: block.end, status: block.status),
                        staleDate: block.end
                    )
                )
                return
            }
        }
        guard ActivityAuthorizationInfo().areActivitiesEnabled, let block else { return }
        let attributes = AutopilotActivityAttributes(blockId: block.blockId)
        let state = AutopilotActivityAttributes.ContentState(
            title: block.title,
            start: block.start,
            end: block.end,
            status: block.status
        )
        _ = try? Activity.request(
            attributes: attributes,
            content: ActivityContent(state: state, staleDate: block.end),
            pushType: nil
        )
    }
}

enum BlockNotificationCoordinator {
    static func requestPermission() async {
        _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound])
    }

    static func schedule(for block: ScheduleBlock?) async {
        guard let block, block.start > Date() else { return }
        let center = UNUserNotificationCenter.current()
        let content = UNMutableNotificationContent()
        content.title = "Start now"
        content.body = block.title
        content.sound = .default
        let delay = max(1, block.start.timeIntervalSinceNow)
        let trigger = UNTimeIntervalNotificationTrigger(timeInterval: delay, repeats: false)
        let request = UNNotificationRequest(identifier: "autopilot-\(block.blockId)", content: content, trigger: trigger)
        try? await center.add(request)
    }
}
