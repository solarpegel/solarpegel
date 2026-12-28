# Security

Please report vulnerabilities privately, not as a public issue: use "Report a vulnerability" in the Security tab or
write to **support@juergenkoller.software** with the subject "Solarpegel security". We answer within 7 days.

Supported is the latest version.

## What the server does

- It reads the ONE over Modbus TCP and never writes to it.
- It listens on `127.0.0.1` unless you choose otherwise. Every request needs the token; only its SHA-256 is stored.
- Requests from web pages of other origins are refused.
- Without TLS the token can be read by others in your network. Do not expose the port to the internet.
- Modbus TCP itself has no password: anyone in your home network can read and change the ONE, with or without Solarpegel.
