# Console / IoT Monitor Bootstrap

Step-by-step notes for bringing the fleet to the point where the rendezvous console can start ingesting live device health.

## 1. Host (Hub) Prep

- Hardened SSH: `~/raspi_key` grants access on port `2222`; host key pinned for each Pi.
- Central Git: working tree at `~/Scripts`, bare remote at `~/Scripts.git`.
- Device keys (`iot01`, `iot02`) appended to host `~/.ssh/authorized_keys`.

## 2. Node Provisioning

- Fixed addressing (LAN/WLAN) per `iot/rendez_vous_plan.md`.
- Each Pi runs `ssh` on port `2222` with user `sohiot`, key-only login.
- Rendezvous agent placeholder: systemd timer powers the node, rendezvous scripts ready under `~/Scripts/iot`.

## 3. Git Sync Workflow

- Clone command run on both Pis:  
  `git clone sohdo@10.0.0.11:/home/sohdo/Scripts.git ~/Scripts`
- Node identity configured:  
  `git config --global user.name iot0X`  
  `git config --global user.email iot0X@sohdo.local`
- Update loop: host commits → `git push origin main`; nodes pull on demand (`cd ~/Scripts && git pull`).

## 4. Bidi Channel Smoke Tests

- Scripts live in `~/Scripts/iot/rendezvous_tests/`.
- Configure environment: `cp env.example env && . ./env`.
- TX test: `./tx_health.sh` posts lease + health payload.
- RX test: `LEASE_ID=$(jq -r '.lease_id' /tmp/rendezvous_health.json)` then `./rx_manifest.sh "$LEASE_ID"`.
- Results stored in `/tmp/rendezvous_health.json` and `/tmp/rendezvous_manifest.json`.
- Next evolution: replace the shell scripts with the asyncio agent at `iot/agent/main.py` once the comm engine endpoints are live.

## 5. Console Kick-off Checklist

- Verify host DB/object storage see incoming T0 payloads.
- Confirm lease API shows nodes as active when TX test runs.
- Wire console backend to read from Postgres/object store populated by the tests.
- Deploy the FastAPI comm engine (`iot/comm_engine`) and HTMX console shell.
  - `cd iot/comm_engine && uvicorn app.main:app --reload`
  - Browse to `http(s)://<host>:8000/console` for the scaffolded landing page showing live health + OS snapshots.
- After console MVP is ready, schedule full rendezvous agent rollout via systemd service pointing to these scripts.
