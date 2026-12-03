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

    func testUnsupportedProtocolIsRejected() async throws {
        let service = try SupervisorService(store: MemoryStateStore())
        let request = SupervisorRequest(protocolVersion: 99, operation: "GetStatus")
        let response = await service.handle(request)
        XCTAssertFalse(response.success)
        XCTAssertEqual(response.errorCode, "unsupported_protocol")
    }
}

private final class MemoryStateStore: SupervisorStateStore, @unchecked Sendable {
    private let lock = NSLock()
    private var value = SupervisorState()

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
