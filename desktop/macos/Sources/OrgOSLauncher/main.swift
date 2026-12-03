import AppKit
import SwiftUI

@MainActor
final class LauncherModel: ObservableObject {
    @Published var status = "准备就绪"
    @Published var detail = "OrgOS 桌面工作台"
    @Published var isBusy = false
    @Published var log = ""
    @Published var apiKey = ""
    @Published var model = ""
    @Published var baseURL = "https://api.openai.com/v1"
    @Published var showSettings = false
    @Published var dockerReady = false
    @Published var reloadID = 0
    @Published var workspaceLoaded = false
    @Published var workspaceError: String?

    let connection = RuntimeConnectionManager()
    private let appSupport = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/OrgOS", isDirectory: true)
    private var runtime: URL {
        (Bundle.main.resourceURL ?? Bundle.main.bundleURL)
            .appendingPathComponent("OrgOSRuntime", isDirectory: true)
    }
    private var envFile: URL { appSupport.appendingPathComponent(".env") }
    private var composeFile: URL { runtime.appendingPathComponent("docker-compose.yml") }
    let workspaceURL = URL(string: "http://127.0.0.1:3000")!

    init() {
        do {
            try prepareConfiguration()
            try migrateProviderCredentials()
            loadConfiguration()
        } catch {
            status = "初始化失败"
            detail = error.localizedDescription
        }
        Task { await refreshStatus() }
    }

    private func prepareConfiguration() throws {
        try FileManager.default.createDirectory(at: appSupport, withIntermediateDirectories: true)
        guard !FileManager.default.fileExists(atPath: envFile.path) else { return }
        let values: [String: String] = [
            "POSTGRES_DB": "orgos",
            "POSTGRES_USER": "orgos",
            "POSTGRES_PASSWORD": Self.secret(),
            "MINIO_ROOT_USER": "orgos-local",
            "MINIO_ROOT_PASSWORD": Self.secret(),
            "PLANNER_API_BASE_URL": "https://api.openai.com/v1",
            "PLANNER_API_KEY": "",
            "PLANNER_MODEL": "",
            "PLANNER_TIMEOUT_SECONDS": "45",
            "AGENT_RUNTIME_API_BASE_URL": "https://api.openai.com/v1",
            "AGENT_RUNTIME_API_KEY": "",
            "AGENT_RUNTIME_TIMEOUT_SECONDS": "90",
            "AGENT_RUNTIME_INPUT_PRICE_PER_1M_MICROS": "",
            "AGENT_RUNTIME_OUTPUT_PRICE_PER_1M_MICROS": "",
            "SANDBOX_PYTHON_ENABLED": "false",
            "TOOL_LEASE_SECONDS": "180",
            "TOOL_LEASE_HEARTBEAT_SECONDS": "30",
            "RECOVERY_EVIDENCE_HMAC_KEYS": "{}",
            "APPROVAL_TOKEN_SECRET": Self.secret()
        ]
        try write(values)
    }

    private static func secret() -> String {
        let bytes = (0..<48).map { _ in UInt8.random(in: 0...255) }
        return Data(bytes).base64EncodedString()
    }

    private func read() -> [String: String] {
        guard let raw = try? String(contentsOf: envFile, encoding: .utf8) else { return [:] }
        return Dictionary(uniqueKeysWithValues: raw.split(separator: "\n").compactMap { line in
            guard let index = line.firstIndex(of: "=") else { return nil }
            return (String(line[..<index]), String(line[line.index(after: index)...]))
        })
    }

    private func write(_ values: [String: String]) throws {
        let content = values.keys.sorted().map { "\($0)=\(values[$0] ?? "")" }.joined(separator: "\n") + "\n"
        try content.write(to: envFile, atomically: true, encoding: .utf8)
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: envFile.path)
    }

    private func migrateProviderCredentials() throws {
        var values = read()
        for key in ["AGENT_RUNTIME_API_KEY", "PLANNER_API_KEY"] {
            if let legacy = values[key], !legacy.isEmpty, KeychainCredentialStore.read(account: key) == nil {
                try KeychainCredentialStore.write(legacy, account: key)
            }
            values[key] = ""
        }
        try write(values)
    }

    private func loadConfiguration() {
        let values = read()
        apiKey = KeychainCredentialStore.read(account: "AGENT_RUNTIME_API_KEY")
            ?? KeychainCredentialStore.read(account: "PLANNER_API_KEY") ?? ""
        model = values["PLANNER_MODEL"] ?? ""
        baseURL = values["AGENT_RUNTIME_API_BASE_URL"] ?? "https://api.openai.com/v1"
    }

    func saveConfiguration() {
        do {
            try KeychainCredentialStore.write(apiKey, account: "AGENT_RUNTIME_API_KEY")
            try KeychainCredentialStore.write(apiKey, account: "PLANNER_API_KEY")
            var values = read()
            values["AGENT_RUNTIME_API_KEY"] = ""
            values["PLANNER_API_KEY"] = ""
            values["AGENT_RUNTIME_API_BASE_URL"] = baseURL
            values["PLANNER_API_BASE_URL"] = baseURL
            values["PLANNER_MODEL"] = model
            values["AGENT_RUNTIME_TIMEOUT_SECONDS"] = "90"
            values["PLANNER_TIMEOUT_SECONDS"] = "45"
            try write(values)
            status = "配置已保存"
            detail = "API Key 已保存到 macOS 钥匙串；服务启动时由桌面端注入进程环境。"
            showSettings = false
        } catch {
            status = "保存失败"
            detail = error.localizedDescription
        }
    }

    var dockerInstalled: Bool { dockerPath() != nil }

    private func dockerPath() -> String? {
        [
            "/usr/local/bin/docker",
            "/opt/homebrew/bin/docker",
            "/Applications/Docker.app/Contents/Resources/bin/docker"
        ].first { FileManager.default.isExecutableFile(atPath: $0) }
    }

    func launchDockerDesktop() {
        let app = URL(fileURLWithPath: "/Applications/Docker.app")
        guard FileManager.default.fileExists(atPath: app.path) else {
            NSWorkspace.shared.open(URL(string: "https://www.docker.com/products/docker-desktop/")!)
            return
        }
        NSWorkspace.shared.open(app)
        status = "正在启动 Docker Desktop"
        detail = "Docker Desktop 启动后，请重新检测本地服务。"
    }

    private func execute(_ arguments: [String], timeout: TimeInterval = 1800) async throws -> String {
        guard let docker = dockerPath() else {
            throw LauncherError.message("没有找到 Docker CLI。请先安装并启动 Docker Desktop。")
        }
        let executable = docker
        let compose = composeFile.path
        let env = envFile.path
        let directory = runtime.path
        var injected = ProcessInfo.processInfo.environment
        injected["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/Applications/Docker.app/Contents/Resources/bin"
        injected["AGENT_RUNTIME_API_KEY"] = KeychainCredentialStore.read(account: "AGENT_RUNTIME_API_KEY") ?? ""
        injected["PLANNER_API_KEY"] = KeychainCredentialStore.read(account: "PLANNER_API_KEY") ?? ""
        return try await Task.detached(priority: .userInitiated) {
            let process = Process()
            process.executableURL = URL(fileURLWithPath: executable)
            process.arguments = ["compose", "--project-name", "orgos", "--project-directory", directory, "--env-file", env, "-f", compose] + arguments
            process.currentDirectoryURL = URL(fileURLWithPath: directory)
            process.environment = injected
            let pipe = Pipe()
            process.standardOutput = pipe
            process.standardError = pipe
            try process.run()
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            process.waitUntilExit()
            let output = String(data: data, encoding: .utf8) ?? ""
            if process.terminationStatus != 0 {
                throw LauncherError.message(output.isEmpty ? "Docker 命令失败（\(process.terminationStatus)）" : output)
            }
            return output
        }.value
    }

    func refreshStatus() async {
        guard dockerPath() != nil else {
            dockerReady = false
            status = "需要 Docker Desktop"
            detail = "当前版本仍通过 Docker Compose 启动本地服务。"
            return
        }
        do {
            _ = try await execute(["info"], timeout: 20)
            dockerReady = true
            await connection.check()
            if case .connected = connection.apiState {
                status = "OrgOS 服务已连接"
                detail = "API 与 Workspace 状态已分别检测。"
            } else {
                status = "本地服务尚未启动"
                detail = "Docker 已就绪。启动 OrgOS 后，Workspace 将显示在此窗口内。"
            }
        } catch {
            dockerReady = false
            status = "等待 Docker Desktop 启动"
            detail = "请启动 Docker Desktop，等待其就绪后重新检测。"
        }
    }

    func start() {
        guard !isBusy else { return }
        isBusy = true
        status = "正在启动 OrgOS"
        detail = "正在启动本地服务，首次启动可能需要下载镜像。"
        log = ""
        Task {
            do {
                _ = try await execute(["up", "-d", "--build"])
                var ready = false
                for _ in 0..<90 {
                    try? await Task.sleep(for: .seconds(2))
                    await connection.check()
                    if case .connected = connection.apiState,
                       await connection.workspaceIsReady() {
                        ready = true
                        break
                    }
                }
                guard ready else {
                    throw LauncherError.message("服务已提交启动，但 API 或 Workspace 在 180 秒内未就绪。请查看诊断日志。")
                }
                reloadID += 1
                workspaceLoaded = false
                workspaceError = nil
                status = "OrgOS 已就绪"
                detail = "工作台已嵌入桌面窗口。"
            } catch {
                status = "启动未完成"
                detail = error.localizedDescription
                await openLogs()
            }
            isBusy = false
        }
    }

    func stop() {
        guard !isBusy else { return }
        isBusy = true
        status = "正在停止 OrgOS"
        Task {
            do {
                _ = try await execute(["stop"])
                workspaceLoaded = false
                await connection.check()
                status = "OrgOS 已停止"
                detail = "本地数据保留。下次启动可继续使用。"
            } catch {
                status = "停止失败"
                detail = error.localizedDescription
            }
            isBusy = false
        }
    }

    func openLogs() async {
        do {
            let output = try await execute(["logs", "--tail", "180"])
            var sanitized = output
            for value in read().values where value.count > 8 {
                sanitized = sanitized.replacingOccurrences(of: value, with: "[REDACTED]")
            }
            if !apiKey.isEmpty { sanitized = sanitized.replacingOccurrences(of: apiKey, with: "[REDACTED]") }
            log = sanitized
        } catch {
            log = error.localizedDescription
        }
    }

    func reloadWorkspace() {
        reloadID += 1
        workspaceLoaded = false
        workspaceError = nil
    }
}

enum LauncherError: LocalizedError {
    case message(String)
    var errorDescription: String? {
        if case let .message(value) = self { return value }
        return "未知错误"
    }
}

struct ContentView: View {
    @StateObject private var model = LauncherModel()

    var body: some View {
        VStack(spacing: 0) {
            header
            Divider()
            if case .connected = model.connection.apiState,
               case .connected = model.connection.workspaceState {
                WorkspaceWebView(url: model.workspaceURL, reloadID: model.reloadID) { loaded, error in
                    model.workspaceLoaded = loaded
                    model.workspaceError = error
                }
                .overlay(alignment: .top) {
                    if !model.workspaceLoaded {
                        VStack(spacing: 10) {
                            ProgressView()
                            Text(model.workspaceError ?? "正在加载 OrgOS 工作台…")
                                .font(.system(size: 12))
                                .foregroundStyle(.secondary)
                        }
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .background(.regularMaterial)
                    }
                }
            } else {
                disconnectedView
            }
            Divider()
            footer
        }
        .frame(minWidth: 900, minHeight: 620)
        .sheet(isPresented: $model.showSettings) {
            SettingsView(model: model)
        }
        .task { await model.refreshStatus() }
    }

    private var header: some View {
        HStack(spacing: 12) {
            ZStack {
                RoundedRectangle(cornerRadius: 11)
                    .fill(Color(red: 0.13, green: 0.30, blue: 0.21))
                Text("O")
                    .font(.system(size: 25, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white)
            }
            .frame(width: 40, height: 40)
            VStack(alignment: .leading, spacing: 2) {
                Text("OrgOS").font(.system(size: 17, weight: .semibold))
                Text("Agent Operating System").font(.system(size: 10)).foregroundStyle(.secondary)
            }
            Spacer()
            connectionIndicator("API", state: model.connection.apiState)
            connectionIndicator("Workspace", state: model.connection.workspaceState)
            Button { model.showSettings = true } label: {
                Image(systemName: "gearshape").frame(width: 28, height: 28)
            }
            .buttonStyle(.borderless)
            .help("设置")
        }
        .padding(.horizontal, 18)
        .padding(.vertical, 12)
    }

    @ViewBuilder
    private func connectionIndicator(_ title: String, state: RuntimeConnectionManager.State) -> some View {
        HStack(spacing: 5) {
            Circle()
                .fill(stateColor(state))
                .frame(width: 7, height: 7)
            Text(title)
            Text(state.label).foregroundStyle(.secondary)
        }
        .font(.system(size: 10))
        .padding(.horizontal, 9)
        .padding(.vertical, 6)
        .background(Color.secondary.opacity(0.08))
        .clipShape(Capsule())
    }

    private func stateColor(_ state: RuntimeConnectionManager.State) -> Color {
        switch state {
        case .checking: return .orange
        case .connected: return .green
        case .unavailable: return .red
        }
    }

    private var disconnectedView: some View {
        VStack(spacing: 15) {
            Image(systemName: "desktopcomputer")
                .font(.system(size: 42, weight: .light))
                .foregroundStyle(.secondary)
            Text(model.status).font(.system(size: 19, weight: .semibold))
            Text(model.detail)
                .font(.system(size: 12))
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 430)
            if !model.dockerReady {
                Button("启动 Docker Desktop") { model.launchDockerDesktop() }
                    .buttonStyle(.borderedProminent)
            } else {
                Button {
                    model.start()
                } label: {
                    Label(model.isBusy ? "正在启动…" : "启动 OrgOS", systemImage: "play.fill")
                        .frame(minWidth: 140)
                }
                .buttonStyle(.borderedProminent)
                .disabled(model.isBusy)
            }
            HStack(spacing: 12) {
                Button("重新检测") { Task { await model.refreshStatus() } }
                Button("查看诊断日志") { Task { await model.openLogs() } }
                Button("停止服务") { model.stop() }.disabled(model.isBusy)
            }
            if !model.log.isEmpty {
                ScrollView {
                    Text(model.log)
                        .font(.system(size: 10, design: .monospaced))
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .textSelection(.enabled)
                }
                .frame(maxWidth: 620, maxHeight: 160)
                .padding(10)
                .background(Color.secondary.opacity(0.07))
                .clipShape(RoundedRectangle(cornerRadius: 8))
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .padding(30)
    }

    private var footer: some View {
        HStack(spacing: 12) {
            Label("本地 Runtime", systemImage: "lock.fill")
            Text("127.0.0.1")
            Spacer()
            Button("刷新工作台") { model.reloadWorkspace() }
            Button("诊断") { Task { await model.openLogs() } }
            Button("停止") { model.stop() }.disabled(model.isBusy)
        }
        .font(.system(size: 10))
        .foregroundStyle(.secondary)
        .padding(.horizontal, 16)
        .padding(.vertical, 9)
    }
}

struct SettingsView: View {
    @ObservedObject var model: LauncherModel
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 15) {
            Text("模型与服务配置").font(.system(size: 19, weight: .semibold))
            Text("API Key 保存到 macOS 钥匙串。桌面端在启动服务时将其注入进程环境，不写入普通配置文件。")
                .font(.system(size: 11))
                .foregroundStyle(.secondary)
            VStack(alignment: .leading, spacing: 6) {
                Text("OpenAI 兼容 API 地址").font(.system(size: 11, weight: .medium))
                TextField("https://api.openai.com/v1", text: $model.baseURL)
                    .textFieldStyle(.roundedBorder)
            }
            VStack(alignment: .leading, spacing: 6) {
                Text("API Key").font(.system(size: 11, weight: .medium))
                SecureField("sk-…", text: $model.apiKey).textFieldStyle(.roundedBorder)
            }
            VStack(alignment: .leading, spacing: 6) {
                Text("规划模型 ID").font(.system(size: 11, weight: .medium))
                TextField("例如 gpt-4.1", text: $model.model).textFieldStyle(.roundedBorder)
            }
            HStack {
                Spacer()
                Button("取消") { dismiss() }
                Button("保存配置") { model.saveConfiguration(); dismiss() }
                    .buttonStyle(.borderedProminent)
            }
        }
        .padding(22)
        .frame(width: 440)
    }
}

@main
struct OrgOSLauncherApp: App {
    var body: some Scene {
        WindowGroup {
            ContentView()
        }
        .windowResizability(.contentSize)
    }
}
