# DigitalOcean production deployment

Production stack:
- Caddy: ports 80/443 and automatic TLS
- Django + Gunicorn: internal port 8000
- Telegram bot: separate container, same application image
- PostgreSQL 16: private Docker network only

## Server commands

```bash
git clone <your-repository-url> health_secretary
cd health_secretary
cp .env.prod.example .env
nano .env

docker compose -f docker-compose.prod.yml build
docker compose -f docker-compose.prod.yml up -d

docker compose -f docker-compose.prod.yml ps
docker compose -f docker-compose.prod.yml logs -f web
```

## Create admin

```bash
docker compose -f docker-compose.prod.yml exec web python manage.py createsuperuser
```

## Update

```bash
git pull
docker compose -f docker-compose.prod.yml build
docker compose -f docker-compose.prod.yml up -d
```

## Back up PostgreSQL

```bash
docker compose -f docker-compose.prod.yml exec -T db \
  pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB" > backup.sql
```
