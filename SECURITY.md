# Security model

Leadweave is a single-user local workstation tool. It binds to IPv4 loopback, validates the Host header and enforces signed-session form tokens on state changes. CSP disallows scripts in the served application. Imported files are parsed as bounded JSON with strict field types and network relationship checks. No import field is used as a filesystem path or sent to a remote service.

The solver accepts bounded models, one active request per application process, one native solver thread and a time limit. Failed audits and solver-limit outcomes are never saved as decisions. SQL inputs use bound parameters. New database files are private to the workstation user through filesystem permissions. The owner can manipulate local records or run multiple processes. Keep sensitive snapshots and replay exports in an appropriately protected directory. The browser service is intended for local use, without an internet or network listener.
