# Security Policy

## Supported Versions

| Version | Supported |
| --- | --- |
| 0.1.x | Yes |

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities.

Instead, report vulnerabilities privately via GitHub Security Advisories ("Report a vulnerability" on the repository Security tab), or contact the maintainers directly with:
- A clear description of the issue and affected component
- Steps to reproduce or a minimal proof of concept
- Any suggested remediation

We will acknowledge receipt within 72 hours and work on a fix promptly.

## Deployment Security Baseline

- Always set a strong random `MCP_AUTH_TOKEN` (`openssl rand -hex 32`) and `PGPASSWORD`.
- Issue per-agent bearer tokens via `scripts/add_agent.sh` or `token_create` with minimal `allowed_spaces` and `--read-only` where possible.
- Never expose PostgreSQL port `5432` or the unencrypted API port directly to the public internet; terminate TLS in front of the service via a reverse proxy and enable rate limiting.
- Keep MCP DNS rebinding protection enabled by setting `PUBLIC_BASE_URL` to your exact domain.
- Rotate or revoke compromised tokens immediately via `token_rotate` / `token_revoke`.
