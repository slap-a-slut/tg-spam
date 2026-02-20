#!/usr/bin/env python3
import argparse
import asyncio
import json
import logging
import random
import signal
import sys
from pathlib import Path
from typing import Any

from telethon import TelegramClient
from telethon.errors import FloodWaitError, RPCError


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Регулярная отправка одного сообщения в выбранные Telegram-чаты."
    )
    parser.add_argument(
        "--config",
        default="config.json",
        help="Путь к JSON-конфигу (по умолчанию: config.json)",
    )
    parser.add_argument(
        "--list-dialogs",
        action="store_true",
        help="Показать список доступных диалогов и выйти",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Сделать только один проход отправки и выйти",
    )
    parser.add_argument(
        "--init",
        action="store_true",
        help="Запустить мастер настройки и пересоздать config.json",
    )
    return parser.parse_args()


def load_config(config_path: Path) -> dict[str, Any]:
    if not config_path.exists():
        raise FileNotFoundError(
            f"Не найден конфиг: {config_path}. Запустите скрипт с --init или START_HERE.bat."
        )

    with config_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    required = ["api_id", "api_hash", "session_name", "message_text", "targets", "send"]
    missing = [key for key in required if key not in data]
    if missing:
        raise ValueError(f"В конфиге отсутствуют обязательные поля: {', '.join(missing)}")

    targets = data.get("targets", {})
    send = data.get("send", {})

    targets.setdefault("mode", "all_groups")
    targets.setdefault("explicit", [])
    targets.setdefault("include_archived", False)
    targets.setdefault("skip_ids", [])
    targets.setdefault("skip_usernames", [])

    send.setdefault("cycle_delay_seconds", 3600)
    send.setdefault("per_chat_delay_min_seconds", 3)
    send.setdefault("per_chat_delay_max_seconds", 8)
    send.setdefault("cycle_jitter_seconds", 0)
    send.setdefault("max_floodwait_seconds", 1800)

    data.setdefault("dry_run", False)
    data.setdefault("log_level", "INFO")

    return data


def prompt_text(prompt: str, default: str | None = None, allow_empty: bool = False) -> str:
    while True:
        hint = f" [{default}]" if default is not None else ""
        raw = input(f"{prompt}{hint}: ").strip()
        if not raw and default is not None:
            return default
        if raw or allow_empty:
            return raw
        print("Значение не может быть пустым, попробуйте снова.")


def prompt_int(prompt: str, default: int | None = None, min_value: int | None = None) -> int:
    while True:
        raw = prompt_text(prompt, str(default) if default is not None else None)
        try:
            value = int(raw)
        except ValueError:
            print("Нужно ввести целое число.")
            continue
        if min_value is not None and value < min_value:
            print(f"Число должно быть не меньше {min_value}.")
            continue
        return value


def prompt_float(
    prompt: str, default: float | None = None, min_value: float | None = None
) -> float:
    while True:
        raw = prompt_text(prompt, str(default) if default is not None else None)
        try:
            value = float(raw.replace(",", "."))
        except ValueError:
            print("Нужно ввести число.")
            continue
        if min_value is not None and value < min_value:
            print(f"Число должно быть не меньше {min_value}.")
            continue
        return value


def prompt_bool(prompt: str, default: bool = False) -> bool:
    suffix = "Y/n" if default else "y/N"
    while True:
        raw = input(f"{prompt} ({suffix}): ").strip().lower()
        if not raw:
            return default
        if raw in {"y", "yes", "д", "да"}:
            return True
        if raw in {"n", "no", "н", "нет"}:
            return False
        print("Введите y/yes или n/no.")


def prompt_mode() -> str:
    print("Выберите, куда отправлять сообщение:")
    print("1 - all_groups (все группы/мегагруппы)")
    print("2 - all_chats (все диалоги)")
    print("3 - explicit (только указанные чаты)")
    while True:
        choice = input("Ваш выбор [1]: ").strip() or "1"
        if choice == "1":
            return "all_groups"
        if choice == "2":
            return "all_chats"
        if choice == "3":
            return "explicit"
        print("Введите 1, 2 или 3.")


def parse_explicit_input(raw: str) -> list[Any]:
    items: list[Any] = []
    for part in raw.split(","):
        value = part.strip()
        if not value:
            continue
        if value.lstrip("-").isdigit():
            items.append(int(value))
        else:
            items.append(value)
    return items


def build_config_interactively(config_path: Path) -> dict[str, Any]:
    print("")
    print("=== Мастер настройки tg_user_sender ===")
    print("Подготовьте API ID и API HASH с https://my.telegram.org")
    print("")

    api_id = prompt_int("API ID", min_value=1)
    api_hash = prompt_text("API HASH")
    session_name = prompt_text("Имя сессии", default="my_user_session")
    message_text = prompt_text("Текст сообщения")

    mode = prompt_mode()
    explicit: list[Any] = []
    if mode == "explicit":
        print(
            "Укажите цели через запятую (ID, @username или название). "
            "Пример: -1001234567890, @my_group, Team Chat"
        )
        while True:
            raw = prompt_text("Список чатов")
            explicit = parse_explicit_input(raw)
            if explicit:
                break
            print("Список пуст. Добавьте хотя бы один чат.")

    include_archived = prompt_bool("Включать архивные чаты", default=False)
    cycle_delay_minutes = prompt_float(
        "Интервал между полными проходами (в минутах)", default=60.0, min_value=0.1
    )
    per_chat_delay_min_seconds = prompt_float(
        "Минимальная пауза между чатами (секунды)", default=3.0, min_value=0.0
    )
    per_chat_delay_max_seconds = prompt_float(
        "Максимальная пауза между чатами (секунды)", default=8.0, min_value=0.0
    )
    cycle_jitter_seconds = prompt_float(
        "Случайное отклонение интервала между проходами (секунды)",
        default=60.0,
        min_value=0.0,
    )
    max_floodwait_seconds = prompt_int(
        "Максимальный FloodWait для ожидания (секунды)", default=1800, min_value=1
    )
    dry_run = prompt_bool("Включить dry_run (без реальной отправки)", default=False)

    config: dict[str, Any] = {
        "api_id": api_id,
        "api_hash": api_hash,
        "session_name": session_name,
        "message_text": message_text,
        "targets": {
            "mode": mode,
            "explicit": explicit,
            "include_archived": include_archived,
            "skip_ids": [],
            "skip_usernames": [],
        },
        "send": {
            "cycle_delay_seconds": int(cycle_delay_minutes * 60),
            "per_chat_delay_min_seconds": per_chat_delay_min_seconds,
            "per_chat_delay_max_seconds": per_chat_delay_max_seconds,
            "cycle_jitter_seconds": cycle_jitter_seconds,
            "max_floodwait_seconds": max_floodwait_seconds,
        },
        "dry_run": dry_run,
        "log_level": "INFO",
    }

    config_path.parent.mkdir(parents=True, exist_ok=True)
    with config_path.open("w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)
        f.write("\n")

    print("")
    print(f"Конфиг сохранен: {config_path.resolve()}")
    print("При необходимости вы можете отредактировать этот файл вручную.")
    print("")

    return config


def normalize_username(value: str | None) -> str:
    if not value:
        return ""
    return value.lower().lstrip("@")


def is_group_like(dialog: Any) -> bool:
    # dialog.is_group покрывает обычные группы и мегагруппы.
    if dialog.is_group:
        return True
    entity = getattr(dialog, "entity", None)
    # Некоторые мегагруппы могут идти как channel c флагом megagroup.
    if dialog.is_channel and getattr(entity, "megagroup", False):
        return True
    return False


def parse_explicit_targets(explicit: list[Any]) -> tuple[set[int], set[str], set[str]]:
    ids: set[int] = set()
    usernames: set[str] = set()
    titles: set[str] = set()

    for item in explicit:
        if isinstance(item, int):
            ids.add(item)
            continue
        if not isinstance(item, str):
            continue

        raw = item.strip()
        if not raw:
            continue

        if raw.startswith("@"):
            usernames.add(normalize_username(raw))
            continue

        if raw.lstrip("-").isdigit():
            ids.add(int(raw))
            continue

        titles.add(raw.casefold())

    return ids, usernames, titles


async def list_dialogs(client: TelegramClient) -> None:
    print("id\ttype\tusername\ttitle")
    async for dialog in client.iter_dialogs(ignore_migrated=True):
        username = normalize_username(getattr(dialog.entity, "username", None))

        if dialog.is_user:
            d_type = "user"
        elif is_group_like(dialog):
            d_type = "group"
        elif dialog.is_channel:
            d_type = "channel"
        else:
            d_type = "other"

        title = (dialog.name or "").replace("\t", " ").strip()
        print(f"{dialog.id}\t{d_type}\t@{username if username else '-'}\t{title}")


async def resolve_targets(client: TelegramClient, config: dict[str, Any]) -> list[Any]:
    tcfg = config["targets"]
    mode = str(tcfg.get("mode", "all_groups"))
    include_archived = bool(tcfg.get("include_archived", False))

    skip_ids = {int(x) for x in tcfg.get("skip_ids", [])}
    skip_usernames = {normalize_username(x) for x in tcfg.get("skip_usernames", [])}

    explicit_ids, explicit_usernames, explicit_titles = parse_explicit_targets(
        tcfg.get("explicit", [])
    )

    targets: list[Any] = []

    async for dialog in client.iter_dialogs(ignore_migrated=True):
        if not include_archived and getattr(dialog, "folder_id", None) == 1:
            continue

        d_id = int(dialog.id)
        d_username = normalize_username(getattr(dialog.entity, "username", None))
        d_title = (dialog.name or "").casefold()

        if d_id in skip_ids:
            continue
        if d_username and d_username in skip_usernames:
            continue

        matches = False
        if mode == "all_groups":
            matches = is_group_like(dialog)
        elif mode == "all_chats":
            matches = True
        elif mode == "explicit":
            matches = (
                d_id in explicit_ids
                or (d_username and d_username in explicit_usernames)
                or (d_title and d_title in explicit_titles)
            )
        else:
            raise ValueError(
                "targets.mode должен быть одним из: all_groups, all_chats, explicit"
            )

        if matches:
            targets.append(dialog)

    return targets


async def send_message_with_retries(
    client: TelegramClient,
    dialog: Any,
    message_text: str,
    max_floodwait_seconds: int,
    dry_run: bool,
) -> bool:
    target_name = dialog.name or str(dialog.id)
    if dry_run:
        logging.info("[DRY RUN] -> %s (%s)", target_name, dialog.id)
        return True

    try:
        await client.send_message(dialog.entity, message_text)
        logging.info("Отправлено -> %s (%s)", target_name, dialog.id)
        return True
    except FloodWaitError as err:
        wait_seconds = int(getattr(err, "seconds", 0))
        if wait_seconds > max_floodwait_seconds:
            logging.error(
                "FloodWait %ss для %s (%s) превышает max_floodwait_seconds=%s. Останавливаю.",
                wait_seconds,
                target_name,
                dialog.id,
                max_floodwait_seconds,
            )
            raise

        wait_real = wait_seconds + random.uniform(1, 3)
        logging.warning(
            "FloodWait %ss для %s (%s). Пауза %.1fs и повтор.",
            wait_seconds,
            target_name,
            dialog.id,
            wait_real,
        )
        await asyncio.sleep(wait_real)

        await client.send_message(dialog.entity, message_text)
        logging.info("Отправлено после FloodWait -> %s (%s)", target_name, dialog.id)
        return True
    except RPCError as err:
        logging.error("RPC ошибка для %s (%s): %s", target_name, dialog.id, err)
        return False
    except Exception as err:  # noqa: BLE001
        logging.exception("Неожиданная ошибка для %s (%s): %s", target_name, dialog.id, err)
        return False


async def send_round(client: TelegramClient, config: dict[str, Any]) -> tuple[int, int]:
    scfg = config["send"]
    message_text = str(config["message_text"])
    dry_run = bool(config.get("dry_run", False))
    max_floodwait = int(scfg.get("max_floodwait_seconds", 1800))

    delay_min = float(scfg.get("per_chat_delay_min_seconds", 3))
    delay_max = float(scfg.get("per_chat_delay_max_seconds", 8))
    if delay_min > delay_max:
        logging.warning(
            "per_chat_delay_min_seconds > per_chat_delay_max_seconds, меняю местами"
        )
        delay_min, delay_max = delay_max, delay_min

    targets = await resolve_targets(client, config)
    if not targets:
        logging.warning("Не найдено чатов для отправки по текущему targets.mode")
        return 0, 0

    logging.info("Старт прохода: %s чатов", len(targets))
    success = 0

    for idx, dialog in enumerate(targets):
        ok = await send_message_with_retries(
            client,
            dialog,
            message_text,
            max_floodwait,
            dry_run,
        )
        if ok:
            success += 1

        if idx < len(targets) - 1:
            sleep_for = random.uniform(delay_min, delay_max)
            logging.debug("Пауза между чатами: %.2fs", sleep_for)
            await asyncio.sleep(sleep_for)

    return success, len(targets)


def build_cycle_delay(send_cfg: dict[str, Any]) -> float:
    base = float(send_cfg.get("cycle_delay_seconds", 3600))
    jitter = float(send_cfg.get("cycle_jitter_seconds", 0))
    if jitter <= 0:
        return max(0.0, base)
    return max(0.0, base + random.uniform(-jitter, jitter))


async def run_loop(client: TelegramClient, config: dict[str, Any], once: bool) -> None:
    stop_event = asyncio.Event()

    loop = asyncio.get_running_loop()
    for signame in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(signame, stop_event.set)
        except NotImplementedError:
            # На некоторых платформах add_signal_handler может не поддерживаться.
            pass

    round_idx = 0
    while not stop_event.is_set():
        round_idx += 1
        logging.info("=== Проход #%s ===", round_idx)
        sent, total = await send_round(client, config)
        logging.info("Итог прохода: %s/%s успешных отправок", sent, total)

        if once:
            break

        sleep_cycle = build_cycle_delay(config["send"])
        logging.info("Следующий проход через %.1f секунд", sleep_cycle)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=sleep_cycle)
        except TimeoutError:
            pass


async def async_main() -> int:
    args = parse_args()
    config_path = Path(args.config)

    if args.init:
        if config_path.exists() and not prompt_bool(
            f"{config_path.name} уже существует. Перезаписать", default=False
        ):
            config = load_config(config_path)
        else:
            config = build_config_interactively(config_path)
    elif config_path.exists():
        config = load_config(config_path)
    else:
        if not sys.stdin.isatty():
            raise FileNotFoundError(
                f"Не найден конфиг: {config_path}. Для первого запуска нужен интерактивный режим."
            )
        config = build_config_interactively(config_path)

    log_level_raw = str(config.get("log_level", "INFO")).upper()
    log_level = getattr(logging, log_level_raw, logging.INFO)
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    api_id = int(config["api_id"])
    api_hash = str(config["api_hash"])
    session_name = str(config["session_name"])

    client = TelegramClient(session_name, api_id, api_hash)

    async with client:
        if args.list_dialogs:
            await list_dialogs(client)
            return 0

        await run_loop(client, config, once=args.once)
        return 0


def main() -> int:
    try:
        return asyncio.run(async_main())
    except KeyboardInterrupt:
        return 130
    except Exception as err:  # noqa: BLE001
        print(f"Ошибка: {err}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
