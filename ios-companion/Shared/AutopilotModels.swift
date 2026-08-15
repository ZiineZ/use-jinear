import ActivityKit
import Foundation

struct ScheduleBlock: Codable, Identifiable, Hashable {
    let blockId: String
    let taskId: String
    let title: String
    let start: Date
    let end: Date
    let status: String
    let movementReason: String

    var id: String { blockId }
}

struct TodayResponse: Codable {
    let now: Date
    let currentBlock: ScheduleBlock?
    let nextBlock: ScheduleBlock?
    let blocks: [ScheduleBlock]
}

struct CaptureResponse: Codable {
    let parser: String
    let ignored: Bool
}

struct PairingExchangeResponse: Codable {
    let token: String
    let ownerId: String
    let workspaceId: String
}

struct AutopilotActivityAttributes: ActivityAttributes {
    struct ContentState: Codable, Hashable {
        let title: String
        let start: Date
        let end: Date
        let status: String
    }

    let blockId: String
}
