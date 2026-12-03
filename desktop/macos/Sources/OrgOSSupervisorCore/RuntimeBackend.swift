import Foundation

public protocol RuntimeBackend: Sendable {
    var identifier: String { get }
    func inspect() async throws -> RuntimeObservedState
    func start() async throws
    func stop() async throws
    func health() async throws -> [ComponentHealth]
}

/// P2.1 deliberately ships no production Runtime backend. This adapter makes
/// the missing implementation explicit instead of reporting fake success.
public struct UnconfiguredRuntimeBackend: RuntimeBackend {
    public let identifier = "unconfigured"

    public init() {}

    public func inspect() async throws -> RuntimeObservedState {
        .notInstalled
    }

    public func start() async throws {
        throw RuntimeBackendError.notConfigured
    }

    public func stop() async throws {
        throw RuntimeBackendError.notConfigured
    }

    public func health() async throws -> [ComponentHealth] {
        [ComponentHealth(name: "runtime-backend", state: "not_configured")]
    }
}

public enum RuntimeBackendError: LocalizedError {
    case notConfigured

    public var errorDescription: String? {
        switch self {
        case .notConfigured:
            return "Runtime Backend 尚未配置。P2.1 只提供 Supervisor 控制面。"
        }
    }
}
