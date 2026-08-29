# Как правильно обновляться на новую версию

Каждый раз, когда получаешь новый архив от Claude — **не удаляй старую папку
проекта одним махом и не распаковывай новую поверх вслепую**. Это ровно то,
из-за чего терялись данные раньше (см. историю с `db.sqlite3`).

## Главное правило

Твои личные данные (`.env` с токенами и база данных) должны жить **отдельно**
от кода, который ты заменяешь. Тогда обновление кода их вообще не касается.

Если ещё не настроено — сделай один раз:

```bash
mkdir -p ~/health_secretary_data
```

И в `.env` пропиши (или проверь, что уже прописано):
```bash
SQLITE_PATH=/home/bors/health_secretary_data/db.sqlite3
```

## Порядок обновления (каждый раз)

1. **Останови процессы** — Ctrl+C у бота (`python -m bot.main`) и у сайта
   (`python manage.py runserver`), если они запущены

2. **Скопируй свой `.env`** в безопасное место (на всякий случай, хотя он и
   так вне архива):
   ```bash
   cp ~/HS/health_secretary/.env ~/health_secretary_data/.env.backup
   ```

3. **Распакуй новый архив в отдельную временную папку**, не поверх старой:
   ```bash
   cd ~/HS
   unzip health_secretary_mvp.zip -d new_version
   ```

4. **Перенеси свой `.env`** в новую папку:
   ```bash
   cp ~/health_secretary_data/.env.backup new_version/health_secretary/.env
   ```

5. **Проверь, что `SQLITE_PATH` в `.env` по-прежнему указывает** на
   `~/health_secretary_data/db.sqlite3` — эта строка должна остаться такой же,
   какая была, тогда старые данные подхватятся автоматически

6. **Замени старую папку новой:**
   ```bash
   mv health_secretary health_secretary_old_backup   # на всякий случай, не удаляем сразу
   mv new_version/health_secretary health_secretary
   ```

7. **Обнови зависимости и применяй миграции** (новые версии иногда добавляют
   поля в базу):
   ```bash
   cd health_secretary
   source venv/bin/activate   # если используешь venv
   pip install -r requirements.txt
   python manage.py migrate
   ```

8. **Запусти заново** оба процесса:
   ```bash
   python -m bot.main
   # и в отдельном терминале:
   python manage.py runserver
   ```

9. Убедись, что всё работает и старые данные на месте — только после этого
   можно удалить `health_secretary_old_backup`

## Если используешь Docker

Тут проще — том (`volume`) с базой не связан с образом, поэтому пересборка
образа в принципе не трогает данные. Просто:
```bash
docker compose build
docker compose up -d
```
База в volume `bot_data` останется как была (см. `docker-compose.yml`).

## Если уже настроил git + GitHub

Тогда вместо ручного копирования файлов проще накатывать изменения через
`git pull` (если создашь себе такой рабочий процесс — например, будешь сам
коммитить файлы, которые я присылаю, в свой репозиторий). Но `.env` и
`db.sqlite3` всё равно должны оставаться вне репозитория — они и так в
`.gitignore`, это не изменится.
