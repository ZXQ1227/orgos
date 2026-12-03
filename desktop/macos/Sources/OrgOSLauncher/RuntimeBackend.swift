import AppKit
import Foundation

/// 本机运行时的可用状态。
enum RuntimeAvailability: Equatable {
    case notInstalled
    case unavailable
    case ready
}

enum RuntimeError: LocalizedError {
    case dockerMissing
    case commandFailed(String)
    case workbenchTimeout

    var errorDescription: String? {
        switch self {
        case .dockerMissing:
            return "没有找到 Docker CLI。请先安装并启动 Docker Desktop。"
        case .commandFailed(let output):
            return output.isEmpty ? "运行时命令失败" : output
        case .workbenchTimeout:
            return "容器已启动，但工作台在 180 秒内未就绪。可以查看日志或重试。"
        }
    }
}

/// Runtime Backend 抽象（ADR-0002 / ADR-0004）。
///
/// SwiftUI 状态模型只依赖该协议，不直接执行 Compose 或 shell 操作。
/// 未来以 Managed VM 后端（ADR-0003）替换本实现时，Launcher 状态层无需改动。
protocol RuntimeBackend: AnyObject {
    /// 检测运行时可用性（守护进程安装与运行状态）。
    func checkAvailability() async -> RuntimeAvailability
    /// 启动宿主守护进程（如 Docker Desktop）。返回是否成功拉起。
    func launchSupervisor() -> Bool
    /// 宿主守护进程的下载地址（未安装时引导）。
    var supervisorInstallURL: URL { get }
    /// 启动运行时并等待工作台就绪；进度通过 onProgress 上报。
    func start(onProgress: @escaping (String) -> Void) async throws
    /// 停止运行时（保留数据卷）。
    func stop() async throws
    /// 拉取服务日志（原始输出，脱敏由 UI 层负责）。
    func logs(tail: Int) async throws -> String
    /// 工作台地址。
    func workbenchURL() -> URL
    /// 工作台健康探测。
    func isWorkbenchHealthy() async -> Bool
}

/// 基于 Docker Compose 的运行时后端实现。
///
/// 凭据通过进程环境变量注入（凭据注入），不写入磁盘配置文件。
final class ComposeRuntimeBackend: RuntimeBackend {
    private let runtimeDirectory: URL
    private let composeFile: URL
    private let envFile: URL
    private let secretsProvider: () -> [String: String]

    init(
        runtimeDirectory: URL,
        envFile: URL,
        secretsProvider: @escaping () -> [String: String]
    ) {
        self.runtimeDirectory = runtimeDirectory
        self.composeFile = runtimeDirectory.appendingPathComponent("docker-compose.yml")
        self.envFile = envFile
        self.secretsProvider = secretsProvider
    }

    let supervisorInstallURL = URL(string: "https://www.docker.com/products/docker-desktop/")!

    private func dockerPath() -> String? {
        let candidates = [
            "/usr/local/bin/docker",
            "/opt/homebrew/bin/docker",
            "/Applications/Docker.app/Contents/Resources/bin/docker"
        ]
        return candidates.first { FileManager.default.isExecutableFile(atPath: $0) }
    }

    func checkAvailability() async -> RuntimeAvailability {
        guard dockerPath() != nil else { return .notInstalled }
        do {
            _ = try await execute(["info"], timeout: 20)
            return .ready
        } catch {
            return .unavailable
        }
    }

    func launchSupervisor() -> Bool {
        let app = URL(fileURLWithPath: "/Applications/Docker.app")
        guard FileManager.default.fileExists(atPath: app.path) else { return false }
        NSWorkspace.shared.open(app)
        return true
    }

    private func execute(_ arguments: [String], timeout: TimeInterval = 1800) async throws -> String {
        guard let docker = dockerPath() else { throw RuntimeError.dockerMissing }
        let executable = docker
        let compose = composeFile.path
        let env = envFile.path
        let directory = runtimeDirectory.path
        let injectedSecrets = secretsProvider()
        let deadline = Date().addingTimeInterval(timeout)
        return try await Task.detached(priority: .userInitiated) {
            let process = Process()
            process.executableURL = URL(fileURLWithPath: executable)
            process.arguments = [
                "compose", "--project-name", "orgos", "--project-directory", directory,
                "--env-file", env, "-f", compose
            ] + arguments
            process.currentDirectoryURL = URL(fileURLWithPath: directory)
            var environment = ProcessInfo.processInfo.environment
            environment["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/Applications/Docker.app/Contents/Resources/bin"
            // 凭据注入：密钥只经进程环境传递给 Compose，不落盘。
            for (key, value) in injectedSecrets {
                environment[key] = value
            }
            process.environment = environment
            let pipe = Pipe()
            process.standardOutput = pipe
            process.standardError = pipe
            try process.run()
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            process.waitUntilExit()
            if Date() > deadline {
                process.terminate()
            }
            let output = String(data: data, encoding: .utf8) ?? ""
            if process.terminationStatus != 0 {
                throw RuntimeError.commandFailed(output.isEmpty ? "Docker 命令失败（\(process.terminationStatus)）" : output)
            }
            return output
        }.value
    }

    func start(onProgress: @escaping (String) -> Void) async throws {
        onProgress("容器已启动。正在等待工作台就绪…")
        _ = try await execute(["up", "-d", "--build"])
        onProgress("容器已启动。正在等待工作台就绪…")
        for _ in 0..<90 {
            try? await Task.sleep(for: .seconds(2))
            if (try? await execute(["ps", "--status", "running"])) != nil {
                if await isWorkbenchHealthy() { return }
            }
        }
        throw RuntimeError.workbenchTimeout
    }

    func stop() async throws {
        _ = try await execute(["stop"])
    }

    func logs(tail: Int) async throws -> String {
        try await execute(["logs", "--tail", String(tail)], timeout: 60)
    }

    func workbenchURL() -> URL {
        URL(string: "http://127.0.0.1:3000")!
    }

    func isWorkbenchHealthy() async -> Bool {
        var request = URLRequest(url: workbenchURL())
        request.timeoutInterval = 5
        guard let (_, response) = try? await URLSession.shared.data(for: request),
              let http = response as? HTTPURLResponse else { return false }
        return (200..<400).contains(http.statusCode)
    }
}
