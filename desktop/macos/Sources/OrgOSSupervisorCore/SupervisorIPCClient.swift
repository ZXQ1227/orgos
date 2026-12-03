import Foundation
import Darwin

/// Synchronous native client for the per-user Supervisor socket.
/// Call from a background task/queue, never from the AppKit main thread.
public struct SupervisorIPCClient: Sendable {
    public let socketURL: URL
    public let timeout: TimeInterval
    public let maximumResponseBytes: Int

    public init(
        socketURL: URL,
        timeout: TimeInterval = 10,
        maximumResponseBytes: Int = 65_536
    ) {
        self.socketURL = socketURL
        self.timeout = max(0.1, timeout)
        self.maximumResponseBytes = min(max(1, maximumResponseBytes), 65_536)
    }

    public func send(_ request: SupervisorRequest) throws -> SupervisorResponse {
        let path = socketURL.path
        guard path.utf8.count < MemoryLayout.size(ofValue: sockaddr_un().sun_path) else {
            throw SupervisorIPCError.pathTooLong
        }

        let fd = socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else { throw systemError("socket") }
        defer { close(fd) }

        var noSignal: Int32 = 1
        _ = setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &noSignal, socklen_t(MemoryLayout<Int32>.size))

        var timeoutValue = timeval(
            tv_sec: Int(timeout),
            tv_usec: Int32((timeout - Double(Int(timeout))) * 1_000_000)
        )
        _ = setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeoutValue, socklen_t(MemoryLayout<timeval>.size))
        _ = setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeoutValue, socklen_t(MemoryLayout<timeval>.size))

        var address = sockaddr_un()
        address.sun_family = sa_family_t(AF_UNIX)
        let pathBytes = Array(path.utf8) + [0]
        withUnsafeMutableBytes(of: &address.sun_path) { destination in
            destination.initializeMemory(as: UInt8.self, repeating: 0)
            destination.copyBytes(from: pathBytes)
        }
        let connected = withUnsafePointer(to: &address) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                connect(fd, $0, socklen_t(MemoryLayout<sockaddr_un>.size))
            }
        }
        guard connected == 0 else { throw systemError("connect") }

        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        var frame = try encoder.encode(request)
        frame.append(0x0A)
        try writeAll(frame, to: fd)

        var responseData = Data()
        var buffer = [UInt8](repeating: 0, count: 4096)
        while responseData.count <= maximumResponseBytes {
            let count = recv(fd, &buffer, buffer.count, 0)
            if count == 0 { break }
            if count < 0 {
                if errno == EINTR { continue }
                throw systemError("recv")
            }
            responseData.append(contentsOf: buffer.prefix(Int(count)))
            if responseData.contains(0x0A) { break }
        }
        guard responseData.count <= maximumResponseBytes,
              let newline = responseData.firstIndex(of: 0x0A) else {
            throw SupervisorIPCError.invalidResponseFrame
        }

        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        do {
            let response = try decoder.decode(
                SupervisorResponse.self,
                from: responseData.prefix(upTo: newline)
            )
            guard response.requestID == request.requestID else {
                throw SupervisorIPCError.requestIDMismatch
            }
            return response
        } catch let error as SupervisorIPCError {
            throw error
        } catch {
            throw SupervisorIPCError.invalidResponse(String(describing: error))
        }
    }

    private func writeAll(_ data: Data, to fd: Int32) throws {
        try data.withUnsafeBytes { raw in
            guard let base = raw.baseAddress else { return }
            var offset = 0
            while offset < raw.count {
                let count = Darwin.send(fd, base.advanced(by: offset), raw.count - offset, 0)
                if count < 0 {
                    if errno == EINTR { continue }
                    throw systemError("send")
                }
                guard count > 0 else { throw SupervisorIPCError.connectionClosed }
                offset += count
            }
        }
    }

    private func systemError(_ operation: String) -> SupervisorIPCError {
        .system(operation, errno, String(cString: strerror(errno)))
    }
}

public enum SupervisorIPCError: LocalizedError {
    case pathTooLong
    case connectionClosed
    case invalidResponseFrame
    case requestIDMismatch
    case invalidResponse(String)
    case system(String, Int32, String)

    public var errorDescription: String? {
        switch self {
        case .pathTooLong: return "Supervisor socket path exceeds the macOS Unix socket limit."
        case .connectionClosed: return "Supervisor closed the IPC connection before completing the response."
        case .invalidResponseFrame: return "Supervisor returned an incomplete or oversized response frame."
        case .requestIDMismatch: return "Supervisor response request ID does not match the request."
        case .invalidResponse(let detail): return "Supervisor response could not be decoded: \(detail)"
        case .system(let operation, let code, let message):
            return "\(operation) failed (errno \(code)): \(message)"
        }
    }
}
