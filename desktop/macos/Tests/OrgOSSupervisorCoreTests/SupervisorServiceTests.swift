import XCTest
@testable import OrgOSSupervisorCore

final class SupervisorServiceTests: XCTestCase {
    func testStatusReportsUnconfiguredBackendWithoutClaimingHealthy() async throws {
        let service = try SupervisorService(store: MemoryStateStore())
        let response = await service.handle(SupervisorRequest(operation: "GetStatus"))
        XCTAssertTrue(response.success)
        XCTAssertEqual(response.runtime?.observedState, .notInstalled)
        XCTAssertEqual(response.runtime?.backend, "unconfigured")
    }

    func testMutationRequiresOperationID() async throws {
        let service = try SupervisorService(store: MemoryStateStore())
        let response = await service.handle(SupervisorRequest(operation: "Start"))
        XCTAssertFalse(response.success)
        XCTAssertEqual(response.errorCode, "operation_id_required")
    }

    func testStartFailureIsRecordedAndIdempotent() async throws {
        let service = try SupervisorService(store: MemoryStateStore())
        let request = SupervisorRequest(operationID: "op-start-1", operation: "Start")
        let first = await service.handle(request)
        let second = await service.handle(request)
        XCTAssertFalse(first.success)
        XCTAssertFalse(second.success)
        XCTAssertEqual(first.errorCode, "backend_operation_failed")
        XCTAssertEqual(second.operationID, "op-start-1")
    }

    func testStartAndStopMutationsAreOwnedByInjectedBackend() async throws {
        let backend = TestBackend(initial: .stopped)
        let store = MemoryStateStore()
        let service = try SupervisorService(store: store, backend: backend)

        let start = await service.handle(SupervisorRequest(
            operationID: "supervisor-start-1",
            operation: "Start",
            deadline: Date().addingTimeInterval(10)
        ))
        XCTAssertTrue(start.success)
        XCTAssertEqual(start.runtime?.desiredState, .running)
        XCTAssertEqual(start.runtime?.observedState, .healthy)

        let stop = await service.handle(SupervisorRequest(
            operationID: "supervisor-stop-1",
            operation: "Stop",
            deadline: Date().addingTimeInterval(10)
        ))
        XCTAssertTrue(stop.success)
        XCTAssertEqual(stop.runtime?.desiredState, .stopped)
        XCTAssertEqual(stop.runtime?.observedState, .stopped)

        let startCount = await backend.startCount
        let stopCount = await backend.stopCount
        XCTAssertEqual(startCount, 1)
        XCTAssertEqual(stopCount, 1)
        let persisted = try store.load()
        XCTAssertEqual(persisted.operations.map(\.status), ["succeeded", "succeeded"])
    }

    func testUnsupportedProtocolIsRejected() async throws {
        let service = try SupervisorService(store: MemoryStateStore())
        let request = SupervisorRequest(protocolVersion: 99, operation: "GetStatus")
        let response = await service.handle(request)
        XCTAssertFalse(response.success)
        XCTAssertEqual(response.errorCode, "unsupported_protocol")
    }

    func testExpiredDeadlineDoesNotCallBackend() async throws {
        let backend = TestBackend(initial: .stopped)
        let service = try SupervisorService(store: MemoryStateStore(), backend: backend)
        let request = SupervisorRequest(
            operationID: "expired-start",
            operation: "Start",
            deadline: Date().addingTimeInterval(-1)
        )
        let response = await service.handle(request)
        XCTAssertEqual(response.errorCode, "deadline_exceeded")
        let startCount = await backend.startCount
        XCTAssertEqual(startCount, 0)
    }

    func testStartupRecoveryRestartsRuntimeWhenDesiredRunning() async throws {
        var initial = SupervisorState()
        initial.runtime.desiredState = .running
        initial.runtime.observedState = .failed
        let store = MemoryStateStore(initial: initial)
        let backend = TestBackend(initial: .stopped)
        let service = try SupervisorService(store: store, backend: backend)

        await service.recoverOnStartup()

        let recovered = try store.load()
        XCTAssertEqual(recovered.runtime.desiredState, .running)
        XCTAssertEqual(recovered.runtime.observedState, .healthy)
        let startCount = await backend.startCount
        XCTAssertEqual(startCount, 1)
    }

    func testStartupRecoveryStopsRuntimeWhenDesiredStopped() async throws {
        var initial = SupervisorState()
        initial.runtime.desiredState = .stopped
        initial.runtime.observedState = .healthy
        let store = MemoryStateStore(initial: initial)
        let backend = TestBackend(initial: .healthy)
        let service = try SupervisorService(store: store, backend: backend)

        await service.recoverOnStartup()

        let recovered = try store.load()
        XCTAssertEqual(recovered.runtime.desiredState, .stopped)
        XCTAssertEqual(recovered.runtime.observedState, .stopped)
        let stopCount = await backend.stopCount
        XCTAssertEqual(stopCount, 1)
    }

    func testStartupRecoveryMarksInFlightOperationInterrupted() async throws {
        var initial = SupervisorState()
        initial.operations = [OperationRecord(
            operationID: "crashed-op",
            operation: "Start",
            status: "running",
            startedAt: Date().addingTimeInterval(-30),
            finishedAt: nil,
            error: nil
        )]
        let store = MemoryStateStore(initial: initial)
        let service = try SupervisorService(store: store)

        await service.recoverOnStartup()

        let recovered = try store.load()
        XCTAssertEqual(recovered.operations.first?.status, "interrupted")
        XCTAssertNotNil(recovered.operations.first?.finishedAt)
    }
}

private actor TestBackend: RuntimeBackend {
    nonisolated let identifier = "test-backend"
    private var observed: RuntimeObservedState
    private(set) var startCount = 0
    private(set) var stopCount = 0

    init(initial: RuntimeObservedState) {
        observed = initial
    }

    func inspect() async throws -> RuntimeObservedState {
        observed
    }

    func start(deadline: Date?) async throws {
        if let deadline, deadline <= Date() { throw RuntimeBackendError.deadlineExceeded }
        startCount += 1
        observed = .healthy
    }

    func stop(deadline: Date?) async throws {
        if let deadline, deadline <= Date() { throw RuntimeBackendError.deadlineExceeded }
        stopCount += 1
        observed = .stopped
    }

    func health() async throws -> [ComponentHealth] {
        [ComponentHealth(name: "test-backend", state: observed.rawValue)]
    }
}

private final class MemoryStateStore: SupervisorStateStore, @unchecked Sendable {
    private let lock = NSLock()
    private var value: SupervisorState

    init(initial: SupervisorState = SupervisorState()) {
        value = initial
    }

    func load() throws -> SupervisorState {
        lock.lock()
        defer { lock.unlock() }
        return value
    }

    func save(_ state: SupervisorState) throws {
        lock.lock()
        defer { lock.unlock() }
        value = state
    }
}
