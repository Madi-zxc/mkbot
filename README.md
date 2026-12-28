# MK Family: бот-гид по ресторанам

Запуск (Python 3.10+, без зависимостей): `python server.py`, затем http://localhost:8000
Проверка диалогов: `python test.py`. Панель оператора: `/operator?key=demo` (задайте свой OPERATOR_KEY).

## Деплой на Render
New → Web Service → ваш репозиторий. Build: `true`, Start: `python server.py`.

## WhatsApp Cloud API (тестовый номер Meta)
1. developers.facebook.com → создать приложение → добавить WhatsApp.
2. В Render задать переменные: WA_TOKEN, WA_PHONE_ID, WA_VERIFY_TOKEN (любая строка), WA_APP_SECRET, OPERATOR_PHONE.
3. Webhook URL: `https://<ваш-домен>/webhook`, тот же verify token, подписка на `messages`.
4. Добавить свой номер в список получателей теста.

## Ограничения
Диалоги хранятся в памяти и пропадают при перезапуске. Перевод на казахский и разбор свободных фраз работают при заданном GEMINI_API_KEY. Только тестовые данные, оплата имитируется.
