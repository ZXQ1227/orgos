import AppKit
import SwiftUI
import OrgOSSupervisorCore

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
    @Published var isUpgradingRuntime = false
    @Published var supervisorStatus = "检测中"
    @Published var supervisorDetail = ""

    let connection = RuntimeConnectionManager()
    private let supervisor = SupervisorLifecycleManager()
    private let secrets = SecretStore.shared
    private let runtimeDirectory: URL
    private let appSupport = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Application Support/OrgOS", isDirectory: true)
    private var envFile: URL { appSupport.appendingPathComponent(".env") }
    private var appliedRuntimeVersionFile: URL { appSupport.appendingPathComponent(".applied-runtime-version") }
    let workspaceURL = URL(string: "http://127.0.0.1:3000")!

    // Runtime 生命周期统一经由 Backend 接口（Phase 1 验收标准 6）。
    private let backend: RuntimeBackend
    private var redactor: LogRedactor

    init() {
        let runtimeDirectory = (Bundle.main.resourceURL ?? Bundle.main.bundleURL)
            .appendingPathComponent("OrgOSRuntime", isDirectory: true)
        self.runtimeDirectory = runtimeDirectory
        backend = ComposeRuntimeBackend(
            runtimeDirectory: runtimeDirectory,
            envFile: appSupport.appendingPathComponent(".env"),
            secretsProvider: { SecretStore.shared.runtimeEnvironment() }
        )
        redactor = LogRedactor(secrets: [])
        Task {
            do {
                try prepareConfiguration()
                try migrateLegacySecrets()
                loadConfiguration()
                redactor = LogRedactor(secrets: Array(secrets.runtimeEnvironment().values))
                await refreshSupervisorStatus(installIfNeeded: true)
            } catch {
                status = "初始化失败"
                detail = error.localizedDescription
            }
        }
    }

    // MARK: - 配置（.env 仅存非敏感项；密钥一律走 Keychain）

    private func prepareConfiguration() throws {
        try FileManager.default.createDirectory(at: appSupport, withIntermediateDirectories: true)
        secrets.ensureSeedSecrets()
        guard !FileManager.default.fileExists(atPath: envFile.path) else { return }
        let values: [String: String] = [
            "POSTGRES_DB": "orgos",
            "POSTGRES_USER": "orgos",
            "MINIO_ROOT_USER": "orgos-local",
            "LLM_API_BASE_URL": "https://api.openai.com/v1",
            "LLM_MODEL": "",
            "PLANNER_TIMEOUT_SECONDS": "45",
            "AGENT_RUNTIME_TIMEOUT_SECONDS": "90",
            "SANDBOX_PYTHON_ENABLED": "false",
            "TOOL_LEASE_SECONDS": "180",
            "TOOL_LEASE_HEARTBEAT_SECONDS": "30",
            "RECOVERY_EVIDENCE_HMAC_KEYS": "{}"
        ]
        try write(values)
    }

    /// 旧版本 .env 中的明文密钥（数据库/MinIO/审批令牌/模型 Key）迁移进 Keychain 并移除。
    private func migrateLegacySecrets() throws {
        _ = try secrets.migrateLegacySecrets(envFile: envFile)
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
        apiKey = secrets.read("LLM_API_KEY")
            ?? secrets.read("AGENT_RUNTIME_API_KEY")
            ?? secrets.read("PLANNER_API_KEY")
            ?? ""
        model = values["LLM_MODEL"] ?? values["PLANNER_MODEL"] ?? ""
        baseURL = values["LLM_API_BASE_URL"] ?? values["AGENT_RUNTIME_API_BASE_URL"] ?? "https://api.openai.com/v1"
    }

    func saveConfiguration() {
        do {
            var values = read()
            values.removeValue(forKey: "LLM_API_KEY")
            values.removeValue(forKey: "AGENT_RUNTIME_API_KEY")
            values.removeValue(forKey: "PLANNER_API_KEY")
            values.removeValue(forKey: "AGENT_RUNTIME_INPUT_PRICE_PER_1M_MICROS")
            values.removeValue(forKey: "AGENT_RUNTIME_OUTPUT_PRICE_PER_1M_MICROS")
            values.removeValue(forKey: "AGENT_RUNTIME_API_BASE_URL")
            values.removeValue(forKey: "PLANNER_API_BASE_URL")
            values.removeValue(forKey: "PLANNER_MODEL")
            values["LLM_API_BASE_URL"] = baseURL
            values["LLM_MODEL"] = model
            values["AGENT_RUNTIME_TIMEOUT_SECONDS"] = "90"
            values["PLANNER_TIMEOUT_SECONDS"] = "45"
            try write(values)
            let trimmed = apiKey.trimmingCharacters(in: .whitespaces)
            _ = secrets.write("LLM_API_KEY", value: trimmed)
            secrets.remove("AGENT_RUNTIME_API_KEY")
            secrets.remove("PLANNER_API_KEY")
            redactor = LogRedactor(secrets: Array(secrets.runtimeEnvironment().values))
            status = "配置已保存"
            detail = "统一 API Key 已保存到 macOS 钥匙串；Supervisor 启动 Runtime 时按需读取，不写入普通配置文件。"
            showSettings = false
        } catch {
            status = "保存失败"
            detail = redactor.redact(error.localizedDescription)
        }
    }

    // MARK: - Runtime 生命周期（全部经由 RuntimeBackend）

    var dockerInstalled: Bool {
        FileManager.default.fileExists(atPath: "/Applications/Docker.app")
            || FileManager.default.isExecutableFile(atPath: "/opt/homebrew/bin/docker")
            || FileManager.default.isExecutableFile(atPath: "/usr/local/bin/docker")
    }

    func launchDockerDesktop() {
        if backend.launchSupervisor() {
            status = "正在启动 Docker Desktop"
            detail = "Docker Desktop 启动后，请重新检测本地服务。"
        } else {
            NSWorkspace.shared.open(backend.supervisorInstallURL)
        }
    }

    func refreshSupervisorStatus(installIfNeeded: Bool = false) async {
        do {
            if installIfNeeded { try await supervisor.ensureLoaded() }
            let response = try await supervisor.status()
            supervisorStatus = response.runtime?.observedState.rawValue ?? "unknown"
            supervisorDetail = response.runtime?.lastError ?? response.message ?? "Supervisor 已连接"
        } catch {
            supervisorStatus = "不可用"
            supervisorDetail = error.localizedDescription
        }
    }

    private func bundledRuntimeVersion() -> String? {
        let url = runtimeDirectory.appendingPathComponent(".orgos-runtime-version")
        guard let raw = try? String(contentsOf: url, encoding: .utf8) else { return nil }
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? nil : trimmed
    }

    private func appliedRuntimeVersion() -> String? {
        guard let raw = try? String(contentsOf: appliedRuntimeVersionFile, encoding: .utf8) else { return nil }
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? nil : trimmed
    }

    private func markRuntimeVersionApplied() {
        guard let bundled = bundledRuntimeVersion() else { return }
        try? FileManager.default.createDirectory(at: appSupport, withIntermediateDirectories: true)
        try? (bundled + "\n").write(to: appliedRuntimeVersionFile, atomically: true, encoding: .utf8)
    }

    func refreshStatus() async {
        await refreshSupervisorStatus(installIfNeeded: true)
        await connection.check()
        dockerReady = true
        switch supervisorStatus {
        case "healthy":
            if let bundled = bundledRuntimeVersion(), bundled != appliedRuntimeVersion(), !isBusy {
                await upgradeRuntimeToBundledVersion()
                return
            }
            if case .connected = connection.apiState {
                status = "OrgOS 服务已连接"
                detail = "Runtime 由独立 Supervisor 管理。"
            } else {
                status = "Runtime 已启动，工作台连接异常"
                detail = "请查看 Supervisor 与服务诊断日志。"
            }
        case "stopped", "not_installed":
            status = "本地 Runtime 尚未启动"
            detail = "通过 Supervisor 启动 OrgOS。本地数据将保留。"
        case "degraded", "failed", "maintenance_required":
            status = "Runtime 需要检查"
            detail = supervisorDetail
        default:
            status = "正在检查 Runtime"
            detail = supervisorDetail
        }
    }

    private func upgradeRuntimeToBundledVersion() async {
        guard !isBusy else { return }
        isBusy = true
        isUpgradingRuntime = true
        status = "正在更新本地工作台"
        detail = "检测到新版 OrgOS 应用，正在同步并重建本地服务镜像…"
        do {
            _ = try await supervisor.perform("Start")
            markRuntimeVersionApplied()
            await connection.check()
            await refreshSupervisorStatus()
            reloadID += 1
            workspaceLoaded = false
            workspaceError = nil
            status = "OrgOS 服务已更新并连接"
            detail = "工作台已同步至当前应用版本。"
        } catch {
            status = "工作台更新未完成"
            detail = redactor.redact(error.localizedDescription)
            await openLogs()
        }
        isUpgradingRuntime = false
        isBusy = false
    }

    func start() {
        guard !isBusy else { return }
        isBusy = true
        status = "正在启动 OrgOS"
        detail = "正在启动本地服务，首次启动或版本升级可能需要构建镜像。"
        log = ""
        Task {
            do {
                _ = try await supervisor.perform("Start")
                markRuntimeVersionApplied()
                await connection.check()
                await refreshSupervisorStatus()
                reloadID += 1
                workspaceLoaded = false
                workspaceError = nil
                status = "OrgOS 已就绪"
                detail = "工作台已嵌入桌面窗口。"
            } catch {
                status = "启动未完成"
                detail = redactor.redact(error.localizedDescription)
                await openLogs()
            }
            isBusy = false
        }
    }

    func rebuildAndReload() {
        Task { await upgradeRuntimeToBundledVersion() }
    }

    func stop() {
        guard !isBusy else { return }
        isBusy = true
        status = "正在停止 OrgOS"
        Task {
            do {
                _ = try await supervisor.perform("Stop")
                workspaceLoaded = false
                await connection.check()
                await refreshSupervisorStatus()
                status = "OrgOS 已停止"
                detail = "本地数据保留。下次启动可继续使用。"
            } catch {
                status = "停止失败"
                detail = redactor.redact(error.localizedDescription)
            }
            isBusy = false
        }
    }

    // MARK: - 诊断日志（统一脱敏）

    func appendLog(_ line: String) {
        log = (log.isEmpty ? "" : log + "\n") + redactor.redact(line)
    }

    func openLogs() async {
        do {
            let output = try await backend.logs(tail: 180)
            log = redactor.redact(output)
        } catch {
            log = redactor.redact(error.localizedDescription)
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
    private let brandColor = Color(red: 40.0 / 255.0, green: 92.0 / 255.0, blue: 67.0 / 255.0)
    private let canvasColor = Color(red: 245.0 / 255.0, green: 247.0 / 255.0, blue: 244.0 / 255.0)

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
                .background(canvasColor)
                .overlay(alignment: .top) {
                    if model.isUpgradingRuntime || !model.workspaceLoaded {
                        VStack(spacing: 10) {
                            ProgressView()
                            Text(
                                model.isUpgradingRuntime
                                    ? "正在更新本地 OrgOS 工作台镜像，请稍候…"
                                    : (model.workspaceError ?? "正在加载 OrgOS 工作台…")
                            )
                            .font(.system(size: 13))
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
        .frame(minWidth: 960, minHeight: 660)
        .tint(brandColor)
        .sheet(isPresented: $model.showSettings) {
            SettingsView(model: model)
                .tint(brandColor)
        }
        .task { await model.refreshStatus() }
    }

    private static let fullLogoImage: NSImage? = {
        let candidates: [URL?] = [
            Bundle.main.url(forResource: "orgos-logo-full", withExtension: "png"),
            Bundle.main.resourceURL?.appendingPathComponent("orgos-logo-full.png"),
            Bundle.main.bundleURL.appendingPathComponent("Contents/Resources/orgos-logo-full.png")
        ]
        for case let url? in candidates {
            if let image = NSImage(contentsOf: url) {
                return image
            }
        }
        return nil
    }()

    @ViewBuilder
    private func fullBrandLogo(height: CGFloat) -> some View {
        if let image = Self.fullLogoImage {
            Image(nsImage: image)
                .resizable()
                .interpolation(.high)
                .aspectRatio(contentMode: .fit)
                .frame(height: height)
                .accessibilityLabel("OrgOS")
        } else {
            HStack(spacing: 8) {
                ZStack {
                    RoundedRectangle(cornerRadius: 8)
                        .fill(brandColor)
                    Text("O")
                        .font(.system(size: height * 0.62, weight: .semibold, design: .rounded))
                        .foregroundStyle(.white)
                }
                .frame(width: height, height: height)
                Text("OrgOS").font(.system(size: height * 0.58, weight: .semibold))
            }
        }
    }

    private var header: some View {
        HStack(spacing: 12) {
            fullBrandLogo(height: 28)
            Rectangle()
                .fill(Color.secondary.opacity(0.22))
                .frame(width: 1, height: 18)
            Text("Agent Operating System")
                .font(.system(size: 11.5))
                .foregroundStyle(.secondary)
            Spacer()
            connectionIndicator("API", state: model.connection.apiState)
            connectionIndicator("Workspace", state: model.connection.workspaceState)
            HStack(spacing: 6) {
                Circle()
                    .fill(model.supervisorStatus == "不可用" ? Color.red : Color.green)
                    .frame(width: 7, height: 7)
                Text("Supervisor")
                Text(model.supervisorStatus).foregroundStyle(.secondary)
            }
            .font(.system(size: 11.5))
            .padding(.horizontal, 10)
            .padding(.vertical, 5)
            .background(Color.secondary.opacity(0.08))
            .clipShape(Capsule())
            .help(model.supervisorDetail)
            Button { model.showSettings = true } label: {
                Image(systemName: "gearshape").frame(width: 28, height: 28)
            }
            .buttonStyle(.borderless)
            .help("设置")
        }
        .padding(.horizontal, 18)
        .padding(.vertical, 10)
    }

    @ViewBuilder
    private func connectionIndicator(_ title: String, state: RuntimeConnectionManager.State) -> some View {
        HStack(spacing: 6) {
            Circle()
                .fill(stateColor(state))
                .frame(width: 7, height: 7)
            Text(title)
            Text(state.label).foregroundStyle(.secondary)
        }
        .font(.system(size: 11.5))
        .padding(.horizontal, 10)
        .padding(.vertical, 5)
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
            fullBrandLogo(height: 44)
                .padding(.bottom, 4)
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
            Button("刷新工作台") { model.reloadWorkspace() }.disabled(model.isBusy)
            Button("重建更新") { model.rebuildAndReload() }.disabled(model.isBusy)
            Button("诊断") { Task { await model.openLogs() } }
            Button("停止") { model.stop() }.disabled(model.isBusy)
        }
        .font(.system(size: 11.5))
        .foregroundStyle(.secondary)
        .padding(.horizontal, 18)
        .padding(.vertical, 9)
    }
}

struct SettingsView: View {
    @ObservedObject var model: LauncherModel
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("模型与服务配置").font(.system(size: 18, weight: .semibold))
            Text("API Key 保存到 macOS 钥匙串。独立 Supervisor 在启动 Runtime 时按需读取，不写入普通配置文件。")
                .font(.system(size: 12))
                .foregroundStyle(.secondary)
            VStack(alignment: .leading, spacing: 6) {
                Text("OpenAI 兼容 API 地址").font(.system(size: 12, weight: .medium))
                TextField("https://api.openai.com/v1", text: $model.baseURL)
                    .textFieldStyle(.roundedBorder)
            }
            VStack(alignment: .leading, spacing: 6) {
                Text("API Key").font(.system(size: 12, weight: .medium))
                SecureField("sk-…", text: $model.apiKey).textFieldStyle(.roundedBorder)
            }
            VStack(alignment: .leading, spacing: 6) {
                Text("规划模型 ID").font(.system(size: 12, weight: .medium))
                TextField("例如 gpt-4.1", text: $model.model).textFieldStyle(.roundedBorder)
            }
            HStack {
                Spacer()
                Button("取消") { dismiss() }
                Button("保存配置") { model.saveConfiguration(); dismiss() }
                    .buttonStyle(.borderedProminent)
            }
        }
        .padding(24)
        .frame(width: 460)
    }
}
