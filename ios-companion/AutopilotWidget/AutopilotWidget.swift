import ActivityKit
import SwiftUI
import WidgetKit

@main
struct AutopilotWidgetBundle: WidgetBundle {
    var body: some Widget {
        AutopilotLiveActivity()
    }
}

struct AutopilotLiveActivity: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: AutopilotActivityAttributes.self) { context in
            HStack(spacing: 12) {
                Image(systemName: "brain.head.profile.fill")
                    .foregroundStyle(.mint)
                VStack(alignment: .leading, spacing: 3) {
                    Text(context.state.status == "started" ? "IN PROGRESS" : "NEXT")
                        .font(.caption2.bold())
                        .foregroundStyle(.secondary)
                    Text(context.state.title)
                        .font(.headline)
                        .lineLimit(2)
                    Text(timerInterval: context.state.start...context.state.end, countsDown: true)
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.secondary)
                }
                Spacer()
            }
            .padding()
            .activityBackgroundTint(Color.black.opacity(0.92))
            .activitySystemActionForegroundColor(.white)
        } dynamicIsland: { context in
            DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    Image(systemName: "brain.head.profile.fill").foregroundStyle(.mint)
                }
                DynamicIslandExpandedRegion(.center) {
                    Text(context.state.title).lineLimit(2).font(.headline)
                }
                DynamicIslandExpandedRegion(.trailing) {
                    Text(timerInterval: context.state.start...context.state.end, countsDown: true)
                        .monospacedDigit()
                }
                DynamicIslandExpandedRegion(.bottom) {
                    Text(context.state.status.capitalized).foregroundStyle(.secondary)
                }
            } compactLeading: {
                Image(systemName: "brain.head.profile.fill").foregroundStyle(.mint)
            } compactTrailing: {
                Text(timerInterval: context.state.start...context.state.end, countsDown: true)
                    .monospacedDigit()
                    .frame(width: 48)
            } minimal: {
                Image(systemName: "brain.fill").foregroundStyle(.mint)
            }
        }
    }
}
