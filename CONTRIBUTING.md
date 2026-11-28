# Contributing

## Development Setup

This project uses [mise](https://mise.jdx.dev/) to manage tools and tasks.

1. Install mise if you haven't already: https://mise.jdx.dev/getting-started.html

2. Clone the repository and trust the mise configuration:
   ```bash
   git clone <repo-url>
   cd music-assistant-skill
   mise trust
   ```

3. Install tools and dependencies:
   ```bash
   mise install
   uv sync
   ```

4. Install the git hooks (this is a public repo, so they block secrets and
   identifying information from being committed):
   ```bash
   hk install --mise
   ```

## Keeping Personal Information Out of Commits

[hk](https://hk.jdx.dev/) runs [gitleaks](https://github.com/gitleaks/gitleaks)
on every commit (`hk.pkl`):

- **pre-commit** scans the staged changes, **commit-msg** scans the message.
- Rules in `.gitleaks.toml` extend gitleaks' secret detection with private/LAN
  IP addresses, email addresses, Music Assistant tokens and provider instance
  ids (e.g. `spotify--<8 chars>`).
- Personal strings that can't be listed in a public file (your name, hostnames,
  server ids...) go in `.identifying-denylist` (git-ignored), one
  case-insensitive regex per line:
  ```
  # .identifying-denylist
  my-nas\.local
  0123456789abcdef0123456789abcdef
  ```
- `mise run secrets` scans the full history (diffs and messages); it is part of
  `mise run check`, so CI enforces it too.

If a finding is a false positive, adjust `.gitleaks.toml` (allowlist) or add a
`gitleaks:allow` comment on the line, rather than skipping the hook.

## Running Checks

Run all checks (lint, format, typecheck, unit tests, secret scan):

```bash
mise run check
```

Or run individual tasks:

```bash
mise run lint          # Run ruff linter
mise run lint-fix      # Run ruff linter with auto-fix
mise run format        # Format code with ruff
mise run format-check  # Check code formatting
mise run typecheck     # Run ty type checker
mise run test          # Run unit tests
mise run secrets       # Scan history for secrets / identifying info
```

## Running Integration Tests

Integration tests run against a real Music Assistant instance. They require:

- A running Music Assistant server
- At least one player configured

Create a `.mise.local.toml` file (git-ignored) with your Music Assistant credentials:

```toml
[env]
MUSIC_ASSISTANT_URL = "http://192.168.1.100:8095"
MUSIC_ASSISTANT_TOKEN = "your-token-here"
```

Then run the integration tests:

```bash
mise run test:integration
```

Integration tests will be skipped if the environment variables are not set.
