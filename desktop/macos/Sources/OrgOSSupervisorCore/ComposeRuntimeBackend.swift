import Foundation
import Darwin
import Dispatch

public struct RuntimeCommandResult: Sendable {
    public let stdout: String
    public let stderr: String
    public let exitCode: Int32

    public init(stdout: String, stderr: String, exitCode: Int32) {
        self.stdout = stdout
        self.stderr = stderr
        self.exitCode = exitCode
    }
}

public protocol RuntimeCommandRunning: Sendable {
    func run(
        executable: URL,
        arguments: [String],
        environment: [String: String],
        workingDirectory: URL,
        deadline: Date
    ) throws -> RuntimeCommandResult
}

/// Executes a child process without a shell. Output is redirected to temporary
/// files so a verbose child cannot deadlock on a full stdout/stderr pipe.
public struct SystemRuntimeCommandRunner: RuntimeCommandRunning {
    public init() {}

    public func run(
        executable: URL,
        arguments: [String],
        environment: [String: String],
        workingDirectory: URL,
        deadline: Date
    ) throws -> RuntimeCommandResult {
        guard deadline > Date() else { throw RuntimeBackendError.deadlineExceeded }
        let manager = FileManager.default
        let token = UUID().uuidString
        let stdoutURL = manager.temporaryDirectory.appendingPathComponent("orgos-command-\(token).out")
        let stderrURL = manager.temporaryDirectory.appendingPathComponent("orgos-command-\(token).err")
        guard manager.createFile(atPath: stdoutURL.path, contents: nil),
              manager.createFile(atPath: stderrURL.path, contents: nil) else {
            throw RuntimeCommandRunnerError.outputFileUnavailable
        }
        defer {
            try? manager.removeItem(at: stdoutURL)
            try? manager.removeItem(at: stderrURL)
        }

        let stdoutHandle = try FileHandle(forWritingTo: stdoutURL)
        let stderrHandle = try FileHandle(forWritingTo: stderrURL)
        defer {
            try? stdoutHandle.close()
            try? stderrHandle.close()
        }

        let process = Process()
        process.executableURL = executable
        process.arguments = arguments
        process.currentDirectoryURL = workingDirectory
        process.environment = environment
        process.standardOutput = stdoutHandle
        process.standardError = stderrHandle

        let terminated = DispatchSemaphore(value: 0)
        process.terminationHandler = { _ in terminated.signal() }
        try process.run()

        let remaining = max(0, deadline.timeIntervalSinceNow)
        if terminated.wait(timeout: .now() + remaining) == .timedOut {
            process.terminate()
            if terminated.wait(timeout: .now() + 2) == .timedOut {
                _ = kill(process.processIdentifier, SIGKILL)
                _ = terminated.wait(timeout: .now() + 2)
            }
            throw RuntimeBackendError.deadlineExceeded
        }

        try stdoutHandle.synchronize()
        try stderrHandle.synchronize()
        let stdout = String(data: try Data(contentsOf: stdoutURL), encoding: .utf8) ?? ""
        let stderr = String(data: try Data(contentsOf: stderrURL), encoding: .utf8) ?? ""
        return RuntimeCommandResult(stdout: stdout, stderr: stderr, exitCode: process.terminationStatus)
    }
}

public struct ComposeRuntimeBackend: RuntimeBackend {
    public let identifier = "docker-compose"
    private let runtimeDirectory: URL
    private let composeFile: URL
    private let envFile: URL
    private let dockerExecutable: URL?
    private let projectName: String
    private let requiredServices: [String]
    private let runner: any RuntimeCommandRunning
    private let baseEnvironment: [String: String]
    private let secretsProvider: @Sendable () throws -> [String: String]

    public init(
        runtimeDirectory: URL,
        envFile: URL? = nil,
        dockerExecutable: URL? = nil,
        projectName: String = "orgos",
        requiredServices: [String] = ["postgres", "redis", "minio", "api", "web", "worker", "tool-worker", "sandbox"],
        environment: [String: String] = ProcessInfo.processInfo.environment,
        runner: any RuntimeCommandRunning = SystemRuntimeCommandRunner(),
        secretsProvider: @escaping @Sendable () throws -> [String: String] = { [:] }
    ) {
        self.runtimeDirectory = runtimeDirectory
        self.composeFile = runtimeDirectory.appendingPathComponent("docker-compose.yml")
        self.envFile = envFile ?? runtimeDirectory.appendingPathComponent(".env")
        self.dockerExecutable = dockerExecutable ?? Self.findDocker()
        self.projectName = projectName
        self.requiredServices = requiredServices
        self.baseEnvironment = environment
        self.runner = runner
        self.secretsProvider = secretsProvider
    }

    public func inspect() async throws -> RuntimeObservedState {
        guard FileManager.default.fileExists(atPath: composeFile.path) else { return .notInstalled }
        guard let dockerExecutable else { throw ComposeRuntimeBackendError.dockerUnavailable }
        let result = try execute(["ps", "--all", "--format", "json"], deadline: Date().addingTimeInterval(15))
        try ensureSuccess(result, command: "compose ps")
        let services = parseServices(result.stdout)
        if services.isEmpty { return .stopped }

        let byName = Dictionary(services.map { ($0.name, $0) }, uniquingKeysWith: { first, _ in first })
        let present = requiredServices.compactMap { byName[$0] }
        if present.isEmpty { return .stopped }
        if present.count != requiredServices.count { return .degraded }
        let allRunning = present.allSatisfy { $0.state.lowercased() == "running" }
        guard allRunning else {
            if present.allSatisfy({ ["exited", "stopped", "created"].contains($0.state.lowercased()) }) {
                return .stopped
            }
            return .degraded
        }
        let unhealthy = present.contains {
            ["unhealthy", "starting"].contains($0.health?.lowercased() ?? "")
        }
        return unhealthy ? .degraded : .healthy
    }

    public func start(deadline: Date?) async throws {
        guard FileManager.default.fileExists(atPath: composeFile.path) else {
            throw ComposeRuntimeBackendError.composeFileMissing(composeFile.path)
        }
        guard dockerExecutable != nil else { throw ComposeRuntimeBackendError.dockerUnavailable }
        let end = deadline ?? Date().addingTimeInterval(300)
        let seconds = max(1, Int(ceil(end.timeIntervalSinceNow)))
        let result = try execute(["up", "-d", "--build", "--wait", "--wait-timeout", String(seconds)], deadline: end)
        try ensureSuccess(result, command: "compose up")
        let observed = try await inspect()
        guard observed == .healthy else {
            throw ComposeRuntimeBackendError.runtimeNotHealthy(observed.rawValue)
        }
    }

    public func stop(deadline: Date?) async throws {
        guard FileManager.default.fileExists(atPath: composeFile.path) else { return }
        guard dockerExecutable != nil else { throw ComposeRuntimeBackendError.dockerUnavailable }
        let end = deadline ?? Date().addingTimeInterval(120)
        let remaining = max(1, Int(ceil(end.timeIntervalSinceNow)))
        let result = try execute(["stop", "--timeout", String(min(30, remaining))], deadline: end)
        try ensureSuccess(result, command: "compose stop")
        let observed = try await inspect()
        guard observed == .stopped || observed == .notInstalled else {
            throw ComposeRuntimeBackendError.runtimeNotStopped(observed.rawValue)
        }
    }

    public func health() async throws -> [ComponentHealth] {
        guard FileManager.default.fileExists(atPath: composeFile.path) else {
            return [ComponentHealth(name: "compose", state: "not_installed")]
        }
        guard dockerExecutable != nil else {
            return [ComponentHealth(name: "compose", state: "unavailable", detail: "Docker CLI was not found.")]
        }
        let result = try execute(["ps", "--all", "--format", "json"], deadline: Date().addingTimeInterval(15))
        try ensureSuccess(result, command: "compose ps")
        let services = parseServices(result.stdout)
        let byName = Dictionary(services.map { ($0.name, $0) }, uniquingKeysWith: { first, _ in first })
        return requiredServices.map { name in
            guard let service = byName[name] else {
                return ComponentHealth(name: name, state: "missing")
            }
            return ComponentHealth(
                name: name,
                state: service.health ?? service.state,
                detail: service.state
            )
        }
    }

    private func execute(_ composeArguments: [String], deadline: Date) throws -> RuntimeCommandResult {
        guard let dockerExecutable else { throw ComposeRuntimeBackendError.dockerUnavailable }
        var arguments = ["compose", "--project-name", projectName, "--project-directory", runtimeDirectory.path]
        if FileManager.default.fileExists(atPath: envFile.path) {
            arguments += ["--env-file", envFile.path]
        }
        arguments += ["-f", composeFile.path]
        arguments += composeArguments
        var environment = baseEnvironment
        // Runtime secrets are read at operation time by the Supervisor. They are
        // passed only to the child CLI process and are never written to .env.
        environment.merge(try secretsProvider()) { _, secret in secret }
        environment["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/Applications/Docker.app/Contents/Resources/bin"
        return try runner.run(
            executable: dockerExecutable,
            arguments: arguments,
            environment: environment,
            workingDirectory: runtimeDirectory,
            deadline: deadline
        )
    }

    private func ensureSuccess(_ result: RuntimeCommandResult, command: String) throws {
        guard result.exitCode == 0 else {
            let detail = result.stderr.isEmpty ? result.stdout : result.stderr
            throw ComposeRuntimeBackendError.commandFailed(command, detail)
        }
    }

    private func parseServices(_ output: String) -> [ComposeServiceStatus] {
        let trimmed = output.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return [] }
        let data = Data(trimmed.utf8)
        if let values = try? JSONSerialization.jsonObject(with: data) as? [[String: Any]] {
            return values.compactMap(ComposeServiceStatus.init)
        }
        if let value = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let service = ComposeServiceStatus(value) {
            return [service]
        }
        return trimmed.split(separator: "\n").compactMap { line in
            guard let data = String(line).data(using: .utf8),
                  let value = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return nil }
            return ComposeServiceStatus(value)
        }
    }

    private static func findDocker() -> URL? {
        let candidates = [
            "/opt/homebrew/bin/docker",
            "/usr/local/bin/docker",
            "/Applications/Docker.app/Contents/Resources/bin/docker",
            "/usr/bin/docker"
        ]
        return candidates.first(where: { FileManager.default.isExecutableFile(atPath: $0) })
            .map { URL(fileURLWithPath: $0) }
    }
}

private struct ComposeServiceStatus {
    let name: String
    let state: String
    let health: String?

    init?(_ value: [String: Any]) {
        guard let name = (value["Service"] ?? value["service"]) as? String,
              let state = (value["State"] ?? value["state"]) as? String else { return nil }
        self.name = name
        self.state = state
        let rawHealth = (value["Health"] ?? value["health"]) as? String
        self.health = rawHealth?.isEmpty == true ? nil : rawHealth
    }
}

public enum RuntimeCommandRunnerError: LocalizedError {
    case outputFileUnavailable

    public var errorDescription: String? {
        "Could not create temporary command output files."
    }
}

public enum ComposeRuntimeBackendError: LocalizedError {
    case dockerUnavailable
    case composeFileMissing(String)
    case commandFailed(String, String)
    case runtimeNotHealthy(String)
    case runtimeNotStopped(String)

    public var errorDescription: String? {
        switch self {
        case .dockerUnavailable:
            return "Docker CLI or daemon is unavailable. Start the optional development Docker backend."
        case .composeFileMissing(let path):
            return "Compose manifest is missing: \(path)"
        case .commandFailed(let command, let detail):
            return detail.isEmpty ? "\(command) failed." : "\(command) failed: \(detail)"
        case .runtimeNotHealthy(let state):
            return "Runtime did not become healthy (observed state: \(state))."
        case .runtimeNotStopped(let state):
            return "Runtime did not stop (observed state: \(state))."
        }
    }
}
