// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "OrgOSRuntimeSupervisor",
    platforms: [.macOS(.v13)],
    products: [
        .library(name: "OrgOSSupervisorCore", targets: ["OrgOSSupervisorCore"]),
        .executable(name: "orgos-runtime-supervisor", targets: ["OrgOSRuntimeSupervisor"])
    ],
    targets: [
        .target(name: "OrgOSSupervisorCore"),
        .executableTarget(
            name: "OrgOSRuntimeSupervisor",
            dependencies: ["OrgOSSupervisorCore"]
        ),
        .testTarget(
            name: "OrgOSSupervisorCoreTests",
            dependencies: ["OrgOSSupervisorCore"]
        )
    ]
)
