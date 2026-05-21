---
name: deployment
description: 部署运维指南，含 Docker Compose 服务清单、手动部署、Nginx、Systemd、备份
---

## Commands

```bash
docker compose up -d --build        # Full production deploy
docker exec -it library-backend python seed_data.py   # Init DB post-deploy
```

## Services

| Service  | Port | Image                            |
| -------- | ---- | -------------------------------- |
| backend  | 8000 | Builds from `./backend`          |
| frontend | 80   | Builds from `./frontend` (Nginx) |
| postgres | 5432 | `postgres:16`                    |
| searxng  | 8080 | `searxng/searxng:latest`         |

## Manual Deploy

```bash
# Backend
cd backend && python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export SECRET_KEY=$(python3 -c "import secrets; print(secrets.token_hex(32))")
python seed_data.py
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4

# Frontend
cd frontend && npm install && npm run build
```

## Nginx

- Docker: `frontend/nginx.conf` (proxies to `backend:8000`)
- Standalone: `frontend/nginx.example.conf` (proxies to `127.0.0.1:8000`)
- SSE requires: `proxy_buffering off`, `proxy_cache off`, `proxy_read_timeout 300s`

## Systemd

See `DEPLOY.md` for full unit file at `/etc/systemd/system/ai-library.service`.

## Backups

```bash
cp backend/data/library.db "backup/library_$(date +%Y%m%d).db"
cp backend/data/checkpoints.db "backup/checkpoints_$(date +%Y%m%d).db"
cp -r backend/data/chroma_db "backup/chroma_$(date +%Y%m%d)/"
```
