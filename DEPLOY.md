# Деплой на DigitalOcean Kubernetes (DOKS)

## Что понадобится

- Аккаунт DigitalOcean с привязанной картой
- Установленный [doctl](https://docs.digitalocean.com/reference/doctl/how-to/install/) — консольная утилита DO
- Установленный `kubectl`
- Установленный Docker (для сборки образа)

Авторизуйся:
```bash
doctl auth init
```

## 1. Создаём Container Registry (хранилище образов)

```bash
doctl registry create health-secretary-registry
doctl registry login
```

## 2. Собираем и пушим образ

Из корня проекта (там, где Dockerfile):

```bash
docker build -t registry.digitalocean.com/health-secretary-registry/health-secretary-bot:latest .
docker push registry.digitalocean.com/health-secretary-registry/health-secretary-bot:latest
```

## 3. Создаём Kubernetes-кластер

Самый дешёвый вариант — один узел (нода) с минимальными ресурсами, этого более
чем достаточно для одного бота:

```bash
doctl kubernetes cluster create health-secretary-cluster \
  --region fra1 \
  --node-pool "name=pool-main;size=s-1vcpu-2gb;count=1"
```

Команда сама пропишет доступ в `~/.kube/config` — `kubectl` сразу заработает
на новый кластер.

## 4. Разрешаем кластеру тянуть образы из твоего registry

```bash
doctl kubernetes cluster registry add health-secretary-cluster
```

## 5. Применяем манифесты

```bash
kubectl apply -f k8s/namespace.yaml
```

Создаём секрет с токенами (замени значения на свои):

```bash
kubectl create secret generic health-secretary-env \
  --namespace health-secretary \
  --from-literal=TELEGRAM_BOT_TOKEN=твой_токен_бота \
  --from-literal=GROQ_API_KEY=твой_ключ_groq \
  --from-literal=OPENAI_API_KEY= \
  --from-literal=DJANGO_SECRET_KEY=$(openssl rand -hex 32) \
  --from-literal=APP_TIMEZONE=Europe/Moscow
```

Применяем том и деплой:

```bash
kubectl apply -f k8s/pvc.yaml
```

Перед применением деплоя — открой `k8s/deployment.yaml` и замени
`YOUR_REGISTRY_NAME` на `health-secretary-registry` (или своё название,
если называл иначе):

```bash
kubectl apply -f k8s/deployment.yaml
```

## 6. Проверяем, что бот запустился

```bash
kubectl get pods -n health-secretary
kubectl logs -f -n health-secretary deployment/health-secretary-bot
```

В логах должно появиться `Бот запущен. Ctrl+C для остановки.` — значит всё ок,
можно писать боту в Telegram.

## Обновление бота после изменений в коде

Рекомендуется тегировать образ версией из файла `VERSION` (не только `latest`) —
так можно быстро откатиться на предыдущий рабочий образ, если что-то пойдёт не так:

```bash
VERSION=$(cat VERSION)
docker build -t registry.digitalocean.com/health-secretary-registry/health-secretary-bot:$VERSION \
             -t registry.digitalocean.com/health-secretary-registry/health-secretary-bot:latest .
docker push registry.digitalocean.com/health-secretary-registry/health-secretary-bot:$VERSION
docker push registry.digitalocean.com/health-secretary-registry/health-secretary-bot:latest
kubectl rollout restart deployment/health-secretary-bot -n health-secretary
```

Откат на предыдущую версию, если что-то сломалось:
```bash
kubectl set image deployment/health-secretary-bot \
  bot=registry.digitalocean.com/health-secretary-registry/health-secretary-bot:0.6.0 \
  -n health-secretary
```

## Полезные команды

```bash
# посмотреть логи в реальном времени
kubectl logs -f -n health-secretary deployment/health-secretary-bot

# зайти внутрь контейнера (например, чтобы вручную посмотреть базу)
kubectl exec -it -n health-secretary deployment/health-secretary-bot -- /bin/sh

# посмотреть, сколько ресурсов реально ест под
kubectl top pod -n health-secretary
```

## Про стоимость

Самый дешёвый узел DOKS (`s-1vcpu-2gb`) — это управляющая плоскость (control
plane) бесплатно + оплата только за ноду, порядка $12-18/мес на момент
написания (уточняй актуальные цены на сайте DO). Плюс Block Storage под базу —
копейки за 1 ГБ.

**Честно:** для одного личного бота Kubernetes — это как забивать гвоздь
микроскопом, greenfield-оверинжиниринг. Если самоцель — именно научиться
k8s, ок, погнали. Если цель — просто чтобы бот стабильно работал, дешевле
и проще был бы один Droplet за $6/мес с `docker compose up -d` и `systemd`
для автозапуска — без кластера, без registry, без manifests. Могу собрать
и такой вариант, если передумаешь.

## Про базу данных

Сейчас используется SQLite на постоянном томе (PVC) — это нормально работает
при `replicas: 1`, как и настроено в `deployment.yaml`. Если в будущем
понадобится больше надёжности (бэкапы, репликация) — можно перейти на
[DigitalOcean Managed PostgreSQL](https://www.digitalocean.com/products/managed-databases-postgresql),
это отдельная услуга, база будет жить вне кластера. Дай знать, если захочешь
такой апгрейд — потребуется поменять `DATABASES` в `settings.py` и добавить
драйвер `psycopg2` в `requirements.txt`.
