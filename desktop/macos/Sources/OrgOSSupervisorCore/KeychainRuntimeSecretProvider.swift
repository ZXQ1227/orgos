import Foundation
import Security

/// Reads the same per-user Keychain items written by the macOS Launcher.
/// Secrets are loaded only when the Supervisor starts a Runtime operation and
/// are passed to the Docker CLI process environment, never to the WebView or disk.
public struct KeychainRuntimeSecretProvider: Sendable {
    private let service: String
    private let accounts: [String]

    public init(
        service: String = "com.orgos.desktop.runtime",
        accounts: [String] = [
            "POSTGRES_PASSWORD",
            "MINIO_ROOT_PASSWORD",
            "APPROVAL_TOKEN_SECRET",
            "LLM_API_KEY",
            "PLANNER_API_KEY",
            "AGENT_RUNTIME_API_KEY"
        ]
    ) {
        self.service = service
        self.accounts = accounts
    }

    public func load() throws -> [String: String] {
        var values: [String: String] = [:]
        for account in accounts {
            let query: [String: Any] = [
                kSecClass as String: kSecClassGenericPassword,
                kSecAttrService as String: service,
                kSecAttrAccount as String: account,
                kSecReturnData as String: true,
                kSecMatchLimit as String: kSecMatchLimitOne
            ]
            var item: CFTypeRef?
            let status = SecItemCopyMatching(query as CFDictionary, &item)
            if status == errSecItemNotFound { continue }
            guard status == errSecSuccess else {
                let message = (SecCopyErrorMessageString(status, nil) as String?) ?? "Keychain error \(status)"
                throw RuntimeSecretProviderError.keychainReadFailed(account: account, detail: message)
            }
            guard let data = item as? Data,
                  let value = String(data: data, encoding: .utf8),
                  !value.isEmpty else { continue }
            values[account] = value
        }
        return values
    }
}

public enum RuntimeSecretProviderError: LocalizedError {
    case keychainReadFailed(account: String, detail: String)

    public var errorDescription: String? {
        switch self {
        case .keychainReadFailed(let account, let detail):
            return "Could not read Runtime secret \(account) from macOS Keychain: \(detail)"
        }
    }
}
