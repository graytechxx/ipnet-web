# ipnet — subnet calculator

CLI + web UI for IPv4 subnet math, VLSM allocation, supernet aggregation, and mask conversion. Built for CCNA/CCNP study and daily networking ops.

**Live:** https://net.anggiprasetyo.my.id

## What's inside

```
ipnet-web/
├── app/
│   ├── server.py            # Flask + REST API
│   └── templates/index.html # tab-based web UI (Tailwind CDN)
├── cli/
│   └── ipnet.py             # standalone CLI (subprocess this or copy to /usr/local/bin/)
└── ipnet-web.service        # systemd unit (gunicorn, 127.0.0.1:8090)
```

## CLI usage

```bash
# Install standalone — no deps beyond Python 3.10+
chmod +x cli/ipnet.py
ln -s "$PWD/cli/ipnet.py" /usr/local/bin/ipnet
pip install rich  # optional, for colored tables

ipnet calc 192.168.1.10/24
ipnet vlsm 10.0.0.0/16 100,50,25,10
ipnet split 192.168.1.0/24 /26
ipnet summary 192.168.0.0/24 192.168.1.0/24 192.168.2.0/24 192.168.3.0/24
ipnet check 10.0.5.10 10.0.0.0/16
ipnet convert /27
ipnet quiz 10        # CCNA-style practice quiz
```

## Web UI

6 tabs mirroring the CLI commands. Backend is stateless — all calculations happen on the Python side via the `ipaddress` stdlib module.

## API

All endpoints are `POST` with JSON body. Response shape: `{ok: true, data: {...}}` or `{ok: false, error: "..."}`.

```
POST /api/calc     {target: "192.168.1.10/24"}
POST /api/vlsm     {base: "10.0.0.0/16", hosts: "100,50,25,10"}
POST /api/split    {network: "192.168.1.0/24", new_prefix: "/26"}
POST /api/summary  {networks: ["192.168.0.0/24", ...]}
POST /api/check    {ip: "10.0.5.10", network: "10.0.0.0/16"}
POST /api/convert  {value: "/27"}
GET  /healthz
```

## Local development

```bash
python3 -m venv venv
source venv/bin/activate
pip install flask gunicorn

# Dev server
python3 app/server.py
# → http://127.0.0.1:8090

# Or production-like via gunicorn
gunicorn --chdir app --bind 127.0.0.1:8090 server:app
```

## Production deploy

1. Copy the project to your server (`/opt/ipnet-web` or anywhere)
2. Create venv + install Flask/gunicorn
3. Edit paths in `ipnet-web.service` to match your install location
4. `sudo cp ipnet-web.service /etc/systemd/system/ && sudo systemctl daemon-reload`
5. `sudo systemctl enable --now ipnet-web`
6. Reverse-proxy via nginx, Cloudflare Tunnel, or expose 8090 directly

## Edge cases handled

- `/31` (RFC 3021 P2P) — both addresses usable, no broadcast
- `/32` (host route) — single address, no first/last/broadcast
- VLSM auto-aligns each block to its boundary
- VLSM detects overflow when base network is too small
- Split clamps display to first 256 subnets when prefix produces more

## License

MIT — see [LICENSE](LICENSE).
