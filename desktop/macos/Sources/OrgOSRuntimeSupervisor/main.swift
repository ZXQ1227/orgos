import Foundation
import Dispatch
import OrgOSSupervisorCore

@main
struct OrgOSRuntimeSupervisor {
    static func main() async {
        do {
            let home = FileManager.default.homeDirectoryForCurrentUser
            let root = home.appendingPathComponent("Library/Application Support/OrgOS", isDirectory: true)
            let runtimeDirectory = ProcessInfo.processInfo.environment["ORGOS_RUNTIME_DIRECTORY"]
                .map { URL(fileURLWithPath: $0, isDirectory: true) }
                ?? root.appendingPathComponent("runtime/OrgOSRuntime", isDirectory: true)
            let envFile = ProcessInfo.processInfo.environment["ORGOS_RUNTIME_ENV_FILE"]
                .map { URL(fileURLWithPath: $0) }
                ?? root.appendingPathComponent(".env")
            let socketURL = ProcessInfo.processInfo.environment["ORGOS_SUPERVISOR_SOCKET_PATH"]
                .map { URL(fileURLWithPath: $0) }
                ?? root.appendingPathComponent("run/runtime-supervisor.sock")
            let stateURL = ProcessInfo.processInfo.environment["ORGOS_SUPERVISOR_STATE_PATH"]
                .map { URL(fileURLWithPath: $0) }
                ?? root.appendingPathComponent("runtime/supervisor-state.json")

            let secretProvider = KeychainRuntimeSecretProvider()
            let backend = ComposeRuntimeBackend(
                runtimeDirectory: runtimeDirectory,
                envFile: envFile,
                secretsProvider: { try secretProvider.load() }
            )
            let service = try SupervisorService(
                store: JSONSupervisorStateStore(fileURL: stateURL),
                backend: backend
            )
            await service.recoverOnStartup()

            let server = SupervisorSocketServer(socketURL: socketURL, service: service)
            try server.start()
            // The process remains independent of the Desktop app. launchd owns
            // restart policy; closing the UI must not terminate this process.
            // dispatchMain() traps (SIGTRAP) when invoked from a Swift
            // concurrency async main; park on a long sleep loop instead.
            while true {
                try await Task.sleep(nanoseconds: 3_600_000_000_000)
            }
        } catch {
            FileHandle.standardError.write(Data("OrgOS Supervisor: \(error.localizedDescription)\n".utf8))
            exit(EXIT_FAILURE)
        }
    }
}
