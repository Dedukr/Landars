# Бэкапы PostgreSQL: `management/pg_backup.sh`

Один скрипт для бэкапов и восстановления базы: SQL-дампы (`pg_dump`), базовые бэкапы для восстановления на момент
времени (PITR, `pg_basebackup` + WAL), выгрузка в S3, очистка по срокам хранения и проверки состояния.

Связанные документы: [CICD_RUNBOOK.md](CICD_RUNBOOK.md) — релизы, откат кода, команды на сервере.

> Откат **кода** делается workflow **Deploy** (ввести старый SHA), а не этим скриптом. Перед каждым релизом
> `deploy/deploy.sh` сам делает дамп в `.cd-state/backups/`. `pg_backup.sh` — для регулярных бэкапов и для
> осознанного ручного восстановления **данных**.

## Как запускать

Из корня проекта (на сервере — папка проекта, где лежат `.env` и `docker-compose.yml`):

```bash
./management/pg_backup.sh <команда> [опции]
./management/pg_backup.sh help      # полная справка
./management/pg_backup.sh config    # с какими настройками он сейчас работает
```

Без команды запускается `backup`.

Скрипт работает через `docker compose exec` в контейнере `postgres`. На сервере postgres живёт в долгоживущем
compose-проекте `landars` (его не трогают релизы blue/green), поэтому запускать надо из папки проекта.

## Команды

### Бэкап

| Команда | Что делает |
|---|---|
| `backup` | SQL-дамп `pg_dump` (custom-формат) → `db_backups/postgresql/landarsfood_backup_<время>.dump`, ссылка `latest` на свежий, выгрузка в S3. |
| `pitr-backup` | Базовый бэкап кластера `pg_basebackup` (`pitr_basebackup_<время>`) для восстановления на момент времени вместе с WAL. |
| `full-backup` | `backup` + `pitr-backup`. |

### Восстановление

| Команда | Что делает |
|---|---|
| `restore [файл]` | **Безопасно:** восстанавливает дамп (по умолчанию самый свежий) в соседнюю базу `<POSTGRES_DB>_restore`. Живую базу не трогает. |
| `restore [файл] --promote` | Восстановить в `_restore`, проверить и поменять местами с живой. Старая база остаётся как `<POSTGRES_DB>_old_<время>`. |
| `restore [файл] --promote --no-keep` | То же, старая база удаляется. |
| `restore [файл] --force` | Сразу в живую базу (она удаляется), без проверки. Только если понимаете, зачем. |
| `promote [--no-keep] [--no-validate]` | Повысить уже восстановленную `_restore` до живой. |
| `pitr-restore [имя] [опции]` | Восстановление из базового бэкапа + WAL. Опции: `--target-time '2026-12-04 15:30:00'`, `--target-lsn`, `--target-xid`, `--promote`, `--keep` (по умолчанию) / `--no-keep`. |

После замены живой базы (`--promote`, `--force`, `promote`, `pitr-restore --promote`) скрипт перезапускает бэкенд и
выполняет `migrate`:

* **на сервере с blue/green** (есть `.cd-state/state.env`) — перезапускается живой контейнер
  `landars-backend-<слот>`, и `migrate` идёт в нём. Compose-сервис `backend` не запускается: он поднял бы вторую,
  старую копию приложения рядом с живой;
* **на машине разработчика** — как раньше, через `docker compose` (`backend`).

Celery-воркеры слота скрипт не перезапускает; если восстанавливали на проде, перезапустите их сами:
`docker restart landars-celery-<слот> landars-celery-email-<слот> landars-celery-beat-<слот>`.
Живой слот показывает `.cd/deploy.sh status`.

### Обслуживание и проверки

| Команда | Что делает |
|---|---|
| `stats` (`status`) | Сводка по бэкапам: сколько, какого размера, когда последний. |
| `health` | Проверка: запущен ли контейнер postgres, есть ли папка бэкапов, есть ли дамп моложе суток, настроен ли S3 и есть ли `aws`, сколько свободного места. |
| `pitr-status [--force]` | Включено ли архивирование WAL; `--force` делает переключение WAL для проверки. |
| `wal-list` | Список WAL-файлов с метаданными — чтобы выбрать точку для `pitr-restore`. |
| `cleanup` | Удалить старое по срокам хранения: дампы, PITR, логи, WAL, S3. |
| `space [--run-cleanup]` | Сколько места занято; с флагом — сразу почистить. |
| `wal-cleanup` | Почистить только архив WAL. |
| `databases` | Список баз в кластере (видно `_restore` и `_old_*`). |
| `config`, `version`, `help` | Настройки, версия, справка. |

## Где что лежит

| Что | Где |
|---|---|
| SQL-дампы на хосте | `db_backups/postgresql/` (+ ссылка `latest`) |
| Дамп внутри контейнера | `/var/lib/postgresql/backups` (volume `landars_postgres_backups`) |
| PITR базовые бэкапы | `/var/lib/postgresql/archive/basebackups/` в контейнере, копия `<имя>.tar.gz` в `db_backups/archive/` |
| Архив WAL | `/var/lib/postgresql/archive` (volume `landars_postgres_archive`); в разработке — `…/archive/development` |
| Логи скрипта | `db_backups/logs/backup_<дата>.log`; логи cron — `db_backups/log/` (скрипт их ротирует) |
| S3: дампы | `s3://<bucket>/db_backups/postgresql/<дата>/` |
| S3: PITR | `s3://<bucket>/db_backups/archive/` |
| S3: WAL | `s3://<bucket>/db_backups/wal-g/` (WAL отправляет в S3 `wal-g` внутри образа postgres) |

Если в проекте есть папка `db_data/`, туда же кладётся копия свежего дампа как `db_data/pg.dump`.

## Настройки

Берутся из `.env` в корне проекта (или из файла в `ENV_FILE`).

| Переменная | По умолчанию | Зачем |
|---|---|---|
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | — | База и доступ (обязательно). |
| `POSTGRES_CONTAINER` | находится сам | Явное имя контейнера postgres, если автопоиск ошибается. |
| `SQL_RETENTION_DAYS` | `30` | Сколько дней хранить дампы. |
| `PITR_RETENTION_COUNT` | `2` | Сколько последних базовых бэкапов хранить. |
| `WAL_RETENTION_DAYS` | `14` | Сколько дней хранить WAL. |
| `LOG_RETENTION_DAYS` | `2 × SQL_RETENTION_DAYS` | Сколько хранить логи. |
| `S3_RETENTION_DAYS` | `= SQL_RETENTION_DAYS` | Сколько хранить дампы в S3. |
| `AWS_STORAGE_BUCKET_NAME`, `AWS_S3_REGION_NAME` (`us-east-1`), `S3_STORAGE_CLASS` (`STANDARD_IA`) | — | Выгрузка в S3. Нужен установленный `aws` CLI, иначе выгрузка отключается с предупреждением. |

Контейнер postgres ищется так: `POSTGRES_CONTAINER`, если он запущен → `docker compose ps postgres` → любой
запущенный контейнер с `postgres` в имени.

### Защита продового S3 при разработке

Запись в облако (выгрузка бэкапов, удаление старых из S3, отправка WAL) разрешена, только когда одновременно
`DEBUG=False`, `APP_ENV` пустой или `production`, и `URL_BASE` не `localhost` / `127.0.0.1`
(`postgresql/storage_environment.sh`). На машине разработчика (`APP_ENV=development`) бэкапы остаются только
локально, а продовый бакет доступен лишь на чтение — см. `management/DEVELOPMENT_STORAGE.txt`.

Восстановление продового дампа на машине разработчика (`restore --promote`, `promote`, `pitr-restore`) дополнительно
останавливает локальные `backend` и celery, удаляет локальные dev-файлы, созданные поверх старой базы
(`manage.py prune_development_files --after-database-refresh`), очищает очереди celery и только потом поднимает
сервисы обратно.

## Расписание (cron на сервере)

Проверьте, что реально стоит на сервере: `crontab -l`. Пример:

```cron
# ежедневный дамп в 02:00
0 2 * * * cd <PROJECT_PATH> && ./management/pg_backup.sh backup >> db_backups/log/backup.log 2>&1
# еженедельный базовый бэкап для PITR, воскресенье 03:00
0 3 * * 0 cd <PROJECT_PATH> && ./management/pg_backup.sh pitr-backup >> db_backups/log/pitr.log 2>&1
# очистка по срокам хранения, ежедневно 04:00
0 4 * * * cd <PROJECT_PATH> && ./management/pg_backup.sh cleanup >> db_backups/log/cleanup.log 2>&1
```

## Частые сценарии

**Проверить, что бэкапы живы:** `./management/pg_backup.sh health`, затем `stats`.

**Посмотреть данные из бэкапа, не трогая прод:** `./management/pg_backup.sh restore` → база
`<POSTGRES_DB>_restore`; подключиться к ней через `management/db_tunnel.sh` и клиент БД.

**Откатить данные на дамп:** `restore <файл> --promote` (старая база останется как `_old_<время>`), затем
проверить сайт и перезапустить celery живого слота.

**Откатить на момент перед ошибкой:** `wal-list`, выбрать время, затем
`pitr-restore --target-time '…'` (в отдельный кластер), проверить, и только потом `--promote`.

**Ошибка `column … does not exist` после восстановления:** приложение работает не с той базой, что вы
восстановили. Обычный `restore` пишет в `_restore` — её надо повысить (`promote`), а не ждать, что живая база
изменится.
