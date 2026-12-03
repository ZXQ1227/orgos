import Foundation

public actor SupervisorService {
    private let store: any SupervisorStateStore
    private let backend: any RuntimeBackend
    private var state: SupervisorState
    private var inFlight: Set<String> = []

    public init(
        store: any SupervisorStateStore,
        backend: any RuntimeBackend = UnconfiguredRuntimeBackend()
    ) throws {
        self.store = store
        self.backend = backend
        self.state = try store.load()
        self.state.runtime.backend = backend.identifier
    }

    public func handle(_ request: SupervisorRequest) async -> SupervisorResponse {
        guard request.protocolVersion == 1 else {
            return SupervisorResponse(
                requestID: request.requestID,
                success: false,
                errorCode: "unsupported_protocol",
                message: "Unsupported Supervisor protocol version."
            )
        }
        guard request.runtimeID == nil || request.runtimeID == state.runtime.runtimeID else {
            return SupervisorResponse(
                requestID: request.requestID,
                success: false,
                errorCode: "runtime_not_found",
                message: "Unknown Runtime ID."
            )
        }
        if let deadline = request.deadline, deadline < Date() {
            return SupervisorResponse(
                requestID: request.requestID,
                operationID: request.operationID,
                success: false,
                errorCode: "deadline_exceeded",
                message: "Request deadline has expired."
            )
        }

        switch request.operation {
        case "GetStatus":
            await refreshObservedState()
            return response(for: request, success: true)
        case "GetCapabilities":
            return SupervisorResponse(
                requestID: request.requestID,
                success: true,
                message: "status,start,stop,restart,operation_status",
                runtime: state.runtime
            )
        case "GetOperation":
            guard let operationID = request.operationID,
                  let record = state.operations.first(where: { $0.operationID == operationID }) else {
                return SupervisorResponse(
                    requestID: request.requestID,
                    operationID: request.operationID,
                    success: false,
                    errorCode: "operation_not_found",
                    message: "Operation record was not found."
                )
            }
            return SupervisorResponse(
                requestID: request.requestID,
                operationID: record.operationID,
                success: record.status == "succeeded",
                errorCode: record.status == "failed" ? "operation_failed" : nil,
                message: record.error ?? record.status,
                runtime: state.runtime
            )
        case "Start", "Stop", "Restart":
            return await mutate(request)
        default:
            return SupervisorResponse(
                requestID: request.requestID,
                success: false,
                errorCode: "unknown_operation",
                message: "Unsupported operation."
            )
        }
    }

    private func mutate(_ request: SupervisorRequest) async -> SupervisorResponse {
        guard let operationID = request.operationID, !operationID.isEmpty else {
            return SupervisorResponse(
                requestID: request.requestID,
                success: false,
                errorCode: "operation_id_required",
                message: "Mutating operations require an operationID."
            )
        }
        if let existing = state.operations.first(where: { $0.operationID == operationID }) {
            return SupervisorResponse(
                requestID: request.requestID,
                operationID: operationID,
                success: existing.status == "succeeded",
                errorCode: existing.status == "failed" ? "operation_failed" : nil,
                message: existing.error ?? existing.status,
                runtime: state.runtime
            )
        }
        guard !inFlight.contains(state.runtime.runtimeID) else {
            return SupervisorResponse(
                requestID: request.requestID,
                operationID: operationID,
                success: false,
                errorCode: "operation_in_progress",
                message: "A mutating operation is already running for this Runtime.",
                runtime: state.runtime
            )
        }

        inFlight.insert(state.runtime.runtimeID)
        defer { inFlight.remove(state.runtime.runtimeID) }

        let startedAt = Date()
        state.operations.append(OperationRecord(
            operationID: operationID,
            operation: request.operation,
            status: "running",
            startedAt: startedAt,
            finishedAt: nil,
            error: nil
        ))
        do {
            switch request.operation {
            case "Start":
                state.runtime.desiredState = .running
                state.runtime.observedState = .starting
                try persist()
                try await backend.start()
                state.runtime.observedState = try await backend.inspect()
                guard state.runtime.observedState == .healthy else {
                    throw SupervisorServiceError.backendNotReady
                }
                state.runtime.lastReadyAt = Date()
                state.runtime.lastError = nil
            case "Stop":
                state.runtime.desiredState = .stopped
                state.runtime.observedState = .stopping
                try persist()
                try await backend.stop()
                state.runtime.observedState = try await backend.inspect()
                guard state.runtime.observedState == .stopped else {
                    throw SupervisorServiceError.backendNotStopped
                }
                state.runtime.lastError = nil
            case "Restart":
                state.runtime.desiredState = .running
                state.runtime.observedState = .recovering
                try persist()
                try await backend.stop()
                try await backend.start()
                state.runtime.observedState = try await backend.inspect()
                guard state.runtime.observedState == .healthy else {
                    throw SupervisorServiceError.backendNotReady
                }
                state.runtime.lastReadyAt = Date()
                state.runtime.lastError = nil
            default:
                break
            }
            finishOperation(operationID, status: "succeeded", error: nil, at: Date())
            try persist()
            return response(for: request, success: true)
        } catch {
            state.runtime.observedState = .failed
            state.runtime.lastError = error.localizedDescription
            finishOperation(operationID, status: "failed", error: error.localizedDescription, at: Date())
            try? persist()
            return SupervisorResponse(
                requestID: request.requestID,
                operationID: operationID,
                success: false,
                errorCode: "backend_operation_failed",
                message: error.localizedDescription,
                runtime: state.runtime
            )
        }
    }

    private func refreshObservedState() async {
        do {
            state.runtime.observedState = try await backend.inspect()
            state.runtime.components = try await backend.health()
            if state.runtime.observedState == .healthy {
                state.runtime.lastReadyAt = Date()
            }
            state.runtime.backend = backend.identifier
            state.runtime.updatedAt = Date()
            try persist()
        } catch {
            state.runtime.observedState = .failed
            state.runtime.lastError = error.localizedDescription
            try? persist()
        }
    }

    private func finishOperation(_ id: String, status: String, error: String?, at date: Date) {
        guard let index = state.operations.firstIndex(where: { $0.operationID == id }) else { return }
        let old = state.operations[index]
        state.operations[index] = OperationRecord(
            operationID: old.operationID,
            operation: old.operation,
            status: status,
            startedAt: old.startedAt,
            finishedAt: date,
            error: error
        )
        if state.operations.count > 200 {
            state.operations.removeFirst(state.operations.count - 200)
        }
    }

    private func persist() throws {
        state.runtime.updatedAt = Date()
        try store.save(state)
    }

    private func response(for request: SupervisorRequest, success: Bool) -> SupervisorResponse {
        SupervisorResponse(
            requestID: request.requestID,
            operationID: request.operationID,
            success: success,
            message: success ? "ok" : state.runtime.lastError,
            runtime: state.runtime
        )
    }
}

private enum SupervisorServiceError: LocalizedError {
    case backendNotReady
    case backendNotStopped

    var errorDescription: String? {
        switch self {
        case .backendNotReady: return "Runtime Backend did not become healthy."
        case .backendNotStopped: return "Runtime Backend did not reach stopped state."
        }
    }
}
