---
name: remote-codex-account-reconnect
description: Diagnose and reconnect Codex on a remote SSH host after a ChatGPT OAuth account switch, especially when an old app-server keeps reporting that its access token cannot be refreshed. Use when a new login succeeded but remote Codex still acts as the previous account or reports a revoked refresh token; not for API-key or relay/provider changes.
metadata:
  origin: imported
---

# Remote Codex Account Reconnect

Restore the remote Codex session to the account the user selected, while preserving its conversations and credentials. A successful browser/device login alone does not prove that the app-server used by the desktop client has adopted the new session.

This skill covers the remote process/runtime layer for ChatGPT OAuth account switches. For API-key, relay, base-URL, model-provider, or provider-ID changes, use `remote-codex-provider-switch` instead. Do not change those settings as a response to an OAuth refresh-token error unless evidence points to a separate provider problem.

## Boundaries

- Work only on the SSH host and Unix/Windows user the user identifies. Never guess an SSH alias, account, `CODEX_HOME`, or service name. If any is ambiguous, ask.
- Treat remote and local Codex installations as separate environments. The remote login shell's `HOME`, `CODEX_HOME`, credential store, `PATH`, and `codex` executable determine what a remote app-server can use.
- Never print, copy, paste, log, or ask the user to send `auth.json`, access tokens, refresh tokens, device codes, or API keys. Do not copy credentials from another host. Show only masked account identifiers when needed.
- Do not run `codex logout`, delete/replace credentials, edit auth/config files, move conversations, or alter rollout/SQLite/provider history as routine cleanup. A successful login followed by a stale server is usually a process/version/runtime mismatch, not proof that the credential file should be replaced.
- Restarting an app-server can interrupt work. First determine whether the exact server has active tasks. If tasks are active, wait for them or ask the user to choose a maintenance window; do not kill them. If activity cannot be established, treat it as unknown and do not force-stop the server.
- Do not promise uninterrupted service. A correct account handoff does not prevent network, proxy/VPN, upstream, rate-limit, or host outages.

## Procedure

### 1. Identify the target and expected account

Confirm the SSH host/alias and the intended account, using the least revealing identifier available (for example, masked email plus plan). Establish whether the user has already completed sign-in on that remote host. Never infer the desired account from a local Codex session.

If the user has not signed in to the intended account on the remote host, explain that they must complete one supported Codex sign-in flow there (browser or device code) and have them complete it. Do not request the password or one-time code. If sign-in already succeeded, do not log out and back in again.

### 2. Diagnose read-only before changing runtime state

Use the same SSH destination and login path used by Codex Desktop. Inspect, without dumping secrets:

- remote OS, remote username, `HOME`, and whether `CODEX_HOME` is set (report its path, not credential contents);
- `codex login status` for the effective remote environment, masking any email/account details in notes;
- which `codex` executable the remote login shell resolves (`command -v`/`type -a`, resolved symlink/path) and its version;
- the app-server/daemon process actually attached to the desktop connection: executable path, version if available, parent/service manager, start time, and `CODEX_HOME` context;
- recent relevant server logs for `401`, `token_revoked`, `invalidated oauth token`, or refresh failures, while redacting credentials and unrelated private data;
- whether the intended account login happened after that process started, and whether multiple Codex installations, daemons, or `CODEX_HOME` values create a split-brain setup.

Do not print the entire environment. Check only relevant variable names and whether potentially credential-bearing variables are set; never show their values. Do not assume the newest CLI in an interactive shell is the executable used by the desktop-launched app-server. Remote connections commonly start through a login shell, so verify the exact path and version in that launch context.

Separate symptoms before acting: a refresh-token `401` points to stale/invalid authentication in a process; SSH refusal/timeouts point to connectivity or host/service availability; `502` may be an upstream/service or transport failure; a usage-limit response is an account entitlement/limit result. Do not change VPN/proxy settings unless network checks implicate them.

### 3. Protect active work and select the exact process

Establish whether the app-server that the desktop client uses has running tasks or unsaved/in-flight work. Use the supported Codex UI/app-server status available for that installed version. If there is active work, do not restart. If there is no reliable way to distinguish active from idle, stop and ask rather than guessing.

Map the desktop connection to its actual server process or managed service. Record the precise executable path/version and `CODEX_HOME` used by that process. If multiple app-servers are present, identify which endpoint/connection the client uses; do not kill every process named `codex` or `app-server`.

### 4. Refresh the runtime, minimally

When the intended remote login is present, the targeted server is confirmed stale, and it is safe to interrupt:

1. Prefer the service/daemon manager or Codex-supported lifecycle command that owns that exact process. If it is unmanaged, use the narrowest documented stop/restart for the identified PID and its owning client. Never use broad `pkill codex`, indiscriminate process-name termination, or guessed service commands.
2. Ensure the new server starts through the same remote login environment and effective `CODEX_HOME` that contains the intended login, using the verified `codex` executable/version that the desktop connection is configured to launch.
3. If the desktop reconnects to an old path, old daemon, or different `CODEX_HOME`, fix only the proven launch-path mismatch. Back up any file before an authorized config edit. Do not create or modify daemon persistence merely because it would be convenient; ask before making a lasting service/configuration change not already requested.
4. If the login status itself is wrong, a credential store is inaccessible, or the account is absent, stop and explain the evidence. Ask before any logout, reauthentication, or credential/config change.

### 5. Verify the same server the client uses

Verification is not complete just because `codex login` said “Successfully logged in” or a newly launched one-off CLI works. Verify the server instance reached by the remote Codex Desktop connection, not a separate probe process:

- Where supported by the installed app-server protocol/client, query `account/read` and verify the account and plan match the user's expected account. Mask the account identifier in notes/output.
- Query `account/rateLimits/read` (or the version-supported equivalent) as a no-prompt authorization/reachability check. Report a real usage limit separately from authentication failure.
- Confirm the desktop client reconnected to the intended host and the expected app-server path/version, with no new refresh-token `401` after startup.
- Open an existing conversation if useful, but do not send a test prompt or consume usage just to validate connectivity.

If the available tooling cannot query the actual connected server's account, say so explicitly and give the user the exact remaining in-app check. Do not claim a full success based only on `login status`, a fresh CLI process, or an SSH connection.

Do not edit or migrate conversation history. Account identity and history/provider metadata are separate concerns; report a missing provider or task only as a separate issue.

## Stop conditions

Stop before restarting or altering state when the host/account is ambiguous, active work may be interrupted, the target process cannot be identified, or the intended account login cannot be confirmed. State what was verified and ask for the missing decision.

If a fresh, correctly targeted app-server still returns a refresh-token `401`, re-check the effective remote `CODEX_HOME`, credential-store mode, login status, launch executable/version, and whether the response came from the same server. Do not loop through logout/login or repeatedly restart. If evidence still conflicts, report it and ask before changing credentials.

## References

- Official OpenAI documentation, [Codex authentication](https://learn.chatgpt.com/docs/auth): credentials are scoped to the configured Codex home/store; `login status` and credential-storage behavior.
- Official OpenAI documentation, [Remote connections](https://developers.openai.com/codex/remote-connections): SSH remote execution and the remote login environment.
- Official OpenAI documentation, [Codex app-server](https://learn.chatgpt.com/docs/app-server): `account/read`, `account/rateLimits/read`, and supported app-server protocol behavior. Use only methods and transports supported by the installed version.
