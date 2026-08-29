# Health Secretary Sync — Android MVP

Небольшое Android-приложение, которое читает **только шаги** из Android Health Connect и отправляет их в Django Health Secretary.

## Поток пользователя

1. Пользователь привязывает Telegram к веб-аккаунту.
2. В `/dashboard/` появляется кнопка **«Подключить Android»**.
3. Пользователь устанавливает APK `Health Secretary Sync`.
4. Нажимает кнопку на Android или сканирует QR-код с ПК.
5. Приложение получает адрес Django и персональный API key через custom deep link.
6. Пользователь нажимает **«Подключить Health Connect»** и разрешает `READ_STEPS`.
7. Нажимает **«Синхронизировать сейчас»**.

Для первой версии синхронизация намеренно выполняется при открытом приложении. Это сохраняет onboarding максимально простым и не требует отдельного разрешения на чтение health-данных в фоне. `StepsSyncWorker` уже подготовлен для следующего этапа фоновой синхронизации.

## Требования

- Android 8+ (`minSdk 26`)
- Android Studio Ladybug или новее
- Health Connect на устройстве
- Django-сервер доступен по HTTPS

## Важное для локальной разработки

Android-приложение намеренно запрещает HTTP. Поэтому `SITE_BASE_URL=http://127.0.0.1:8000` нельзя использовать на реальном телефоне.

Для разработки используйте HTTPS-туннель (например, Cloudflare Tunnel или другой), а в `.env`:

```env
SITE_BASE_URL=https://ваш-домен.example
```

## Открыть проект

Откройте папку `android/HealthSecretarySync` в Android Studio и дождитесь Gradle Sync.

## Сборка debug APK

```bash
./gradlew assembleDebug
```

Готовый APK:

```text
app/build/outputs/apk/debug/app-debug.apk
```

## Django API

### POST `/api/activity/sync/`

```http
Authorization: Bearer <api_key>
Content-Type: application/json
```

```json
{
  "date": "2026-08-28",
  "steps": 7842
}
```

### GET `/api/activity/today/`

Возвращает сегодняшние данные активности для проверки подключения.

## Production security

Custom deep link удобен для MVP. Перед публикацией в Google Play рекомендуется заменить его на Android App Links + одноразовый short-lived pairing token, чтобы персональный API key никогда не попадал в URL.
