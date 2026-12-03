import Foundation

public enum RuntimeDesiredState: String, Codable, Sendable {
    case running
    case stopped
}

public enum RuntimeObservedState: String, Codable, Sendable {
    case notInstalled = "not_installed"
    case stopped
    case starting
    case healthy
    case degraded
    case stopping
    case failed
    case recovering
    case maintenanceRequired = "maintenance_required"
}

public struct ComponentHealth: Codable, Equatable, Sendable {
    public let name: String
    public let state: String
    public let detail: String?

    public init(name: String, state: String, detail: String? = nil) {
        self.name = name
        self.state = state
        self.detail = detail
    }
}

public struct RuntimeSnapshot: Codable, Equatable, Sendable {
    public let runtimeID: String
    public var desiredState: RuntimeDesiredState
    public var observedState: RuntimeObservedState
    public var backend: String
    public var runtimeVersion: String?
    public var lastReadyAt: Date?
    public var lastError: String?
    public var components: [ComponentHealth]
    public var updatedAt: Date

    public init(
        runtimeID: String = "local",
        desiredState: RuntimeDesiredState = .stopped,
        observedState: RuntimeObservedState = .stopped,
        backend: String = "unconfigured",
        runtimeVersion: String? = nil,
        lastReadyAt: Date? = nil,
        lastError: String? = nil,
        components: [ComponentHealth] = [],
        updatedAt: Date = Date()
    ) {
        self.runtimeID = runtimeID
        self.desiredState = desiredState
        self.observedState = observedState
        self.backend = backend
        self.runtimeVersion = runtimeVersion
        self.lastReadyAt = lastReadyAt
        self.lastError = lastError
        self.components = components
        self.updatedAt = updatedAt
    }
}

public struct SupervisorRequest: Codable, Sendable {
    public let protocolVersion: Int
    public let requestID: String
    public let operationID: String?
    public let operation: String
    public let runtimeID: String?
    public let deadline: Date?

    public init(
        protocolVersion: Int = 1,
        requestID: String = UUID().uuidString,
        operationID: String? = nil,
        operation: String,
        runtimeID: String? = "local",
        deadline: Date? = nil
    ) {
        self.protocolVersion = protocolVersion
        self.requestID = requestID
        self.operationID = operationID
        self.operation = operation
        self.runtimeID = runtimeID
        self.deadline = deadline
    }
}

public struct SupervisorResponse: Codable, Sendable {
    public let protocolVersion: Int
    public let requestID: String
    public let operationID: String?
    public let success: Bool
    public let errorCode: String?
    public let message: String?
    public let runtime: RuntimeSnapshot?

    public init(
        requestID: String,
        operationID: String? = nil,
        success: Bool,
        errorCode: String? = nil,
        message: String? = nil,
        runtime: RuntimeSnapshot? = nil
    ) {
        self.protocolVersion = 1
        self.requestID = requestID
        self.operationID = operationID
        self.success = success
        self.errorCode = errorCode
        self.message = message
        self.runtime = runtime
    }
}

public struct OperationRecord: Codable, Equatable, Sendable {
    public let operationID: String
    public let operation: String
    public let status: String
    public let startedAt: Date
    public let finishedAt: Date?
    public let error: String?
}

public struct SupervisorState: Codable, Sendable {
    public var runtime: RuntimeSnapshot
    public var operations: [OperationRecord]

    public init(runtime: RuntimeSnapshot = RuntimeSnapshot(), operations: [OperationRecord] = []) {
        self.runtime = runtime
        self.operations = operations
    }
}
