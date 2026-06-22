"""
Загрузчик контента параграфов на портал oqulyqtar.
Запускается вручную или через планировщик.

Использование:
    python uploader.py --html 4.html
    python uploader.py --dir ./html_files/   # обработать всю папку
    python uploader.py --html 4.html --dry-run  # только показать что будет
"""

import os
import sys
import json
import time
import argparse
import logging
import re
import uuid
from pathlib import Path

import requests
from bs4 import BeautifulSoup

# Импорт нашего конвертера
sys.path.insert(0, str(Path(__file__).parent))
from converter import convert_html_to_lexical, set_formula_api_key, set_task_creator
from task_builder import build_task_payload, get_task_type, set_task_api_key

# ──────────────────────────────────────────────
# Конфигурация — заполни перед запуском
# ──────────────────────────────────────────────

CONFIG = {
    # JWT refresh token из localStorage браузера (jwt_refresh)
    # Обновляй когда сессия истечёт
    "jwt_refresh": "ВСТАВЬ_jwt_refresh_ИЗ_LOCALSTORAGE",

    # ВРЕМЕННЫЙ обходной путь: вставь сюда готовый access-токен прямо из браузера.
    # F12 → Network → любой запрос к api → Headers → Authorization: Bearer XXXX
    # Скопируй часть ПОСЛЕ слова "Bearer " (без него).
    # Живёт ~5 мин, для теста/одного прогона хватит. Если пусто — берётся через editor-auth.
    "access_token_manual": "",

    # Твой email (логин на портале) — нужен для editor-auth
    "username": "diasamangaliev7@gmail.com",

    # Anthropic API-ключ для конвертации формул (sk-ant-...).
    # Если пусто — формулы конвертируются локальным парсером (хуже качество).
    "formula_api_key": "",

    # API
    "api_base": "https://api.oqulyqtar-workspace.kz",

    # Эндпоинт обновления токена (свой у портала, НЕ Keycloak)
    "auth_url": "https://api.oqulyqtar-workspace.kz/public/editor-auth",

    # ID книги (Физика 10 кл ЕМН)
    "book_id": 2584,

    # Задержка между параграфами (сек) чтобы не нагружать API
    "delay_between": 2,
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler("uploader.log", encoding="utf-8"),
        logging.StreamHandler(sys.stdout)
    ]
)
log = logging.getLogger(__name__)


# ──────────────────────────────────────────────
# Авторизация
# ──────────────────────────────────────────────

class Auth:
    def __init__(self):
        self._access_token = None
        self._expires_at = 0

    def get_token(self) -> str:
        """Возвращает действующий access token, обновляет если нужно."""
        # Приоритет: ручной токен из браузера (для отладки/разового прогона)
        manual = CONFIG.get("access_token_manual", "").strip()
        if manual:
            return manual
        if self._access_token and time.time() < self._expires_at - 30:
            return self._access_token
        return self._refresh()

    def _refresh(self) -> str:
        log.info("Обновляем access token через editor-auth...")
        resp = requests.post(CONFIG["auth_url"], json={
            "username": CONFIG["username"],
            "grant_type": "refresh_token",
            "refresh_token": CONFIG["jwt_refresh"],
        }, headers={
            "Content-Type": "application/json",
            "Origin": "https://oqulyqtar-workspace.kz",
            "Referer": "https://oqulyqtar-workspace.kz/",
        }, timeout=15)

        if resp.status_code != 200:
            log.error(f"editor-auth вернул {resp.status_code}: {resp.text[:300]}")
            resp.raise_for_status()

        data = resp.json()
        # Портал может вернуть access_token и (возможно) новый refresh_token
        self._access_token = (data.get("access_token")
                              or data.get("accessToken")
                              or data.get("token"))
        if not self._access_token:
            raise ValueError(f"editor-auth не вернул access_token. Ответ: {data}")

        # Если вернулся новый refresh — обновляем в памяти (на эту сессию)
        new_refresh = data.get("refresh_token") or data.get("refreshToken")
        if new_refresh:
            CONFIG["jwt_refresh"] = new_refresh

        expires = data.get("expires_in") or data.get("expiresIn") or 300
        self._expires_at = time.time() + expires
        log.info(f"Токен получен, действует ~{expires} сек")
        return self._access_token

    def headers(self, json_body=True) -> dict:
        """Полный набор заголовков как у браузера Chrome.
        json_body=False для multipart (не выставляем Content-Type)."""
        h = {
            "Authorization": f"Bearer {self.get_token()}",
            "Accept": "*/*",
            "Accept-Language": "ru,en-US;q=0.9,en;q=0.8",
            "Origin": "https://oqulyqtar-workspace.kz",
            "Referer": "https://oqulyqtar-workspace.kz/",
            "Sec-Ch-Ua": '"Chromium";v="148", "Google Chrome";v="148", "Not/A)Brand";v="99"',
            "Sec-Ch-Ua-Mobile": "?0",
            "Sec-Ch-Ua-Platform": '"Windows"',
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-site",
            "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) "
                          "Chrome/148.0.0.0 Safari/537.36"),
        }
        if json_body:
            h["Content-Type"] = "application/json"
        return h


auth = Auth()


# ──────────────────────────────────────────────
# API-функции
# ──────────────────────────────────────────────

def get_book_contents() -> list:
    """Возвращает список всех параграфов книги с их ID.
    Использует ТОЧНО ту же логику что рабочий diag.py — один GET-запрос."""
    bid = CONFIG["book_id"]
    base = CONFIG["api_base"]
    url = f"{base}/library/view-book-content?book_id={bid}"

    token = auth.get_token()
    log.info(f"  [DEBUG] токен длиной {len(token)}, конец ...{token[-12:]}")

    # Заголовки ровно как в diag.py
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "*/*",
        "Accept-Language": "ru,en-US;q=0.9,en;q=0.8",
        "Accept-Encoding": "gzip, deflate, br, zstd",
        "Origin": "https://oqulyqtar-workspace.kz",
        "Referer": "https://oqulyqtar-workspace.kz/",
        "Sec-Ch-Ua": '"Chromium";v="148", "Google Chrome";v="148", "Not/A)Brand";v="99"',
        "Sec-Ch-Ua-Mobile": "?0",
        "Sec-Ch-Ua-Platform": '"Windows"',
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-site",
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/148.0.0.0 Safari/537.36"),
    }

    resp = requests.get(url, headers=headers, timeout=15)
    log.info(f"  Статус: {resp.status_code}")
    if resp.status_code != 200:
        log.error(f"  Тело ответа: {resp.text[:300]}")
        raise RuntimeError(f"view-book-content вернул {resp.status_code}")

    data = resp.json()

    # Структура: {"book_id":..,"themes":[...]}
    themes = data.get("themes", [])

    paragraphs = []
    for theme in themes:
        for para in theme.get("paragraphs", []):
            pid = para.get("paragraph_id")
            if pid is None:
                continue
            paragraphs.append({
                "paragraph_id": pid,
                "paragraph_name": (para.get("paragraph_name") or "").strip(),
                "is_locked": para.get("is_locked", False),
                "locked_by": para.get("locked_by"),
                "theme": theme.get("theme_name", "")
            })
    return paragraphs


def upload_media(file_path: Path) -> str:
    """
    Загружает файл медиа на сервер.
    Возвращает file_id (UUID).
    """
    url = f"{CONFIG['api_base']}/media/save-file"
    headers = auth.headers(json_body=False)  # multipart сам выставит Content-Type

    with open(file_path, "rb") as f:
        files = {
            "file": (file_path.name, f, _mime(file_path)),
            "key_name": (None, ""),
            "publisher": (None, "common"),
        }
        resp = requests.post(url, headers=headers, files=files, timeout=30)

    resp.raise_for_status()
    data = resp.json()
    file_id = data.get("file_id") or data.get("id") or data.get("fileID")
    if not file_id:
        log.error(f"save-file не вернул file_id: {data}")
        raise ValueError(f"Нет file_id в ответе: {data}")
    log.info(f"  Загружен {file_path.name} → {file_id}")
    return file_id


def _mime(path: Path) -> str:
    ext = path.suffix.lower()
    return {
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
        ".png": "image/png", ".gif": "image/gif",
        ".mp4": "video/mp4", ".webm": "video/webm",
    }.get(ext, "application/octet-stream")


def lock_paragraph(paragraph_id: int) -> bool:
    """Захватывает блокировку параграфа для редактирования."""
    url = f"{CONFIG['api_base']}/library/change-paragraph-lock-state"
    resp = requests.post(url, headers=auth.headers(),
                         json={"paragraph_id": paragraph_id, "lock": True},
                         timeout=10)
    if resp.status_code == 200:
        return True
    log.warning(f"  Не удалось заблокировать {paragraph_id}: {resp.status_code}")
    return False


def unlock_paragraph(paragraph_id: int):
    """Снимает блокировку."""
    url = f"{CONFIG['api_base']}/library/change-paragraph-lock-state"
    requests.post(url, headers=auth.headers(),
                  json={"paragraph_id": paragraph_id, "lock": False},
                  timeout=10)


def save_paragraph(paragraph_id: int, lexical_root: dict, dry_run=False) -> bool:
    """Сохраняет Lexical-контент в параграф."""
    value_str = json.dumps(lexical_root, ensure_ascii=False)
    payload = {
        "paragraph_id": str(paragraph_id),
        "value": value_str
    }

    if dry_run:
        log.info(f"  [DRY-RUN] Отправили бы PUT /library/edit-paragraph-content")
        log.info(f"  paragraph_id={paragraph_id}, value_len={len(value_str)}")
        return True

    url = f"{CONFIG['api_base']}/library/edit-paragraph-content"
    resp = requests.put(url, headers=auth.headers(),
                        json=payload, timeout=30)

    if resp.status_code == 200:
        log.info(f"  ✓ Сохранён параграф {paragraph_id}")
        return True
    else:
        log.error(f"  ✗ Ошибка сохранения {paragraph_id}: {resp.status_code} {resp.text[:200]}")
        return False



# ──────────────────────────────────────────────
# Создание заданий на портале
# ──────────────────────────────────────────────

_task_cache = {}  # data-key из HTML → task_id на сервере (чтобы не плодить дубли)
_task_stats = {"created": 0, "skipped": 0, "failed": 0, "unsupported": 0}


def create_task_on_server(composite, dry_run=False, media_uploader=None):
    """
    Принимает HTML-элемент задания, создаёт его на портале.
    Возвращает task_id (строка) или список task_id (для radio с N вопросами).
    Используется как коллбэк в converter.
    """
    html_key = composite.get("data-key", "")
    if html_key and html_key in _task_cache:
        return _task_cache[html_key]

    ttype = get_task_type(composite)
    payloads = build_task_payload(composite, media_uploader=media_uploader)

    if not payloads:
        log.warning(f"    ⚠ Задание типа '{ttype}' не поддержано — оставляю пустым")
        _task_stats["unsupported"] += 1
        return None

    task_ids = []
    url = f"{CONFIG['api_base']}/library/add-task-to-bank"

    for payload in payloads:
        if not payload:
            continue
        if dry_run:
            fake = f"DRYRUN-{uuid.uuid4().hex[:8]}"
            log.info(f"    [DRY-RUN] создал бы задание '{ttype}'")
            task_ids.append(fake)
            _task_stats["created"] += 1
            continue
        try:
            resp = requests.post(url, headers=auth.headers(), json=payload, timeout=30)
            if resp.status_code == 200:
                data = resp.json()
                task_id = data.get("task_id")
                if task_id:
                    log.info(f"    ✓ Задание ({ttype}) → {task_id[:8]}...")
                    task_ids.append(task_id)
                    _task_stats["created"] += 1
                    continue
            log.error(f"    ✗ Ошибка: {resp.status_code} {resp.text[:100]}")
            _task_stats["failed"] += 1
        except Exception as e:
            log.error(f"    ✗ Исключение: {e}")
            _task_stats["failed"] += 1

    if not task_ids:
        return None

    result = task_ids[0] if len(task_ids) == 1 else task_ids
    if html_key:
        _task_cache[html_key] = result
    return result


# ──────────────────────────────────────────────
# Сопоставление HTML-файл ↔ параграф
# ──────────────────────────────────────────────

def get_title_from_html(html_path: Path) -> str:
    """Извлекает заголовок из HTML-файла."""
    try:
        content = html_path.read_text(encoding="utf-8", errors="ignore")
        soup = BeautifulSoup(content, "html.parser")

        # Из <title>
        title_el = soup.find("title")
        if title_el:
            return title_el.get_text(strip=True).replace("\n", " ").strip()

        # Из h1.chapterTitle
        h1 = soup.find("h1", class_="chapterTitle")
        if h1:
            return h1.get_text(strip=True).replace("\n", " ").strip()
    except Exception as e:
        log.warning(f"Не смог прочитать заголовок из {html_path}: {e}")
    return ""


def match_paragraph(html_title: str, paragraphs: list) -> dict | None:
    """
    Матчит заголовок HTML с параграфом по названию.
    Нормализует пробелы и регистр.
    """
    def norm(s):
        return re.sub(r"\s+", " ", s).strip().lower()

    html_norm = norm(html_title)

    for p in paragraphs:
        if norm(p["paragraph_name"]) == html_norm:
            return p

    # Нечёткий матч: HTML-заголовок содержится в названии или наоборот
    for p in paragraphs:
        p_norm = norm(p["paragraph_name"])
        if html_norm in p_norm or p_norm in html_norm:
            return p

    return None


# ──────────────────────────────────────────────
# Обработка медиафайлов
# ──────────────────────────────────────────────

def extract_uuids_from_html(html_content: str) -> set:
    """Достаёт UUID реальных медиафайлов (картинки/видео). CSS игнорируется."""
    uuids = set()
    UUID_RE = r"Media/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"
    for m in re.finditer(UUID_RE, html_content, re.I):
        start = m.start()
        # берём ~10 символов после UUID чтобы проверить расширение
        tail = html_content[m.end():m.end()+10].lower()
        if tail.startswith(".css"):
            continue
        uuids.add(m.group(1).lower())
    return uuids


def upload_media_files(html_path: Path, html_content: str, dry_run: bool = False) -> dict:
    """
    Загружает ТОЛЬКО те медиафайлы из папки Media/, которые реально
    упомянуты в этом HTML. Возвращает: локальный_UUID → серверный_file_id.
    """
    media_map = {}
    media_dir = html_path.parent / "Media"

    if not media_dir.exists():
        log.info(f"  Папка Media/ не найдена рядом с {html_path.name}, пропускаем медиа")
        return media_map

    # Какие UUID реально нужны для ЭТОГО параграфа
    needed = extract_uuids_from_html(html_content)
    log.info(f"  В HTML упомянуто {len(needed)} медиафайлов")

    if not needed:
        return media_map

    # Строим индекс: какой файл в папке соответствует какому UUID
    files_by_uuid = {}
    for f in media_dir.iterdir():
        m = re.match(
            r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
            f.name, re.I
        )
        if m and f.suffix.lower() in (".jpg", ".jpeg", ".png", ".gif", ".mp4", ".webm"):
            files_by_uuid[m.group(1).lower()] = f

    # Грузим только нужные
    uploaded = 0
    missing = 0
    for local_uuid in needed:
        f = files_by_uuid.get(local_uuid)
        if not f:
            log.warning(f"    ⚠ Файл для UUID {local_uuid[:8]}... не найден в папке Media/")
            missing += 1
            continue

        if dry_run:
            log.info(f"    [DRY-RUN] загрузил бы {f.name}")
            media_map[local_uuid] = f"DRYRUN-{local_uuid}"
            uploaded += 1
        else:
            try:
                server_file_id = upload_media(f)
                media_map[local_uuid] = server_file_id
                uploaded += 1
            except Exception as e:
                log.error(f"    Ошибка загрузки {f.name}: {e}")

    log.info(f"  Медиа: {uploaded} загружено" + (f", {missing} не найдено" if missing else ""))
    return media_map



def patch_file_ids(lexical_root: dict, media_map: dict) -> dict:
    """
    Обходит Lexical-дерево и заменяет локальные UUID на серверные file_id.
    """
    if not media_map:
        return lexical_root

    text = json.dumps(lexical_root, ensure_ascii=False)
    for local_id, server_id in media_map.items():
        text = text.replace(local_id, server_id)
    return json.loads(text)


# ──────────────────────────────────────────────
# Основная функция обработки одного файла
# ──────────────────────────────────────────────

def process_file(html_path: Path, paragraphs: list, dry_run=False, force_paragraph_id=None) -> bool:
    log.info(f"\n{'='*60}")
    log.info(f"Обрабатываем: {html_path.name}")

    # 1. Читаем HTML
    try:
        html_content = html_path.read_text(encoding="utf-8", errors="ignore")
    except Exception as e:
        log.error(f"Не могу прочитать файл: {e}")
        return False

    # 2. Определяем параграф
    title = get_title_from_html(html_path)
    log.info(f"  Заголовок HTML: {title[:80]}")

    if force_paragraph_id:
        # Принудительно — ищем параграф по ID
        para = next((p for p in paragraphs if p["paragraph_id"] == force_paragraph_id), None)
        if not para:
            log.error(f"  ⚠ Параграф {force_paragraph_id} не найден в книге")
            return False
        log.info(f"  🔧 FORCE: заливаем в параграф {force_paragraph_id} (игнорируем матч по названию)")
    else:
        para = match_paragraph(title, paragraphs)
        if not para:
            log.warning(f"  ⚠ Не найден параграф для '{title[:60]}' — пропускаем")
            return False

    log.info(f"  → Параграф {para['paragraph_id']}: {para['paragraph_name'][:60]}")
    log.info(f"  Тема: {para['theme']}")

    # 3. Проверяем блокировку
    if para["is_locked"] and para["locked_by"]:
        log.warning(f"  ⚠ Параграф заблокирован пользователем {para['locked_by']} — пропускаем")
        return False

    # 4. Загружаем медиафайлы (только те что упомянуты в этом HTML)
    media_map = upload_media_files(html_path, html_content, dry_run=dry_run)

    # 5. Устанавливаем коллбэк создания заданий ДО конвертации
    def _media_uploader(local_uuid):
        return media_map.get(local_uuid.lower())

    set_task_creator(lambda comp: create_task_on_server(
        comp, dry_run=dry_run, media_uploader=_media_uploader))

    # 6. Конвертируем HTML → Lexical (коллбэк вызывается здесь при встрече заданий)
    try:
        lexical_root = convert_html_to_lexical(html_content)
    except Exception as e:
        log.error(f"  Ошибка конвертации: {e}", exc_info=True)
        return False

    # 7. Подставляем серверные file_id
    if media_map:
        lexical_root = patch_file_ids(lexical_root, media_map)

    # 8. Захватываем блокировку
    if not dry_run:
        lock_paragraph(para["paragraph_id"])

    # 9. Сохраняем
    success = save_paragraph(para["paragraph_id"], lexical_root, dry_run=dry_run)

    # 10. Снимаем блокировку
    if not dry_run:
        unlock_paragraph(para["paragraph_id"])

    # 11. Сохраняем debug-файл для проверки
    debug_path = html_path.with_suffix(".lexical.json")
    debug_path.write_text(
        json.dumps(lexical_root, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )
    log.info(f"  Debug JSON: {debug_path}")

    return success


# ──────────────────────────────────────────────
# CLI
# ──────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Загружает HTML-параграфы из книги Opiq на портал oqulyqtar"
    )
    parser.add_argument("--html", type=Path, help="Один HTML-файл")
    parser.add_argument("--dir", type=Path, help="Папка с HTML-файлами")
    parser.add_argument("--dry-run", action="store_true",
                        help="Не отправлять данные, только показать что будет")
    parser.add_argument("--force-paragraph", type=int, default=None,
                        help="Залить в КОНКРЕТНЫЙ paragraph_id, игнорируя матч по названию (для теста)")
    args = parser.parse_args()

    if not args.html and not args.dir:
        parser.print_help()
        sys.exit(1)

    # Устанавливаем ключ API для конвертации формул
    if CONFIG.get("formula_api_key"):
        set_formula_api_key(CONFIG["formula_api_key"])
        set_task_api_key(CONFIG["formula_api_key"])
        log.info("Формулы: используется Claude API")
    else:
        log.info("Формулы: локальный парсер (для лучшего качества добавь formula_api_key)")


    # Получаем список параграфов книги
    log.info(f"Получаем оглавление книги {CONFIG['book_id']}...")
    try:
        paragraphs = get_book_contents()
        log.info(f"Найдено {len(paragraphs)} параграфов")
    except Exception as e:
        log.error(f"Не могу получить оглавление: {e}")
        sys.exit(1)

    # Собираем файлы для обработки
    if args.html:
        files = [args.html]
    else:
        files = sorted(args.dir.glob("*.html"))
        log.info(f"Найдено {len(files)} HTML-файлов в {args.dir}")

    # Обрабатываем
    ok = 0
    fail = 0
    skip = 0

    for html_path in files:
        if not html_path.exists():
            log.error(f"Файл не найден: {html_path}")
            fail += 1
            continue

        result = process_file(html_path, paragraphs, dry_run=args.dry_run, force_paragraph_id=args.force_paragraph)
        if result is True:
            ok += 1
        elif result is False:
            # Проверяем — пропуск или ошибка
            title = get_title_from_html(html_path)
            para = match_paragraph(title, paragraphs)
            if not para:
                skip += 1
            else:
                fail += 1

        if len(files) > 1:
            time.sleep(CONFIG["delay_between"])

    log.info(f"\n{'='*60}")
    log.info(f"Итого: ✓ {ok} сохранено | ✗ {fail} ошибок | ⊘ {skip} пропущено")


if __name__ == "__main__":
    main()
