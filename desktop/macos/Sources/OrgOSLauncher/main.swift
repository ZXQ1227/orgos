import AppKit
import SwiftUI

@MainActor
final class LauncherModel: ObservableObject {
    @Published var status = "准备就绪"
    @Published var detail = "OrgOS 会在你的 Mac 本机运行。首次启动需要构建容器，可能需要几分钟。"
    @Published var isBusy = false
    @Published var log = ""
    @Published var apiKey = ""
    @Published var model = ""
    @Published var baseURL = "https://api.openai.com/v1"
    @Published var showSettings = false
    @Published var dockerReady = false

    private let appSupport = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/OrgOS", isDirectory: true)
    private var runtime: URL {
        Bundle.main.resourceURL!.appendingPathComponent("OrgOSRuntime", isDirectory: true)
    }
    private var envFile: URL { appSupport.appendingPathComponent(".env") }
    private var composeFile: URL { runtime.appendingPathComponent("docker-compose.yml") }

    init() {
        do {
            try prepareConfiguration()
            loadConfiguration()
        } catch {
            status = "初始化失败"
            detail = error.localizedDescription
        }
        Task { await checkDocker() }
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

    private func loadConfiguration() {
        let values = read()
        apiKey = values["AGENT_RUNTIME_API_KEY"] ?? ""
        model = values["PLANNER_MODEL"] ?? ""
        baseURL = values["AGENT_RUNTIME_API_BASE_URL"] ?? "https://api.openai.com/v1"
    }

    func saveConfiguration() {
        var values = read()
        values["AGENT_RUNTIME_API_KEY"] = apiKey
        values["PLANNER_API_KEY"] = apiKey
        values["AGENT_RUNTIME_API_BASE_URL"] = baseURL
        values["PLANNER_API_BASE_URL"] = baseURL
        values["PLANNER_MODEL"] = model
        values["AGENT_RUNTIME_TIMEOUT_SECONDS"] = "90"
        values["PLANNER_TIMEOUT_SECONDS"] = "45"
        do {
            try write(values)
            status = "配置已保存"
            detail = "模型配置保存在本机用户目录，文件权限仅当前用户可读写。"
            showSettings = false
        } catch {
            status = "保存失败"
            detail = error.localizedDescription
        }
    }

    var dockerInstalled: Bool { dockerPath() != nil }

    func launchDockerDesktop() {
        let app = URL(fileURLWithPath: "/Applications/Docker.app")
        guard FileManager.default.fileExists(atPath: app.path) else {
            openDockerDownload()
            return
        }
        NSWorkspace.shared.open(app)
        status = "正在启动 Docker Desktop"
        detail = "Docker Desktop 启动后，请点击重新检测。"
    }

    private func dockerPath() -> String? {
        let candidates = [
            "/usr/local/bin/docker",
            "/opt/homebrew/bin/docker",
            "/Applications/Docker.app/Contents/Resources/bin/docker"
        ]
        return candidates.first { FileManager.default.isExecutableFile(atPath: $0) }
    }

    private func execute(_ arguments: [String], timeout: TimeInterval = 1800) async throws -> String {
        guard let docker = dockerPath() else {
            throw LauncherError.message("没有找到 Docker CLI。请先安装并启动 Docker Desktop。")
        }
        let executable = docker
        let compose = composeFile.path
        let env = envFile.path
        let directory = runtime.path
        return try await Task.detached(priority: .userInitiated) {
            let process = Process()
            process.executableURL = URL(fileURLWithPath: executable)
            process.arguments = ["compose", "--project-name", "orgos", "--project-directory", directory, "--env-file", env, "-f", compose] + arguments
            process.currentDirectoryURL = URL(fileURLWithPath: directory)
            var environment = ProcessInfo.processInfo.environment
            environment["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/Applications/Docker.app/Contents/Resources/bin"
            process.environment = environment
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

    func checkDocker() async {
        guard dockerPath() != nil else {
            dockerReady = false
            status = "需要安装 Docker Desktop"
            detail = "OrgOS 使用本机容器运行数据库、API、Agent Worker 和沙箱。请安装 Docker Desktop 后返回。"
            return
        }
        do {
            _ = try await execute(["info"], timeout: 20)
            dockerReady = true
            status = "Docker 已就绪"
            detail = "本机运行环境正常，可以启动 OrgOS 工作台。"
        } catch {
            dockerReady = false
            status = "等待 Docker Desktop 启动"
            detail = "请启动 Docker Desktop，等待状态栏中的 Docker 图标变为运行中，然后点击重新检测。"
        }
    }

    func openDockerDownload() {
        NSWorkspace.shared.open(URL(string: "https://www.docker.com/products/docker-desktop/")!)
    }

    func start() {
        guard !isBusy else { return }
        isBusy = true
        status = "正在启动 OrgOS"
        detail = "首次启动会下载基础镜像并构建本地服务，请保持网络连接。"
        log = ""
        Task {
            do {
                _ = try await execute(["up", "-d", "--build"])
                log = "容器已启动。正在等待工作台就绪…"
                var ready = false
                for _ in 0..<60 {
                    try? await Task.sleep(for: .seconds(2))
                    if (try? await execute(["ps", "--status", "running"])) != nil {
                        let result = try? await URLSession.shared.data(from: URL(string: "http://127.0.0.1:3000")!)
                        if result != nil { ready = true; break }
                    }
                }
                guard ready else { throw LauncherError.message("容器已启动，但工作台在 120 秒内未就绪。可以查看日志或重试。") }
                status = "OrgOS 已启动"
                detail = "工作台已在本机运行。你可以打开浏览器开始管理 AI 公司。"
                NSWorkspace.shared.open(URL(string: "http://127.0.0.1:3000")!)
            } catch {
                status = "启动未完成"
                detail = error.localizedDescription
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
                status = "OrgOS 已停止"
                detail = "数据保留在本机 Docker volumes 中。下次启动可以继续使用。"
            } catch {
                status = "停止失败"
                detail = error.localizedDescription
            }
            isBusy = false
        }
    }

    func openWorkbench() {
        NSWorkspace.shared.open(URL(string: "http://127.0.0.1:3000")!)
    }

    func openLogs() {
        Task {
            do {
                let output = try await execute(["logs", "--tail", "180"])
                log = output
            } catch {
                log = error.localizedDescription
            }
        }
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
            HStack(spacing: 12) {
                ZStack {
                    RoundedRectangle(cornerRadius: 13).fill(Color(red: 0.13, green: 0.30, blue: 0.21))
                    Text("O").font(.system(size: 28, weight: .semibold, design: .rounded)).foregroundStyle(.white)
                }.frame(width: 48, height: 48)
                VStack(alignment: .leading, spacing: 3) {
                    Text("OrgOS").font(.system(size: 21, weight: .semibold))
                    Text("Your AI Company, Running Locally").font(.system(size: 11)).foregroundStyle(.secondary)
                }
                Spacer()
                Button { model.showSettings = true } label: { Label("模型配置", systemImage: "slider.horizontal.3") }
            }
            .padding(22)

            Divider()
            VStack(alignment: .leading, spacing: 16) {
                HStack(spacing: 10) {
                    Circle().fill(model.status.contains("已启动") ? .green : (model.dockerReady ? .blue : .orange)).frame(width: 9, height: 9)
                    Text(model.status).font(.system(size: 16, weight: .semibold))
                    Spacer()
                    Button("重新检测") { Task { await model.checkDocker() } }.disabled(model.isBusy)
                }
                Text(model.detail).font(.system(size: 12)).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)

                if !model.dockerReady {
                    HStack {
                        if model.dockerInstalled {
                            Button("启动 Docker Desktop") { model.launchDockerDesktop() }.buttonStyle(.borderedProminent)
                        } else {
                            Button("下载 Docker Desktop") { model.openDockerDownload() }.buttonStyle(.borderedProminent)
                        }
                        Button("检测 Docker 状态") { Task { await model.checkDocker() } }.buttonStyle(.bordered)
                    }
                } else {
                    HStack(spacing: 10) {
                        Button { model.start() } label: {
                            Label(model.isBusy ? "正在处理…" : "启动 OrgOS", systemImage: "play.fill")
                                .frame(minWidth: 130)
                        }
                        .buttonStyle(.borderedProminent)
                        .tint(Color(red: 0.16, green: 0.37, blue: 0.26))
                        .disabled(model.isBusy)
                        Button("打开工作台") { model.openWorkbench() }.disabled(model.isBusy)
                        Button("停止服务") { model.stop() }.disabled(model.isBusy)
                        Button("查看服务日志") { model.openLogs() }.disabled(model.isBusy)
                        Spacer()
                    }
                }

                if !model.log.isEmpty {
                    VStack(alignment: .leading, spacing: 7) {
                        HStack {
                            Text("运行日志").font(.system(size: 12, weight: .semibold))
                            Spacer()
                            Button("刷新日志") { model.openLogs() }
                        }
                        ScrollView {
                            Text(model.log).font(.system(size: 10, design: .monospaced)).frame(maxWidth: .infinity, alignment: .leading).textSelection(.enabled)
                        }.frame(height: 130).padding(10).background(Color(nsColor: .textBackgroundColor).opacity(0.7)).clipShape(RoundedRectangle(cornerRadius: 8))
                    }
                }
                Spacer(minLength: 0)
                HStack {
                    Label("仅本机访问", systemImage: "lock.fill")
                    Spacer()
                    Text("http://127.0.0.1:3000").textSelection(.enabled)
                }.font(.system(size: 10)).foregroundStyle(.secondary)
            }
            .padding(22)
        }
        .frame(minWidth: 560, minHeight: 370)
        .sheet(isPresented: $model.showSettings) {
            SettingsView(model: model)
        }
    }
}

struct SettingsView: View {
    @ObservedObject var model: LauncherModel
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 15) {
            Text("模型与服务配置").font(.system(size: 19, weight: .semibold))
            Text("可先跳过配置。没有模型密钥时，工作台仍可打开，但需要模型的 Agent 执行能力不可用。").font(.system(size: 11)).foregroundStyle(.secondary)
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
                Text("规划模型 ID（Agent 模型可在 Agent 名册中单独设置）").font(.system(size: 11, weight: .medium))
                TextField("例如 gpt-4.1", text: $model.model).textFieldStyle(.roundedBorder)
            }
            HStack {
                Spacer()
                Button("取消") { dismiss() }
                Button("保存配置") { model.saveConfiguration(); dismiss() }.buttonStyle(.borderedProminent)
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
