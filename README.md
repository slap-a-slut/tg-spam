# Telegram user sender

Скрипт для регулярной отправки одного и того же сообщения в выбранные диалоги Telegram.

## Быстрый старт для Windows (один файл)

1. Установите Python для Windows: https://www.python.org/downloads/windows/
2. При установке включите опцию `Add python.exe to PATH`.
3. Откройте папку проекта и дважды кликните `START_HERE.bat`.
4. На первом запуске откроется мастер настройки:
   - `API ID`
   - `API HASH`
   - текст сообщения
   - режим чатов (`all_groups`, `all_chats`, `explicit`)
   - интервалы отправки
5. После завершения мастер сохранит `config.json` и сразу запустит цикл.
6. На следующих запусках просто снова открывайте `START_HERE.bat`.

## Что делает `START_HERE.bat`

- Создает `.venv` при первом запуске
- Устанавливает зависимости из `requirements.txt`
- Запускает `tg_user_sender.py`
- Если `config.json` отсутствует, скрипт автоматически запускает мастер настройки

## Важные файлы

- `START_HERE.bat` - точка входа для Windows
- `tg_user_sender.py` - основной скрипт
- `config.json` - ваш рабочий конфиг (создается автоматически)
- `config.example.json` - пример конфига

## Ручные команды (опционально)

Показать список диалогов:

```bash
python tg_user_sender.py --config config.json --list-dialogs
```

Разовый проход:

```bash
python tg_user_sender.py --config config.json --once
```

Перезапустить мастер настройки:

```bash
python tg_user_sender.py --config config.json --init
```

## Примечание по первой авторизации

При первом реальном подключении Telegram запросит:
- номер телефона
- код подтверждения
- пароль 2FA (если включен)

После этого сессия сохраняется локально в `.session`-файл.
