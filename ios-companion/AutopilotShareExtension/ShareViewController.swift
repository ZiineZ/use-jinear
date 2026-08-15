import UIKit
import UniformTypeIdentifiers

final class ShareViewController: UIViewController {
    private let statusLabel = UILabel()

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        statusLabel.text = "Capturing in Autopilot..."
        statusLabel.textAlignment = .center
        statusLabel.numberOfLines = 0
        statusLabel.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(statusLabel)
        NSLayoutConstraint.activate([
            statusLabel.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 24),
            statusLabel.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -24),
            statusLabel.centerYAnchor.constraint(equalTo: view.centerYAnchor),
        ])
    }

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        Task { await captureSharedContent() }
    }

    @MainActor
    private func captureSharedContent() async {
        guard CompanionKeychain.readToken() != nil else {
            statusLabel.text = "Open the Autopilot app and pair this iPhone first."
            return
        }
        guard let text = await sharedText(), !text.isEmpty else {
            statusLabel.text = "No text or link was found."
            return
        }
        do {
            _ = try await AutopilotAPI.shared.capture(text, source: "browser_share")
            statusLabel.text = "Captured"
            try? await Task.sleep(for: .milliseconds(350))
            extensionContext?.completeRequest(returningItems: nil)
        } catch {
            statusLabel.text = "Autopilot could not save this item."
        }
    }

    private func sharedText() async -> String? {
        let providers = (extensionContext?.inputItems as? [NSExtensionItem] ?? []).flatMap { $0.attachments ?? [] }
        for provider in providers {
            if provider.hasItemConformingToTypeIdentifier(UTType.url.identifier),
               let item = try? await provider.loadItem(forTypeIdentifier: UTType.url.identifier),
               let url = item as? URL {
                return url.absoluteString
            }
            if provider.hasItemConformingToTypeIdentifier(UTType.plainText.identifier),
               let item = try? await provider.loadItem(forTypeIdentifier: UTType.plainText.identifier),
               let text = item as? String {
                return text
            }
        }
        return nil
    }
}
