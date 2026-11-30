Рабочее окружение U-Bro — **dev**: API и админка находятся на `https://api.dev.u-bro.ru` (админка: `/admin/`). По умолчанию изменения выкладываются в `ubro-dev`; production на `u-bro.ru` обновляется только по отдельному указанию.

Запуск:

Dev:
```bash
cd Backend-Bot-master/
docker compose -p ubro-dev -f docker-compose.yml -f docker-compose.dev.yml up -d --build
```

Prod:
```bash
cd Backend-Bot-master/
docker compose -p ubro-prod -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```