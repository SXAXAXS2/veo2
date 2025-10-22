# Video Downloader API

Простой асинхронный API для загрузки видео.

## Деплой на Render.com

1. Зарегистрируйтесь на [render.com](https://render.com)
2. New → Web Service
3. Подключите GitHub репозиторий
4. Настройки:
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `hypercorn app:app --bind 0.0.0.0:$PORT`
   - **Root Directory**: `api`
5. Deploy

## Эндпоинты

- `POST /api/download` - создать задачу
- `GET /api/status/{task_id}` - статус
- `GET /api/download/{task_id}` - скачать файл

## Фичи

- YouTube, VK, Instagram
- Псевдоочередь (макс 5 задач)
- Обход YouTube защиты
- Автоочистка через 2 часа
- Макс качество 720p

