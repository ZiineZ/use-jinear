import Foundation
import Security

enum CompanionConfiguration {
    static let appGroup = "group.co.jinear.autopilot.local"
    static let tokenAccount = "companion-api-token"

    static var keychainGroup: String? {
        Bundle.main.object(forInfoDictionaryKey: "KeychainAccessGroup") as? String
    }

    static var defaults: UserDefaults {
        UserDefaults(suiteName: appGroup) ?? .standard
    }

    static var serverRoot: String {
        get { defaults.string(forKey: "serverRoot") ?? "http://localhost:8080" }
        set { defaults.set(newValue.trimmingCharacters(in: CharacterSet(charactersIn: "/")), forKey: "serverRoot") }
    }

    static var workspaceId: String {
        get { defaults.string(forKey: "workspaceId") ?? "personal" }
        set { defaults.set(newValue, forKey: "workspaceId") }
    }
}

enum CompanionKeychain {
    private static func baseQuery() -> [String: Any] {
        var query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: "JinearAutopilotCompanion",
            kSecAttrAccount as String: CompanionConfiguration.tokenAccount,
        ]
        if let group = CompanionConfiguration.keychainGroup {
            query[kSecAttrAccessGroup as String] = group
        }
        return query
    }

    static func saveToken(_ token: String) throws {
        let data = Data(token.utf8)
        let base = baseQuery()
        SecItemDelete(base as CFDictionary)
        var insertion = base
        insertion[kSecValueData as String] = data
        insertion[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        let status = SecItemAdd(insertion as CFDictionary, nil)
        guard status == errSecSuccess else { throw KeychainError.status(status) }
    }

    static func readToken() -> String? {
        var query = baseQuery()
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var item: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess,
              let data = item as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    static func clearToken() {
        let query = baseQuery()
        SecItemDelete(query as CFDictionary)
    }

    enum KeychainError: Error {
        case status(OSStatus)
    }
}
