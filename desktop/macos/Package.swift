// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "OrgOSLauncher",
    platforms: [.macOS(.v13)],
    products: [.executable(name: "OrgOSLauncher", targets: ["OrgOSLauncher"])],
    targets: [.executableTarget(name: "OrgOSLauncher")]
)
