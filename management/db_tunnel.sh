#!/usr/bin/env bash
#
# Open your database from your own computer WITHOUT exposing Postgres to the internet.
#
#   management/db_tunnel.sh user@server            # then connect to 127.0.0.1:15432
#   management/db_tunnel.sh user@server 15433      # another local port
#   REMOTE_PORT=5433 management/db_tunnel.sh user@server
#
# Postgres on the server only listens on the server's own loopback (127.0.0.1:5432). This forwards a port on YOUR
# machine to it through SSH (encrypted, authenticated by your SSH key). Leave it running while you work; Ctrl+C closes it.
#
# Then use any client with: host 127.0.0.1, port <local port>, and the POSTGRES_USER / POSTGRES_PASSWORD / POSTGRES_DB
# from the server's .env. In DBeaver / TablePlus / DataGrip you can instead use their built-in "SSH tunnel" tab with
# the same server and key (host 127.0.0.1, port 5432 on the remote side).
set -euo pipefail
TARGET="${1:-}"; LOCAL_PORT="${2:-15432}"; REMOTE_PORT="${REMOTE_PORT:-5432}"
[[ -n "$TARGET" ]] || { sed -n '3,15p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
echo "Tunnel: 127.0.0.1:${LOCAL_PORT}  ->  ${TARGET} -> its 127.0.0.1:${REMOTE_PORT}   (Ctrl+C to close)"
exec ssh -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -L "127.0.0.1:${LOCAL_PORT}:127.0.0.1:${REMOTE_PORT}" "$TARGET"
