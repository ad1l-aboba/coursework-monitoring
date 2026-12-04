"""Подтвердить личный чат и передать токен в Secret стенда."""

import base64
import getpass
import json
import re
import secrets
import subprocess
import warnings
from urllib.error import HTTPError, URLError
from urllib.request import urlopen


KUBECTL = ["kubectl", "--context", "kind-lab6", "-n", "monitoring"]


def telegram_request(token, method):
    try:
        with urlopen(f"https://api.telegram.org/bot{token}/{method}", timeout=15) as response:
            return json.load(response)["result"]
    except HTTPError as error:
        if error.code == 401:
            raise SystemExit("Telegram отклонил токен. Проверьте актуальный токен в BotFather.") from None
        if error.code == 409:
            raise SystemExit("Получение сообщений занято другим приложением или вебхуком этого бота.") from None
        raise SystemExit(f"Telegram вернул ошибку HTTP {error.code}.") from None
    except (URLError, OSError, ValueError, KeyError):
        raise SystemExit("Не удалось получить ответ Telegram. Проверьте подключение.") from None


def main():
    warnings.simplefilter("error", getpass.GetPassWarning)
    try:
        token = getpass.getpass("Новый токен BotFather (ввод скрыт): ").strip()
    except (getpass.GetPassWarning, EOFError):
        raise SystemExit("Запустите скрипт в интерактивном терминале Ubuntu.") from None
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
        raise SystemExit("Неверный формат токена.")

    username = telegram_request(token, "getMe")["username"]
    code = f"coursework-{secrets.token_hex(6)}"
    print(f"Отправьте как обычное сообщение в личный чат https://t.me/{username}: {code}")
    input("После отправки нажмите Enter здесь. ")
    print("Жду сообщение от Telegram (до 30 секунд)…")
    offset = 0
    for _ in range(3):
        updates = telegram_request(token, f"getUpdates?timeout=10&offset={offset}")
        chat_ids = {
            message["chat"]["id"]
            for update in updates
            if (message := update.get("message"))
            and message["chat"]["type"] == "private"
            and message.get("text") == code
        }
        if chat_ids:
            break
        if updates:
            offset = max(update["update_id"] for update in updates) + 1
    if len(chat_ids) != 1:
        raise SystemExit(f"Код не найден в личном чате @{username}. Проверьте, что сообщение отправлено целиком.")

    # Передаём Secret через stdin: токен не попадает в аргументы или файлы проекта.
    secret = {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": {"name": "coursework-telegram", "namespace": "monitoring"},
        "type": "Opaque",
        "data": {"token": base64.b64encode(token.encode()).decode("ascii")},
    }
    command = [*KUBECTL, "apply", "--server-side", "-f", "-"]
    for options in (["--dry-run=server"], []):
        result = subprocess.run(
            command + options, input=json.dumps(secret), text=True, capture_output=True
        )
        if result.returncode:
            raise SystemExit("Secret не сохранён. Проверьте доступ к kind-lab6 и namespace monitoring.")
    print(f"Secret сохранён. Идентификатор личного чата: {chat_ids.pop()}")


if __name__ == "__main__":
    main()
