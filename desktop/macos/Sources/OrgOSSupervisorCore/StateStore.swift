import Foundation

public protocol SupervisorStateStore: Sendable {
    func load() throws -> SupervisorState
    func save(_ state: SupervisorState) throws
}

public struct JSONSupervisorStateStore: SupervisorStateStore {
    public let fileURL: URL

    public init(fileURL: URL) {
        self.fileURL = fileURL
    }

    public func load() throws -> SupervisorState {
        guard FileManager.default.fileExists(atPath: fileURL.path) else {
            return SupervisorState()
        }
        let data = try Data(contentsOf: fileURL)
        return try JSONDecoder.supervisor.decode(SupervisorState.self, from: data)
    }

    public func save(_ state: SupervisorState) throws {
        let directory = fileURL.deletingLastPathComponent()
        try FileManager.default.createDirectory(
            at: directory,
            withIntermediateDirectories: true,
            attributes: [.posixPermissions: 0o700]
        )
        let data = try JSONEncoder.supervisor.encode(state)
        try data.write(to: fileURL, options: [.atomic])
        try FileManager.default.setAttributes(
            [.posixPermissions: 0o600],
            ofItemAtPath: fileURL.path
        )
    }
}

private extension JSONEncoder {
    static var supervisor: JSONEncoder {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        encoder.outputFormatting = [.sortedKeys]
        return encoder
    }
}

private extension JSONDecoder {
    static var supervisor: JSONDecoder {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return decoder
    }
}
