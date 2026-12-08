import XCTest
@testable import OrgOSSupervisorCore

final class ComposeRuntimeBackendTests: XCTestCase {
    func testInspectAggregatesRequiredServiceHealth() async throws {
        let fixture = try ComposeFixture()
        defer { fixture.remove() }
        let runner = StubComposeRunner()
        let backend = fixture.backend(runner: runner)

        let state = try await backend.inspect()
        XCTAssertEqual(state, .healthy)
        let health = try await backend.health()
        XCTAssertEqual(health.map(\.name), ["api", "worker"])
        XCTAssertTrue(health.allSatisfy { $0.state == "healthy" })
    }

    func testMissingRequiredServiceIsDegraded() async throws {
        let fixture = try ComposeFixture()
        defer { fixture.remove() }
        let runner = StubComposeRunner(serviceNames: ["api"])
        let backend = fixture.backend(runner: runner)

        let state = try await backend.inspect()
        XCTAssertEqual(state, .degraded)
        let health = try await backend.health()
        XCTAssertEqual(health.first(where: { $0.name == "worker" })?.state, "missing")
    }

    func testStartAndStopUseBoundedComposeOperations() async throws {
        let fixture = try ComposeFixture()
        defer { fixture.remove() }
        let runner = StubComposeRunner()
        let backend = fixture.backend(runner: runner)

        try await backend.start(deadline: Date().addingTimeInterval(30))
        let runningState = try await backend.inspect()
        XCTAssertEqual(runningState, .healthy)
        try await backend.stop(deadline: Date().addingTimeInterval(30))
        let stoppedState = try await backend.inspect()
        XCTAssertEqual(stoppedState, .stopped)

        let commands = runner.commands
        XCTAssertTrue(commands.contains { $0.contains("up") && $0.contains("--build") && $0.contains("--wait") })
        XCTAssertTrue(commands.contains { $0.contains("stop") && $0.contains("--timeout") })
    }

    func testMissingComposeManifestIsNotInstalled() async throws {
        let fixture = try ComposeFixture(createManifest: false)
        defer { fixture.remove() }
        let backend = fixture.backend(runner: StubComposeRunner())
        let state = try await backend.inspect()
        XCTAssertEqual(state, .notInstalled)
    }
}

private struct ComposeFixture {
    let directory: URL
    let docker = URL(fileURLWithPath: "/fake/docker")

    init(createManifest: Bool = true) throws {
        directory = URL(fileURLWithPath: "/tmp", isDirectory: true)
            .appendingPathComponent("oc-\(UUID().uuidString.prefix(8))", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        if createManifest {
            FileManager.default.createFile(
                atPath: directory.appendingPathComponent("docker-compose.yml").path,
                contents: Data("services: {}\n".utf8)
            )
        }
    }

    func backend(runner: any RuntimeCommandRunning) -> ComposeRuntimeBackend {
        ComposeRuntimeBackend(
            runtimeDirectory: directory,
            dockerExecutable: docker,
            requiredServices: ["api", "worker"],
            runner: runner
        )
    }

    func remove() {
        try? FileManager.default.removeItem(at: directory)
    }
}

private final class StubComposeRunner: RuntimeCommandRunning, @unchecked Sendable {
    private let lock = NSLock()
    private var running = true
    private let serviceNames: [String]
    private var recorded: [[String]] = []

    init(serviceNames: [String] = ["api", "worker"]) {
        self.serviceNames = serviceNames
    }

    var commands: [[String]] {
        lock.lock()
        defer { lock.unlock() }
        return recorded
    }

    func run(
        executable: URL,
        arguments: [String],
        environment: [String: String],
        workingDirectory: URL,
        deadline: Date
    ) throws -> RuntimeCommandResult {
        lock.lock()
        defer { lock.unlock() }
        recorded.append(arguments)
        if arguments.contains("up") { running = true }
        if arguments.contains("stop") { running = false }
        let state = running ? "running" : "exited"
        let health = running ? "healthy" : ""
        let output = serviceNames.map { name in
            "{\"Service\":\"\(name)\",\"State\":\"\(state)\",\"Health\":\"\(health)\"}"
        }.joined(separator: "\n")
        return RuntimeCommandResult(stdout: output, stderr: "", exitCode: 0)
    }
}
