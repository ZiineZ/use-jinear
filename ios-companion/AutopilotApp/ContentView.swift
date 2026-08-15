import SwiftUI

struct ContentView: View {
    @EnvironmentObject private var model: CompanionModel
    @StateObject private var voice = VoiceCapture()
    @State private var pairingCode = ""
    @State private var serverRoot = CompanionConfiguration.serverRoot
    @State private var showingSettings = false

    var body: some View {
        NavigationStack {
            Group {
                if model.isPaired { commandCenter } else { pairing }
            }
            .navigationTitle("Autopilot")
            .toolbar {
                if model.isPaired {
                    Button("Settings", systemImage: "gearshape") { showingSettings = true }
                }
            }
            .sheet(isPresented: $showingSettings) { settings }
            .task {
                await BlockNotificationCoordinator.requestPermission()
                await model.refresh()
            }
            .alert("Autopilot", isPresented: Binding(
                get: { model.errorMessage != nil },
                set: { if !$0 { model.errorMessage = nil } }
            )) { Button("OK") { model.errorMessage = nil } } message: {
                Text(model.errorMessage ?? "")
            }
        }
    }

    private var pairing: some View {
        Form {
            Section("Local server") {
                TextField("http://192.168.1.10:8080", text: $serverRoot)
                    .textInputAutocapitalization(.never)
                    .keyboardType(.URL)
            }
            Section("Pairing code") {
                TextField("8 character code", text: $pairingCode)
                    .textInputAutocapitalization(.characters)
                Button("Pair this iPhone") {
                    Task { await model.pair(code: pairingCode, serverRoot: serverRoot) }
                }
                .disabled(pairingCode.count < 6 || model.isBusy)
            }
            Section {
                Text("Generate the code from the System card in the Jinear Autopilot web app. Codes expire after ten minutes.")
            }
        }
    }

    private var commandCenter: some View {
        ScrollView {
            VStack(spacing: 16) {
                captureCard
                currentCard
                timeline
            }
            .padding()
        }
        .refreshable { await model.refresh() }
    }

    private var captureCard: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Capture once").font(.headline)
            TextEditor(text: $model.captureText)
                .frame(minHeight: 88)
                .padding(8)
                .background(.thinMaterial, in: RoundedRectangle(cornerRadius: 14))
                .onChange(of: voice.transcript) { _, value in model.captureText = value }
            HStack {
                Button(voice.isListening ? "Stop" : "Speak", systemImage: voice.isListening ? "stop.fill" : "mic.fill") {
                    Task { await voice.toggle() }
                }
                Spacer()
                Button("Capture", systemImage: "arrow.up.circle.fill") {
                    Task { await model.capture(source: voice.transcript.isEmpty ? "manual" : "voice") }
                }
                .buttonStyle(.borderedProminent)
                .disabled(model.captureText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || model.isBusy)
            }
        }
        .padding()
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 22))
    }

    private var currentCard: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("NOW").font(.caption.bold()).foregroundStyle(.mint)
            if let block = model.activeBlock {
                Text(block.title).font(.title2.bold())
                Text(block.start.formatted(date: .omitted, time: .shortened) + " to " + block.end.formatted(date: .omitted, time: .shortened))
                    .foregroundStyle(.secondary)
                HStack {
                    Button("Start") { Task { await model.act("start") } }
                    Button("Done") { Task { await model.act("complete") } }.buttonStyle(.borderedProminent)
                    Button("15 min") { Task { await model.act("snooze") } }
                    Button("Blocked") { Task { await model.act("blocked") } }
                }
                .buttonStyle(.bordered)
            } else {
                Text("Your runway is clear").font(.title3.bold())
                Text("Pull to refresh after adding work in Jinear.").foregroundStyle(.secondary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding()
        .foregroundStyle(.white)
        .background(
            LinearGradient(colors: [.black, Color.indigo.opacity(0.8)], startPoint: .topLeading, endPoint: .bottomTrailing),
            in: RoundedRectangle(cornerRadius: 22)
        )
    }

    private var timeline: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("Today").font(.headline)
            ForEach(model.today?.blocks ?? []) { block in
                HStack(alignment: .top) {
                    Text(block.start.formatted(date: .omitted, time: .shortened)).monospacedDigit()
                    Circle().fill(.indigo).frame(width: 8, height: 8).padding(.top, 6)
                    VStack(alignment: .leading) {
                        Text(block.title).fontWeight(.semibold)
                        Text(block.status).font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding()
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 22))
    }

    private var settings: some View {
        NavigationStack {
            Form {
                LabeledContent("Server", value: CompanionConfiguration.serverRoot)
                LabeledContent("Workspace", value: CompanionConfiguration.workspaceId)
                Button("Disconnect this iPhone", role: .destructive) {
                    model.disconnect()
                    showingSettings = false
                }
            }
            .navigationTitle("Companion settings")
        }
    }
}
