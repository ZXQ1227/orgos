import Foundation
import Security

enum SecretMigrationResult: Equatable {
    case migrated(count: Int)
    case notNeeded
}

/// 本机凭据存储：macOS Keychain（ADR-0006：凭据不进 WebView、不进明文文件）。
///
/// - 生成的服务密钥（数据库、MinIO、审批令牌）在首次启动时生成并写入 Keychain。
/// - 用户模型 API Key 仅保存在 Keychain；Compose 启动时经进程环境注入。
/// - 旧版本遗留的明文 .env 密钥会在首次启动时迁移进 Keychain 并从 .env 移除。
final class SecretStore {
    static let shared = SecretStore()

    private let service = "com.orgos.desktop.runtime"

    /// 参与运行时注入的密钥键名。
    static let secretKeys = [
        "POSTGRES_PASSWORD",
        "MINIO_ROOT_PASSWORD",
        "APPROVAL_TOKEN_SECRET",
        "LLM_API_KEY",
        "PLANNER_API_KEY",
        "AGENT_RUNTIME_API_KEY"
    ]

    /// 首次启动自动生成的密钥键名。
    static let seededKeys = [
        "POSTGRES_PASSWORD",
        "MINIO_ROOT_PASSWORD",
        "APPROVAL_TOKEN_SECRET"
    ]

    func read(_ account: String) -> String? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne
        ]
        var item: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &item)
        guard status == errSecSuccess, let data = item as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    @discardableResult
    func write(_ account: String, value: String) -> Bool {
        let data = Data(value.utf8)
        let updateQuery: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account
        ]
        let updateAttributes: [String: Any] = [kSecValueData as String: data]
        let status = SecItemUpdate(updateQuery as CFDictionary, updateAttributes as CFDictionary)
        if status == errSecSuccess { return true }
        guard status == errSecItemNotFound else { return false }
        var addQuery = updateQuery
        addQuery[kSecValueData as String] = data
        addQuery[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        return SecItemAdd(addQuery as CFDictionary, nil) == errSecSuccess
    }

    func remove(_ account: String) {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account
        ]
        SecItemDelete(query as CFDictionary)
    }

    static func generatedSecret() -> String {
        let bytes = (0..<32).map { _ in UInt8.random(in: 0...255) }
        return bytes.map { String(format: "%02x", $0) }.joined()
    }

    /// 确保服务密钥存在；缺失则生成并写入 Keychain。
    func ensureSeedSecrets() {
        for key in Self.seededKeys where (read(key) ?? "").isEmpty {
            _ = write(key, value: Self.generatedSecret())
        }
    }

    /// 供运行时进程注入的密钥环境变量。
    func runtimeEnvironment() -> [String: String] {
        var environment: [String: String] = [:]
        for key in Self.secretKeys {
            if let value = read(key), !value.isEmpty {
                environment[key] = value
            }
        }
        return environment
    }

    /// 迁移旧版明文 .env 中的密钥：写入 Keychain（缺失时）并从 .env 移除密钥行。
    func migrateLegacySecrets(envFile: URL) throws -> SecretMigrationResult {
        guard let raw = try? String(contentsOf: envFile, encoding: .utf8) else {
            return .notNeeded
        }
        let lines = raw.split(separator: "\n", omittingEmptySubsequences: false).map(String.init)
        var kept: [String] = []
        var migrated = 0
        var hadSecretLines = false

        for line in lines {
            guard let index = line.firstIndex(of: "=") else {
                kept.append(line)
                continue
            }
            let key = String(line[..<index])
            let value = String(line[line.index(after: index)...])
            guard Self.secretKeys.contains(key) else {
                kept.append(line)
                continue
            }
            hadSecretLines = true
            if !value.isEmpty && (read(key) ?? "").isEmpty {
                if write(key, value: value) { migrated += 1 }
            }
        }

        if hadSecretLines {
            let content = kept.filter { !$0.isEmpty }.joined(separator: "\n")
            let output = kept.filter { !$0.isEmpty }.isEmpty ? "" : content + "\n"
            try output.write(to: envFile, atomically: true, encoding: .utf8)
            try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: envFile.path)
            return .migrated(count: migrated)
        }
        return .notNeeded
    }
}

/// 日志脱敏：在日志与错误信息展示前移除已存储的密钥值和常见令牌形态。
struct LogRedactor {
    private let secrets: [String]
    private let tokenPattern: NSRegularExpression

    init(secrets: [String]) {
        self.secrets = secrets.filter { $0.count >= 6 }
        self.tokenPattern = try! NSRegularExpression(pattern: "sk-[A-Za-z0-9_-]{8,}")
    }

    func redact(_ text: String) -> String {
        var output = text
        for secret in secrets {
            output = output.replacingOccurrences(of: secret, with: "••••••••")
        }
        let range = NSRange(output.startIndex..., in: output)
        output = tokenPattern.stringByReplacingMatches(in: output, range: range, withTemplate: "sk-••••")
        return output
    }
}
