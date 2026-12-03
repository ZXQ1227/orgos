import XCTest
import Foundation
import Darwin
@testable import OrgOSSupervisorCore

final class SupervisorSocketIntegrationTests: XCTestCase {
    func testRealUnixSocketRequestResponseRoundTrip() async throws {
        // sockaddr_un.sun_path is short on macOS (104 bytes). Foundation's
        // per-user temporary directory can exceed that limit on hosted CI runners.
        let directory = URL(fileURLWithPath: "/tmp", isDirectory: true)
            .appendingPathComponent("oi-\(UUID().uuidString.prefix(8))", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: directory) }

        let socketURL = directory.appendingPathComponent("supervisor.sock")
        let service = try SupervisorService(store: IntegrationMemoryStore())
        let server = SupervisorSocketServer(socketURL: socketURL, service: service)
        try server.start()
        defer { server.stop() }

        let client = SupervisorIPCClient(socketURL: socketURL, timeout: 2)
        let request = SupervisorRequest(operation: "GetStatus")
        let response = try await Task.detached {
            try client.send(request)
        }.value

        XCTAssertEqual(response.requestID, request.requestID)
        XCTAssertTrue(response.success)
        XCTAssertEqual(response.runtime?.backend, "unconfigured")
        XCTAssertEqual(response.runtime?.observedState, .notInstalled)
    }

    func testSocketRejectsMalformedRequestAndRemainsAvailable() async throws {
        // sockaddr_un.sun_path is short on macOS (104 bytes). Foundation's
        // per-user temporary directory can exceed that limit on hosted CI runners.
        let directory = URL(fileURLWithPath: "/tmp", isDirectory: true)
            .appendingPathComponent("oi-\(UUID().uuidString.prefix(8))", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: directory) }

        let socketURL = directory.appendingPathComponent("supervisor.sock")
        let service = try SupervisorService(store: IntegrationMemoryStore())
        let server = SupervisorSocketServer(socketURL: socketURL, service: service)
        try server.start()
        defer { server.stop() }

        let rawFD = socket(AF_UNIX, SOCK_STREAM, 0)
        XCTAssertGreaterThanOrEqual(rawFD, 0)
        defer { close(rawFD) }
        var address = sockaddr_un()
        address.sun_family = sa_family_t(AF_UNIX)
        let pathBytes = Array(socketURL.path.utf8) + [0]
        withUnsafeMutableBytes(of: &address.sun_path) { $0.copyBytes(from: pathBytes) }
        let connected = withUnsafePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                connect(rawFD, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
            }
        }
        XCTAssertEqual(connected, 0)
        let malformed = Data("not-json\n".utf8)
        _ = malformed.withUnsafeBytes { Darwin.send(rawFD, $0.baseAddress, $0.count, 0) }
        var bytes = [UInt8](repeating: 0, count: 2048)
        let count = recv(rawFD, &bytes, bytes.count, 0)
        XCTAssertGreaterThan(count, 0)
        let payload = Data(bytes.prefix(Int(count)))
        let decoder = JSONDecoder()
        let response = try decoder.decode(SupervisorResponse.self, from: Data(payload.prefix(while: { $0 != 0x0A })))
        XCTAssertFalse(response.success)
        XCTAssertEqual(response.errorCode, "invalid_request")

        let client = SupervisorIPCClient(socketURL: socketURL, timeout: 2)
        let valid = try await Task.detached {
            try client.send(SupervisorRequest(operation: "GetStatus"))
        }.value
        XCTAssertTrue(valid.success)
    }
}

private final class IntegrationMemoryStore: SupervisorStateStore, @unchecked Sendable {
    private let lock = NSLock()
    private var state = SupervisorState()

    func load() throws -> SupervisorState {
        lock.lock()
        defer { lock.unlock() }
        return state
    }

    func save(_ state: SupervisorState) throws {
        lock.lock()
        defer { lock.unlock() }
        self.state = state
    }
}
