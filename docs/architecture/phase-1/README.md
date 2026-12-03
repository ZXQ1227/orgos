# Phase 1 — Desktop Foundation

Status: **In progress**  
Base: `phase-0/architecture-freeze`  
Platform: macOS first  
Scope: desktop shell and local connection foundation. No database or domain schema changes.

## Goal

Turn the existing Swift launcher into a standalone desktop window that embeds the OrgOS Workspace, exposes a clear Runtime connection state, and provides secure desktop-side credential storage and diagnostics.

## Existing baseline (verified from source)

- SwiftUI launcher currently creates a `~/Library/Application Support/OrgOS/.env` file.
- The launcher requires Docker Desktop and invokes `docker compose` directly.
- The app currently opens `http://127.0.0.1:3000` in the external browser.
- The app bundles the source/runtime directories into `OrgOS.app/Contents/Resources/OrgOSRuntime`.
- CI builds an arm64 DMG on macOS 15, currently ad-hoc signed and not notarized.
- The Swift package currently has a single executable target and no dedicated test target.

## Phase 1 deliverables

1. **Desktop Shell**
   - Keep SwiftUI as the macOS native shell.
   - Embed the existing Next.js Workspace with WKWebView.
   - Keep navigation within the local OrgOS origin; external links open in the system browser.
   - Provide loading, disconnected, and failed-to-load states.
   - The app window must remain independent from browser processes.

2. **Runtime Connection Manager**
   - Separate endpoint discovery/health checks from view code.
   - Distinguish API readiness from Workspace availability.
   - Use bounded request timeouts and explicit connection states.
   - Do not claim Runtime independence yet: the current Compose-backed launcher remains until Phase 2.

3. **Credential Manager**
   - Use macOS Keychain for desktop-owned credentials and remote connection secrets.
   - Do not put remote session credentials in WebView local storage or ordinary preferences.
   - Existing local model-provider configuration migration must preserve current user settings and avoid silently logging users out.
   - Do not claim provider keys are fully protected at rest until the runtime injection path is reviewed.

4. **Diagnostics**
   - Show API / Workspace / local runtime health separately.
   - Capture actionable launch and connection errors.
   - Redact credentials and sensitive environment values from displayed logs.
   - Provide a diagnostics export only after confirming the export contains no secrets.

5. **Packaging**
   - Preserve the existing DMG build.
   - Add Swift build/test validation to CI.
   - Keep ad-hoc signing clearly marked as development packaging.
   - Developer ID signing and notarization require release credentials and are not considered complete merely because the build script invokes `codesign`.

## Explicitly out of scope

- Replacing Docker Compose with a managed VM or native service backend (Phase 2).
- Built-in Identity Provider, user invitation, membership management, or global revocation (Phase 3).
- Remote self-hosted Server deployment (Phase 4).
- Production Team Runtime and multi-device governance (Phase 5).
- Windows client.
- Database/schema changes.

## Acceptance criteria

- [ ] App opens an embedded Workspace in its own native window; it does not launch the default browser for the primary workflow.
- [ ] Local API and Workspace health are independently observable.
- [ ] Connection failures have actionable UI states and bounded retries.
- [ ] External navigation cannot silently escape the approved local Workspace origin inside the WebView.
- [ ] Desktop-owned credentials use Keychain; provider-key persistence and injection limitations are documented.
- [ ] Runtime lifecycle operations are isolated behind a manager interface, even if the current backend still invokes Docker Compose.
- [ ] Logs and diagnostics redact secrets.
- [ ] Swift package builds and tests in CI.
- [ ] DMG artifact remains reproducible; signing/notarization status is stated accurately.

## Engineering sequence

1. Extract endpoint health and runtime lifecycle operations from SwiftUI view code.
2. Add embedded WKWebView and navigation policy.
3. Add Keychain-backed credential abstraction and safe migration.
4. Add diagnostics and redaction.
5. Extend CI with Swift tests and packaging validation.
6. Verify on a clean macOS 13+ machine and document known limitations.

## Phase 1 exit gate

Phase 1 is complete only when the embedded Desktop experience, connection lifecycle, credential handling, diagnostics, and packaging checks pass. Runtime backend replacement remains a Phase 2 deliverable.
