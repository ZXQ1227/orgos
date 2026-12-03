import Foundation
import Darwin
import OrgOSSupervisorCore

@main
struct OrgOSRuntimeSupervisor {
    static func main() async {
        do {
            let home = FileManager.default.homeDirectoryForCurrentUser
            let root = home.appendingPathComponent("Library/Application Support/OrgOS", isDirectory: true)
            let socketURL = root.appendingPathComponent("run/runtime-supervisor.sock")
            let stateURL = root.appendingPathComponent("runtime/supervisor-state.json")
            try FileManager.default.createDirectory(
                at: socketURL.deletingLastPathComponent(),
                withIntermediateDirectories: true,
                attributes: [.posixPermissions: 0o700]
            )
            let service = try SupervisorService(store: JSONSupervisorStateStore(fileURL: stateURL))
            await service.recoverOnStartup()
            try UnixSocketServer(socketURL: socketURL, service: service).run()
        } catch {
            FileHandle.standardError.write(Data("OrgOS Supervisor: \(error.localizedDescription)\n".utf8))
            exit(EXIT_FAILURE)
        }
    }
}

private struct UnixSocketServer {
    let socketURL: URL
    let service: SupervisorService

    func run() throws -> Never {
        let path = socketURL.path
        guard path.utf8.count < MemoryLayout.size(ofValue: sockaddr_un().sun_path) else {
            throw SocketError.pathTooLong
        }
        if FileManager.default.fileExists(atPath: path) {
            // Never unlink an active endpoint. A failed connect means stale socket cleanup is safe.
            let probe = socket(AF_UNIX, SOCK_STREAM, 0)
            if probe >= 0 {
                var probeAddress = makeAddress(path)
                let result = withUnsafePointer(to: &probeAddress) {
                    $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                        connect(probe, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
                    }
                }
                close(probe)
                if result == 0 { throw SocketError.alreadyRunning }
            }
            try FileManager.default.removeItem(at: socketURL)
        }

        let server = socket(AF_UNIX, SOCK_STREAM, 0)
        guard server >= 0 else { throw SocketError.system("socket") }
        var address = makeAddress(path)
        let bindResult = withUnsafePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                bind(server, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
            }
        }
        guard bindResult == 0 else {
            close(server)
            throw SocketError.system("bind")
        }
        chmod(path, mode_t(S_IRUSR | S_IWUSR))
        guard listen(server, 16) == 0 else {
            close(server)
            throw SocketError.system("listen")
        }

        while true {
            let client = accept(server, nil, nil)
            if client < 0 {
                if errno == EINTR { continue }
                continue
            }
            Task.detached {
                await handle(client)
            }
        }
    }

    private func handle(_ fd: Int32) async {
        defer { close(fd) }
        var uid: uid_t = 0
        var gid: gid_t = 0
        guard getpeereid(fd, &uid, &gid) == 0, uid == getuid() else {
            send(SupervisorResponse(
                requestID: "unknown",
                success: false,
                errorCode: "unauthorized_peer",
                message: "Peer user identity is not authorized."
            ), to: fd)
            return
        }

        var bytes = [UInt8](repeating: 0, count: 65_537)
        let count = recv(fd, &bytes, 65_537, 0)
        guard count > 0, count <= 65_536 else { return }
        var data = Data(bytes.prefix(Int(count)))
        // Stream sockets may split a single write across recv calls. The protocol
        // is newline-delimited JSON; read until the frame terminator or size cap.
        while !data.contains(0x0A) && data.count < 65_536 {
            let remaining = 65_537 - data.count
            var chunk = [UInt8](repeating: 0, count: remaining)
            let next = recv(fd, &chunk, remaining, 0)
            if next <= 0 { break }
            data.append(contentsOf: chunk.prefix(Int(next)))
        }
        guard let newline = data.firstIndex(of: 0x0A) else {
            send(SupervisorResponse(
                requestID: "unknown",
                success: false,
                errorCode: "invalid_request",
                message: "Request frame must end with newline and be no larger than 64 KiB."
            ), to: fd)
            return
        }
        data = data.prefix(upTo: newline)
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        guard let request = try? decoder.decode(SupervisorRequest.self, from: data) else {
            send(SupervisorResponse(
                requestID: "unknown",
                success: false,
                errorCode: "invalid_request",
                message: "Request must be one JSON object no larger than 64 KiB."
            ), to: fd)
            return
        }
        let response = await service.handle(request)
        send(response, to: fd)
    }

    private func send(_ response: SupervisorResponse, to fd: Int32) {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        guard var data = try? encoder.encode(response) else { return }
        data.append(0x0A)
        data.withUnsafeBytes { raw in
            guard let base = raw.baseAddress else { return }
            var offset = 0
            while offset < raw.count {
                let sent = Darwin.send(fd, base.advanced(by: offset), raw.count - offset, 0)
                if sent <= 0 {
                    if errno == EINTR { continue }
                    break
                }
                offset += sent
            }
        }
    }

    private func makeAddress(_ path: String) -> sockaddr_un {
        var address = sockaddr_un()
        address.sun_family = sa_family_t(AF_UNIX)
        let source = Array(path.utf8) + [0]
        withUnsafeMutableBytes(of: &address.sun_path) { destination in
            destination.initializeMemory(as: UInt8.self, repeating: 0)
            destination.copyBytes(from: source)
        }
        return address
    }
}

private enum SocketError: LocalizedError {
    case pathTooLong
    case alreadyRunning
    case system(String)

    var errorDescription: String? {
        switch self {
        case .pathTooLong: return "Supervisor socket path exceeds the macOS Unix socket limit."
        case .alreadyRunning: return "OrgOS Runtime Supervisor is already running."
        case .system(let operation): return "\(operation) failed: \(String(cString: strerror(errno)))"
        }
    }
}
