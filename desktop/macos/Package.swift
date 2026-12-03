// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "OrgOS",
    platforms: [.macOS(.v13)],
    products: [
        .executable(name: "OrgOSLauncher", targets: ["OrgOSLauncher"]),
        .library(name: "OrgOSSupervisorCore", targets: ["OrgOSSupervisorCore"]),
        .executable(name: "orgos-runtime-supervisor", targets: ["OrgOSRuntimeSupervisor"])
    ],
    targets: [
        .executableTarget(name: "OrgOSLauncher", dependencies: ["OrgOSSupervisorCore"]),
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
