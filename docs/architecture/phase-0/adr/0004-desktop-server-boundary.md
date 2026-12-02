# ADR-0004: Desktop and Server Responsibility Boundary

Status: Accepted (Phase 0 architecture freeze, 2026-12-02)  
Date: 2026-12-02

## Context
The existing product has a Swift macOS launcher, a Next.js Workspace, and a Docker Compose service stack. Product direction requires native desktop UX and self-hosted Team Server.

## Decision
Retain SwiftUI + WKWebView for macOS first. Workspace remains a client UI. Desktop manages connection, credentials, diagnostics, and Local Runtime lifecycle. Server owns identity authority, organization governance, execution, authorization, audit, and persistence. Remote access uses HTTPS/WSS through a gateway.

## Consequences
- No immediate Tauri rewrite.
- WebView cannot be trusted with privileged credentials or authorization decisions.
- Desktop and Runtime lifecycles are independent.
- Server services remain private behind the gateway.

## Relations and constraints

- **Constrained by ADR-0006**: Desktop, WebView and model/tool output are untrusted clients; the WebView cannot hold privileged credentials or make authorization decisions.
- **Constrains ADR-0003**: The desktop launcher owns Local Runtime (VM) lifecycle, but desktop and Runtime lifecycles remain independently restartable.
- **Related ADR-0001**: Server-side identity authority and organization governance live exclusively behind the gateway; the desktop never becomes an identity authority.

## Alternatives considered
- Immediate Tauri migration: deferred; no product requirement justifies rewriting the existing native launcher before Windows work.
- Browser-only application: rejected as the primary product because it does not provide the required local Runtime supervision and native install experience.
