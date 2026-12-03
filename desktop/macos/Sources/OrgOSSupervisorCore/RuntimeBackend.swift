import Foundation

public protocol RuntimeBackend: Sendable {
    var identifier: String { get }
    func inspect() async throws -> RuntimeObservedState
    func start(deadline: Date?) async throws
    func stop(deadline: Date?) async throws
    func health() async throws -> [ComponentHealth]
}

/// P2.1 intentionally has no production backend. The Supervisor owns lifecycle
/// policy; a backend owns process/VM-specific execution and must honor deadlines.
public struct UnconfiguredRuntimeBackend: RuntimeBackend {
    public let identifier = "unconfigured"

    public init() {}

    public func inspect() async throws -> RuntimeObservedState {
        .notInstalled
    }

    public func start(deadline: Date?) async throws {
        throw RuntimeBackendError.notConfigured
    }

    public func stop(deadline: Date?) async throws {
        throw RuntimeBackendError.notConfigured
    }

    public func health() async throws -> [ComponentHealth] {
        [ComponentHealth(name: "runtime-backend", state: "not_configured")]
    }
}

public enum RuntimeBackendError: LocalizedError {
    case notConfigured
    case deadlineExceeded

    public var errorDescription: String? {
        switch self {
        case .notConfigured:
            return "Runtime Backend 尚未配置。Supervisor 只提供控制面。"
        case .deadlineExceeded:
            return "Runtime Backend operation deadline exceeded."
        }
    }
}
