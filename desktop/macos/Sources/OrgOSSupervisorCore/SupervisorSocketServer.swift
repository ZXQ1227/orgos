import Foundation
import Darwin
import Dispatch

/// Production Unix Domain Socket transport shared by the Supervisor executable
/// and integration tests. One newline-delimited JSON request is handled per connection.
public final class SupervisorSocketServer: @unchecked Sendable {
    private let socketURL: URL
    private let service: SupervisorService
    private let lock = NSLock()
    private var listeningFD: Int32 = -1
    private let acceptQueue = DispatchQueue(label: "com.orgos.supervisor.socket.accept")

    public init(socketURL: URL, service: SupervisorService) {
        self.socketURL = socketURL
        self.service = service
    }

    public func start() throws {
        lock.lock()
        defer { lock.unlock() }
        guard listeningFD < 0 else { throw SupervisorSocketError.alreadyRunning }
        let path = socketURL.path
        guard path.utf8.count < MemoryLayout.size(ofValue: sockaddr_un().sun_path) else {
            throw SupervisorSocketError.pathTooLong
        }
        try FileManager.default.createDirectory(
            at: socketURL.deletingLastPathComponent(),
            withIntermediateDirectories: true,
            attributes: [.posixPermissions: 0o700]
        )
        if FileManager.default.fileExists(atPath: path) {
            let probe = socket(AF_UNIX, SOCK_STREAM, 0)
            if probe >= 0 {
                var probeAddress = Self.makeAddress(path)
                let result = withUnsafePointer(to: &probeAddress) {
                    $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                        connect(probe, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
                    }
                }
                close(probe)
                if result == 0 { throw SupervisorSocketError.alreadyRunning }
            }
            try FileManager.default.removeItem(at: socketURL)
        }

        let fd = socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else { throw systemError("socket") }
        var address = Self.makeAddress(path)
        let result = withUnsafePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                bind(fd, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
            }
        }
        guard result == 0 else {
            let error = systemError("bind")
            close(fd)
            throw error
        }
        guard chmod(path, mode_t(S_IRUSR | S_IWUSR)) == 0, listen(fd, 16) == 0 else {
            let error = systemError("listen")
            close(fd)
            unlink(path)
            throw error
        }
        listeningFD = fd
        acceptQueue.async { [self] in self.acceptLoop(fd: fd) }
    }

    public func stop() {
        lock.lock()
        let fd = listeningFD
        listeningFD = -1
        lock.unlock()
        guard fd >= 0 else { return }
        shutdown(fd, SHUT_RDWR)
        close(fd)
        unlink(socketURL.path)
    }

    private func acceptLoop(fd: Int32) {
        while true {
            let client = accept(fd, nil, nil)
            if client < 0 {
                if errno == EINTR { continue }
                lock.lock()
                let isCurrent = listeningFD == fd
                lock.unlock()
                if !isCurrent { return }
                continue
            }
            Task.detached { [weak self] in await self?.handle(client) }
        }
    }

    private func handle(_ fd: Int32) async {
        defer { close(fd) }
        var uid: uid_t = 0
        var gid: gid_t = 0
        guard getpeereid(fd, &uid, &gid) == 0, uid == getuid() else {
            send(SupervisorResponse(requestID: "unknown", success: false,
                errorCode: "unauthorized_peer", message: "Peer user identity is not authorized."), to: fd)
            return
        }

        var timeout = timeval(tv_sec: 10, tv_usec: 0)
        _ = setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, socklen_t(MemoryLayout<timeval>.size))
        _ = setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, socklen_t(MemoryLayout<timeval>.size))
        var data = Data()
        var buffer = [UInt8](repeating: 0, count: 4096)
        while data.count <= 65_536 && !data.contains(0x0A) {
            let count = recv(fd, &buffer, buffer.count, 0)
            if count == 0 { break }
            if count < 0 {
                if errno == EINTR { continue }
                break
            }
            data.append(contentsOf: buffer.prefix(Int(count)))
        }
        guard data.count <= 65_536, let newline = data.firstIndex(of: 0x0A) else {
            send(SupervisorResponse(requestID: "unknown", success: false,
                errorCode: "invalid_request", message: "Request must be newline-delimited JSON under 64 KiB."), to: fd)
            return
        }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        guard let request = try? decoder.decode(SupervisorRequest.self, from: data.prefix(upTo: newline)) else {
            send(SupervisorResponse(requestID: "unknown", success: false,
                errorCode: "invalid_request", message: "Request must contain one valid JSON object."), to: fd)
            return
        }
        // Runtime lifecycle operations may legitimately spend several minutes
        // pulling images or waiting for health checks. Keep request reads bounded,
        // but give the response channel the same bounded window as the IPC client.
        if ["Start", "Stop", "Restart"].contains(request.operation) {
            timeout = timeval(tv_sec: 240, tv_usec: 0)
            _ = setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, socklen_t(MemoryLayout<timeval>.size))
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
                if sent < 0 && errno == EINTR { continue }
                if sent <= 0 { break }
                offset += sent
            }
        }
    }

    private static func makeAddress(_ path: String) -> sockaddr_un {
        var address = sockaddr_un()
        address.sun_family = sa_family_t(AF_UNIX)
        let source = Array(path.utf8) + [0]
        withUnsafeMutableBytes(of: &address.sun_path) { destination in
            destination.initializeMemory(as: UInt8.self, repeating: 0)
            destination.copyBytes(from: source)
        }
        return address
    }

    private func systemError(_ operation: String) -> SupervisorSocketError {
        .system(operation, errno, String(cString: strerror(errno)))
    }
}

public enum SupervisorSocketError: LocalizedError {
    case pathTooLong
    case alreadyRunning
    case system(String, Int32, String)

    public var errorDescription: String? {
        switch self {
        case .pathTooLong: return "Supervisor socket path exceeds the macOS Unix socket limit."
        case .alreadyRunning: return "OrgOS Runtime Supervisor is already running."
        case .system(let operation, let code, let message):
            return "\(operation) failed (errno \(code)): \(message)"
        }
    }
}
