# Web Chat Server Sample (`marten` + CRIU Live Migration Demo)

This sample builds a minimal **in-memory Web Chat server** (`webchat`) managed by `marten` on top of `python:alpine`.

Because chat messages and uptime are intentionally stored **only in process RAM** (not on disk) and responses send `Connection: close`, this sample is ideal for demonstrating:

- Building layered `marten` images with `minc` + `marten commit` + `marten tag`
- Running a background container with port forwarding (`-n dens -p 8080:8080`)
- Preserving live RAM state across `marten checkpoint` / `marten restore`
- Live-migrating an active web application to another host with `marten migrate` while keeping the browser open

---

## Files

- [`chat-server.py`](./chat-server.py): Dependency-free Python 3 HTTP server + single-page HTML/JS chat UI listening on `0.0.0.0:8080`.
- [`build.sh`](./build.sh): POSIX shell script that pulls `python:alpine`, installs `/usr/local/bin/chat-server` inside a temporary container, commits it as `webchat`, and cleans up the build container.

---

## 1. Build the `webchat` Image

Run with `sudo` if you plan to run, checkpoint, or migrate the container as root (stored under `/var/lib/mincs`):

```sh
sudo ./samples/marten/webchat/build.sh
```

Or build rootlessly into `~/.local/share/mincs`:

```sh
./samples/marten/webchat/build.sh
```

Verify the image:

```sh
sudo marten li
```

To rebuild cleanly after modifying `chat-server.py`, pass `--force`.

---

## 2. Run the Container

### Root mode (required for CRIU checkpoint/restore & migration)

```sh
sudo ./minc -r webchat -B --name chat1 -n dens -p 8080:8080 \
  python3 -u /usr/local/bin/chat-server
```

### Rootless mode (local testing with `pasta`)

```sh
./minc -r webchat -B --user 0 --name chat1 -n pasta -p 8080:8080 \
  python3 -u /usr/local/bin/chat-server
```

Check status and logs:

```sh
sudo marten lc
sudo marten logs -f chat1
```

### Changing the Listening / Published Port

If port `8080` is already in use on the host, change the published port (or the container's internal listening port as well):

```sh
# 1. Change host port only (18080 -> container 8080)
sudo ./minc -r webchat -B --name chat1 -n dens -p 18080:8080 \
  python3 -u /usr/local/bin/chat-server

# 2. Change both host and container listening ports (--port 18080 or -e PORT=18080)
sudo ./minc -r webchat -B --name chat1 -n dens -p 18080:18080 \
  python3 -u /usr/local/bin/chat-server --port 18080

# 3. Change host port on a running container while preserving in-memory chat history
sudo marten checkpoint chat1
sudo marten restore -p 18080:8080 chat1
```

---

## 3. Try the Chat UI / API

Open `http://localhost:8080/` (or `http://<HOST_IP>:18080/` if you remapped the port) in a browser, or test from the command line with `curl`:

```sh
curl -fsS http://localhost:8080/healthz
curl -fsS -X POST http://localhost:8080/api/messages \
  -H 'Content-Type: application/json' \
  -d '{"user":"alice","text":"hello from mincs!"}'
curl -fsS http://localhost:8080/api/messages
```

> **Note (root `-n dens` from the same host)**: `minc-dens` excludes `127.0.0.0/8` from host `output` DNAT rules. If `http://localhost:8080/` does not connect when running in root `dens` mode on the same host, connect via the host's LAN IP (`http://<HOST_IP>:8080/`) or directly to the container's `mincbr0` IP (`cat /var/lib/mincs/containers/<UUID>/ipv4`).

The header displays the container hostname, PID, uptime, and in-memory message count.

---

## 4. Checkpoint & Restore Demo (Local)

1. Post a couple of messages in the chat UI.
2. Checkpoint (suspend) the container:
   ```sh
   sudo marten checkpoint chat1
   sudo marten lc   # STATUS: CHECKPOINTED
   ```
   While checkpointed, `http://localhost:8080/` is unreachable and the browser badge changes to `reconnecting...`.
3. Restore the container:
   ```sh
   sudo marten restore chat1
   ```
4. Within 2 seconds, the browser reconnects automatically and shows **all previously posted in-memory messages and continued uptime**.

---

## 5. Live Migration Demo (Over SSH)

Ensure the destination host is prepared according to the [Container Migration & SSH Setup Guide](../../../docs/migration.md) ([日本語](../../../docs/ja/migration.md)).

```sh
# Preflight check
sudo marten migrate --check --remote-sudo -i /root/.ssh/id_mincs_migrate \
  chat1 minc-migrator@hostB

# Live migrate (pre-copy is default; --tcp-close cleanly drops any transient poll socket)
sudo marten migrate --tcp-close --remote-sudo -i /root/.ssh/id_mincs_migrate \
  -p 8080:8080 chat1 minc-migrator@hostB
```

Open `http://hostB:8080/` — all in-memory messages, uptime, and chat log history continue on `hostB` with the updated container hostname (`chat1` or `--name` override).

---

## 6. Cleanup

```sh
sudo marten stop chat1
sudo marten rm chat1
# Optional: remove the built image
sudo marten rmi webchat
```
