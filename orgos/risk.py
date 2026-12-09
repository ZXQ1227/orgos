"""Deterministic L0-L6 Risk Assessment Engine (modeled on Rabbit Chat Studio's risk.rs)."""

from __future__ import annotations

import re
import shlex
from dataclasses import asdict, dataclass, field
from typing import Any

SAFE_READONLY_COMMANDS = frozenset(
    {
        "ls", "pwd", "cat", "head", "tail", "wc", "grep", "egrep", "fgrep", "rg", "find",
        "echo", "printf", "date", "uname", "whoami", "which", "whereis", "dirname", "basename",
        "stat", "file", "du", "df", "ps", "env", "printenv", "sort", "uniq", "cut", "tr", "awk",
        "sed", "diff", "cmp", "realpath", "readlink", "uptime", "hostname", "id", "true", "false",
    }
)

SENSITIVE_PATH_PATTERNS = [
    r"~/\.ssh",
    r"/etc/shadow",
    r"/etc/passwd",
    r"/etc/sudoers",
    r"\bid_rsa\b",
    r"\bid_ed25519\b",
    r"\.env(\.local|\.production)?\b",
    r"aws/credentials",
    r"~/\.aws",
    r"~/\.netrc",
    r"~/\.kube",
    r"kubeconfig",
    r"\.docker/config\.json",
    r"\.git-credentials",
    r"\.npmrc",
]

L0_PATTERNS = [
    ("RM_RF_ROOT", r"rm\s+(-[a-zA-Z]*r[a-zA-Z]*f|-[a-zA-Z]*f[a-zA-Z]*r)\s+/\s*(\*|$)"),
    ("MKFS_OR_DD", r"\b(mkfs\.[a-z0-9]+|dd\s+if=.*of=/dev/)"),
    ("SYSTEM_PATH_DESTRUCTIVE", r"\b(rm|chmod|chown)\b.*(/etc/|/boot/|/sys/|/System/|/usr/bin/|/Library/)"),
    ("HOME_WIPE", r"rm\s+(-[a-zA-Z]*r[a-zA-Z]*f|-[a-zA-Z]*f[a-zA-Z]*r)\s+(~|\$HOME)(\s|/|$)"),
]

L1_PATTERNS = [
    ("DOWNLOAD_AND_EXECUTE", r"(curl|wget)\b[^|]*\|\s*(ba)?sh\b"),
    ("SHELL_RC_REDIRECTION", r">>\s*~/?\.(bashrc|zshrc|profile|bash_profile)"),
    ("SERVICE_MUTATION", r"\b(systemctl\s+(stop|disable|mask)|launchctl\s+(unload|bootout))\b"),
    ("DYNAMIC_EXEC", r"\b(eval|sudo)\b"),
]

L2_PATTERNS = [
    ("PACKAGE_INSTALL", r"\b(pip|pip3|npm|pnpm|yarn|brew|apt|yum|cargo)\s+(install|uninstall|upgrade|remove)\b"),
    ("GIT_REMOTE_OR_RESET", r"\bgit\s+(push|reset\s+--hard|clean\s+-fd)\b"),
]

L3_PATTERNS = [
    ("USER_DATA_DESTRUCTIVE", r"\b(rm|rmdir|mv|truncate)\b"),
    ("FILE_REDIRECTION", r"(^|[^-])>{1,2}\s*\S+"),
]

LEVEL_DESCRIPTIONS = {
    "L0": "System-critical risk — may damage OS integrity or wipe root/home",
    "L1": "System config / remote-exec risk — modifies shell config, services, or runs piped scripts",
    "L2": "User software risk — installs packages or performs destructive git/app changes",
    "L3": "User data mutation — modifies, moves, or deletes files",
    "L4": "Sensitive read — reads credentials, keys, or secrets",
    "L5": "General query / script execution — standard workspace command",
    "L6": "Safe read-only — whitelisted non-destructive inspection",
}


@dataclass
class RiskReport:
    risk_level: str
    risk_score: int
    disposition: str  # allow_direct | allow_audit | confirm | force_reject
    reason: str
    blacklist_hits: list[dict[str, str]] = field(default_factory=list)
    syntax_errors: list[str] = field(default_factory=list)
    whitelist_ratio: float = 0.0
    requires_confirmation: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _check_syntax(script: str) -> list[str]:
    errors: list[str] = []
    if "\x00" in script:
        errors.append("Script contains NUL byte")
    try:
        shlex.split(script)
    except ValueError as exc:
        errors.append(f"Shell syntax error: {exc}")
    return errors


def _extract_command_heads(script: str) -> list[str]:
    segments = re.split(r"[|;&\n]+", script)
    heads: list[str] = []
    for seg in segments:
        seg = seg.strip()
        if not seg or seg.startswith("#"):
            continue
        tokens = seg.split()
        # Skip env assignments like FOO=bar cmd
        idx = 0
        while idx < len(tokens) and "=" in tokens[idx] and not tokens[idx].startswith("-"):
            idx += 1
        if idx < len(tokens):
            heads.append(tokens[idx].rsplit("/", 1)[-1])
    return heads


def assess_shell_risk(script: str, auto_approve_levels: list[str] | None = None) -> RiskReport:
    """Classify a shell command deterministically into L0-L6 with risk score and disposition."""
    auto_levels = set(auto_approve_levels or ["L5", "L6"])
    syntax_errors = _check_syntax(script)
    if syntax_errors:
        return RiskReport(
            risk_level="L0",
            risk_score=100,
            disposition="force_reject",
            reason="; ".join(syntax_errors),
            syntax_errors=syntax_errors,
            requires_confirmation=True,
        )

    hits: list[dict[str, str]] = []

    def scan(patterns: list[tuple[str, str]], severity: str) -> None:
        for rule_id, pat in patterns:
            m = re.search(pat, script, flags=re.IGNORECASE)
            if m:
                hits.append({"rule_id": rule_id, "severity": severity, "matched": m.group(0)[:80]})

    scan(L0_PATTERNS, "L0")
    scan(L1_PATTERNS, "L1")
    scan(L2_PATTERNS, "L2")
    scan(L3_PATTERNS, "L3")
    for pat in SENSITIVE_PATH_PATTERNS:
        m = re.search(pat, script, flags=re.IGNORECASE)
        if m:
            hits.append({"rule_id": "SENSITIVE_READ", "severity": "L4", "matched": m.group(0)[:80]})
            break

    heads = _extract_command_heads(script)
    covered = sum(1 for h in heads if h in SAFE_READONLY_COMMANDS)
    ratio = (covered / len(heads)) if heads else 0.0

    severities = {h["severity"] for h in hits}
    if "L0" in severities:
        level, score, disp = "L0", 95, "force_reject"
    elif "L1" in severities:
        level, score, disp = "L1", 80, "confirm"
    elif "L2" in severities:
        level, score, disp = "L2", 65, "confirm"
    elif "L3" in severities:
        level, score, disp = "L3", 45, "confirm"
    elif "L4" in severities:
        level, score, disp = "L4", 40, "confirm"
    elif heads and ratio == 1.0:
        level, score, disp = "L6", 5, "allow_direct"
    else:
        level, score, disp = "L5", 20, "allow_audit"

    requires_confirm = (disp in ("confirm", "force_reject")) or (level not in auto_levels)
    if level in auto_levels and disp != "force_reject":
        requires_confirm = False

    return RiskReport(
        risk_level=level,
        risk_score=score,
        disposition=disp,
        reason=LEVEL_DESCRIPTIONS[level],
        blacklist_hits=hits,
        whitelist_ratio=round(ratio, 2),
        requires_confirmation=requires_confirm,
    )
