import Foundation
import Darwin
import OrgOSSupervisorCore

/// Owns only the user LaunchAgent registration and IPC connection.
/// It never owns or terminates the Supervisor process when the UI closes.
@MainActor
final class SupervisorLifecycleManager {
    private let fileManager = FileManager.default
    private let label = "com.orgos.runtime-supervisor"
    private var root: URL {
        fileManager.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/OrgOS", isDirectory: true)
    }
    private var socketURL: URL { root.appendingPathComponent("run/runtime-supervisor.sock") }
    private var launchAgents: URL {
        fileManager.homeDirectoryForCurrentUser.appendingPathComponent("Library/LaunchAgents", isDirectory: true)
    }
    private var plistURL: URL { launchAgents.appendingPathComponent("\(label).plist") }

    func ensureLoaded() async throws {
        let helper = try bundledHelperURL()
        try fileManager.createDirectory(at: root.appendingPathComponent("bin"), withIntermediateDirectories: true,
                                        attributes: [.posixPermissions: 0o700])
        try fileManager.createDirectory(at: socketURL.deletingLastPathComponent(), withIntermediateDirectories: true,
                                        attributes: [.posixPermissions: 0o700])
        try fileManager.createDirectory(at: root.appendingPathComponent("runtime"), withIntermediateDirectories: true,
                                        attributes: [.posixPermissions: 0o700])
        try fileManager.createDirectory(at: root.appendingPathComponent("logs/supervisor"), withIntermediateDirectories: true,
                                        attributes: [.posixPermissions: 0o700])

        let installedHelper = root.appendingPathComponent("bin/orgos-runtime-supervisor")
        let stagedHelper = root.appendingPathComponent("bin/orgos-runtime-supervisor.new")
        let oldData = try? Data(contentsOf: installedHelper)
        let newData = try Data(contentsOf: helper)
        let helperChanged = oldData != newData
        if helperChanged {
            try? fileManager.removeItem(at: stagedHelper)
            try newData.write(to: stagedHelper, options: .atomic)
            try fileManager.setAttributes([.posixPermissions: 0o700], ofItemAtPath: stagedHelper.path)
            if fileManager.fileExists(atPath: installedHelper.path) {
                _ = try fileManager.replaceItemAt(installedHelper, withItemAt: stagedHelper)
            } else {
                try fileManager.moveItem(at: stagedHelper, to: installedHelper)
            }
        }

        try fileManager.createDirectory(at: launchAgents, withIntermediateDirectories: true)
        let plist: [String: Any] = [
            "Label": label,
            "ProgramArguments": [installedHelper.path],
            "EnvironmentVariables": [
                "ORGOS_RUNTIME_DIRECTORY": (Bundle.main.resourceURL ?? Bundle.main.bundleURL)
                    .appendingPathComponent("OrgOSRuntime", isDirectory: true).path,
                "ORGOS_RUNTIME_ENV_FILE": root.appendingPathComponent(".env").path
            ],
            "RunAtLoad": true,
            "KeepAlive": true,
            "ProcessType": "Background",
            "ThrottleInterval": 5,
            "StandardOutPath": root.appendingPathComponent("logs/supervisor/stdout.log").path,
            "StandardErrorPath": root.appendingPathComponent("logs/supervisor/stderr.log").path
        ]
        let data = try PropertyListSerialization.data(fromPropertyList: plist, format: .xml, options: 0)
        let oldPlistData = try? Data(contentsOf: plistURL)
        let plistChanged = oldPlistData != data
        if plistChanged {
            try data.write(to: plistURL, options: .atomic)
            try fileManager.setAttributes([.posixPermissions: 0o600], ofItemAtPath: plistURL.path)
        }

        let domain = "gui/\(getuid())"
        let loaded = (try? runLaunchctl(["print", "\(domain)/\(label)"])) != nil
        if loaded && (helperChanged || plistChanged) {
            // launchd does not reread a modified plist on kickstart. Unload and
            // bootstrap so ProgramArguments and EnvironmentVariables are refreshed.
            _ = try runLaunchctl(["bootout", domain, plistURL.path])
            _ = try runLaunchctl(["bootstrap", domain, plistURL.path])
        } else if !loaded {
            _ = try runLaunchctl(["bootstrap", domain, plistURL.path])
        }
    }

    /// Explicitly unloads the Supervisor LaunchAgent. This is intentionally
    /// separate from closing the Launcher window. A later ensureLoaded() loads it again.
    func stopSupervisor() throws {
        let domain = "gui/\(getuid())"
        if (try? runLaunchctl(["print", "\(domain)/\(label)"])) != nil {
            _ = try runLaunchctl(["bootout", domain, plistURL.path])
        }
    }

    /// Removes only the LaunchAgent registration and executable. Runtime data/logs
    /// are preserved. This is an explicit uninstall operation, never called on app quit.
    func uninstallSupervisor() throws {
        try stopSupervisor()
        try? fileManager.removeItem(at: plistURL)
        try? fileManager.removeItem(at: root.appendingPathComponent("bin/orgos-runtime-supervisor"))
    }

    /// All Runtime mutations cross the Supervisor IPC boundary. The Launcher
    /// never invokes Docker/Compose start or stop directly.
    func perform(_ operation: String) async throws -> SupervisorResponse {
        guard ["Start", "Stop", "Restart"].contains(operation) else {
            throw SupervisorLifecycleError.launchctl("Unsupported Runtime operation: \(operation)")
        }
        let client = SupervisorIPCClient(socketURL: socketURL, timeout: 240)
        let request = SupervisorRequest(
            operationID: UUID().uuidString,
            operation: operation,
            deadline: Date().addingTimeInterval(210)
        )
        let response = try await Task.detached(priority: .userInitiated) {
            try client.send(request)
        }.value
        guard response.success else {
            throw SupervisorLifecycleError.launchctl(response.message ?? response.errorCode ?? "Runtime operation failed.")
        }
        return response
    }

    func status() async throws -> SupervisorResponse {
        let client = SupervisorIPCClient(socketURL: socketURL, timeout: 0.75)
        let request = SupervisorRequest(operation: "GetStatus")
        var lastError: Error?
        for _ in 0..<20 {
            do {
                return try await Task.detached(priority: .utility) {
                    try client.send(request)
                }.value
            } catch {
                lastError = error
                try? await Task.sleep(for: .milliseconds(250))
            }
        }
        throw lastError ?? SupervisorLifecycleError.launchctl("Supervisor IPC did not become ready.")
    }

    private func bundledHelperURL() throws -> URL {
        guard let resourceURL = Bundle.main.resourceURL else {
            throw SupervisorLifecycleError.helperMissing
        }
        let url = resourceURL.appendingPathComponent("orgos-runtime-supervisor")
        guard fileManager.isExecutableFile(atPath: url.path) else {
            throw SupervisorLifecycleError.helperMissing
        }
        return url
    }

    @discardableResult
    private func runLaunchctl(_ arguments: [String]) throws -> String {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/bin/launchctl")
        process.arguments = arguments
        let output = Pipe()
        process.standardOutput = output
        process.standardError = output
        try process.run()
        let data = output.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        let text = String(data: data, encoding: .utf8) ?? ""
        guard process.terminationStatus == 0 else {
            throw SupervisorLifecycleError.launchctl(text.isEmpty ? "launchctl exited \(process.terminationStatus)" : text)
        }
        return text
    }
}

private enum SupervisorLifecycleError: LocalizedError {
    case helperMissing
    case launchctl(String)

    var errorDescription: String? {
        switch self {
        case .helperMissing: return "OrgOS Runtime Supervisor helper is missing from the application bundle."
        case .launchctl(let detail): return "Could not register OrgOS Runtime Supervisor: \(detail)"
        }
    }
}
