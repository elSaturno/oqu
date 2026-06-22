"""
build_css_from_file.py — автоматическая настройка converter.py из CSS файла книги.

Запуск:
    python build_css_from_file.py --css Media/1562a39b-....css --token "eyJ..."

Что делает:
1. Читает CSS файл книги (из папки Media/)
2. Парсит все .kit-PREFIX-SUFFIX правила
3. Загружает иконки (UUID.png из CSS) на сервер → получает публичные URL
4. Строит CSS словарь с реальными URL иконок
5. Обновляет converter.py — заменяет весь блок CSS = {...}
6. Обновляет ALIASES (ristext, ristexttt и т.д.)

После этого converter.py работает с любой книгой без cssPresetId.
Стили передаются через style-node прямо в параграф.
"""

import sys
import re
import json
import argparse
import requests
from pathlib import Path
from collections import defaultdict

API_BASE = "https://api.oqulyqtar-workspace.kz"
SCRIPT_DIR = Path(__file__).parent

# Суффиксы которые НЕ являются стилевыми блоками контента
SKIP_SUFFIXES = {
    'yl', 'scope', 'tabelile', 'top', 'jooned',
    'pealkiri', 'peitu', 'peitut',
}

# Суффиксы которые дублируют другие (алиасы)
ALIAS_SUFFIXES = {
    'ristext': 'fontext',
    'ristexttt': 'fontext',
    'ristextt': 'fontext',
    'tapsyrma_m': 'fontext',
}

# Суффиксы без контентного смысла (секции-фоны)
SECTION_SUFFIXES = {'tvorm', 'resh', 's1', 's2', 's3', 's4', 's5'}


def upload_icon(uuid_str: str, media_dir: Path, token: str) -> str | None:
    """Загружает иконку UUID.png на сервер, возвращает публичный URL."""
    # Ищем файл в папке Media/
    candidates = list(media_dir.glob(f"{uuid_str}*.png")) + \
                 list(media_dir.glob(f"{uuid_str}*.jpg"))
    if not candidates:
        print(f"    ⚠ Иконка {uuid_str[:8]}... не найдена в {media_dir}")
        return None

    icon_path = candidates[0]
    url = f"{API_BASE}/media/save-file"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "*/*",
        "Origin": "https://oqulyqtar-workspace.kz",
        "Referer": "https://oqulyqtar-workspace.kz/",
    }
    with open(icon_path, "rb") as f:
        files = {
            "file": (icon_path.name, f, "image/png"),
            "key_name": (None, ""),
            "publisher": (None, "common"),
        }
        resp = requests.post(url, headers=headers, files=files, timeout=30)

    if resp.status_code != 200:
        print(f"    ✗ upload {icon_path.name}: {resp.status_code}")
        return None

    data = resp.json()
    file_id = data.get("file_id") or data.get("fileId") or data.get("id")
    if not file_id:
        print(f"    ✗ нет file_id в ответе: {data}")
        return None

    public_url = f"{API_BASE}/media/get-file?file_id={file_id}"
    print(f"    ✓ {icon_path.name[:30]} → {file_id[:8]}...")
    return public_url


def parse_css_file(css_path: Path, media_dir: Path, token: str) -> dict:
    """
    Парсит CSS файл книги.
    Возвращает: {suffix: css_text_with_real_urls}
    """
    raw = css_path.read_text(encoding="utf-8")

    # Определяем PREFIX (kit-8pDKS → 8pDKS)
    prefix_m = re.search(r'\.kit-(\w+)-\w+', raw)
    if not prefix_m:
        raise ValueError("Не найден PREFIX в CSS файле")
    prefix = prefix_m.group(1)
    print(f"  PREFIX книги: kit-{prefix}-*")

    # Находим все UUID иконок и загружаем их
    icon_uuids = re.findall(
        r"url\(['\"]?([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.png['\"]?\)",
        raw
    )
    icon_uuids = list(dict.fromkeys(icon_uuids))  # уникальные, сохраняя порядок
    icon_url_map = {}  # uuid → public_url

    if icon_uuids and token:
        print(f"\n  Загружаем {len(icon_uuids)} иконок...")
        for uuid_str in icon_uuids:
            pub_url = upload_icon(uuid_str, media_dir, token)
            if pub_url:
                icon_url_map[uuid_str] = pub_url
    elif icon_uuids:
        print(f"  ⚠ Токен не передан, иконки не загружаются ({len(icon_uuids)} шт.)")

    # Заменяем UUID.png → публичный URL в CSS тексте
    def replace_icon_url(m):
        uuid_str = m.group(1)
        if uuid_str in icon_url_map:
            return f"url('{icon_url_map[uuid_str]}')"
        return m.group(0)  # оставляем как есть если не загрузили

    css_with_urls = re.sub(
        r"url\(['\"]?([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.png['\"]?\)",
        replace_icon_url,
        raw
    )

    # Парсим правила по суффиксам
    suffix_blocks = defaultdict(list)
    for block in re.finditer(
        r'(\.kit-' + prefix + r'-([\w_]+)(?:[^{]*)?)\s*\{([^}]+)\}',
        css_with_urls
    ):
        full_sel, suffix, body = block.group(1), block.group(2), block.group(3)

        # Пропускаем технические суффиксы
        if any(suffix.startswith(skip) for skip in SKIP_SUFFIXES):
            continue
        if re.match(r'^[isk]\d+$', suffix):
            continue

        # Конвертируем селектор: .kit-8pDKS-key_p → .key_p
        clean_sel = re.sub(r'\.kit-\w+-([\w_]+)', r'.\1', full_sel).strip()
        body_clean = re.sub(r'\s+', ' ', body.strip())
        suffix_blocks[suffix].append(f"{clean_sel} {{{body_clean}}}")

    # Собираем итоговый CSS для каждого суффикса
    result = {}
    for suffix, blocks in suffix_blocks.items():
        result[suffix] = '\n'.join(blocks)

    return result, prefix


def build_css_dict_code(suffix_css: dict) -> str:
    """Генерирует Python код для блока CSS = {...} в converter.py"""
    lines = ["CSS = {"]
    for suffix, css_text in sorted(suffix_css.items()):
        # Экранируем кавычки в CSS
        css_escaped = css_text.replace('\\', '\\\\')
        lines.append(f'"{suffix}": (None, """{css_escaped}"""),')
    lines.append("}")
    return '\n'.join(lines)


def build_aliases_code(suffix_css: dict, extra_aliases: dict) -> str:
    """Генерирует код ALIASES = {...}"""
    aliases = dict(ALIAS_SUFFIXES)
    aliases.update(extra_aliases)
    # Убираем алиасы для суффиксов которых нет в CSS
    valid_aliases = {k: v for k, v in aliases.items()
                     if v in suffix_css and k not in suffix_css}
    lines = ["ALIASES = {"]
    for k, v in sorted(valid_aliases.items()):
        lines.append(f'    "{k}": "{v}",')
    lines.append("}")
    return '\n'.join(lines)


def update_converter(converter_path: Path, new_css_code: str, new_aliases_code: str):
    """Заменяет блоки CSS = {...} и ALIASES = {...} в converter.py"""
    text = converter_path.read_text(encoding="utf-8")

    # Заменяем CSS = { ... }
    css_pattern = re.compile(r'^CSS\s*=\s*\{.*?^\}', re.MULTILINE | re.DOTALL)
    if css_pattern.search(text):
        text = css_pattern.sub(new_css_code, text)
        print("  ✓ CSS = {...} заменён")
    else:
        print("  ✗ CSS = {...} не найден в converter.py")
        return False

    # Заменяем ALIASES = { ... }
    aliases_pattern = re.compile(r'^ALIASES\s*=\s*\{.*?^\}', re.MULTILINE | re.DOTALL)
    if aliases_pattern.search(text):
        text = aliases_pattern.sub(new_aliases_code, text)
        print("  ✓ ALIASES = {...} заменён")

    # Убираем хардкоженные cssPresetId из parse_header
    # (теперь работаем через style-node)
    for old_id, key in [(1281, "key_p"), (1260, "bugin_s"), (1280, "proz")]:
        text = text.replace(f", css_preset_id={old_id},", ", css_preset_id=None,")
        text = text.replace(f"css_preset_id={old_id})", "css_preset_id=None)")

    converter_path.write_text(text, encoding="utf-8")
    return True


def main():
    parser = argparse.ArgumentParser(
        description="Сборка CSS словаря converter.py из файла книги Opiq"
    )
    parser.add_argument("--css", type=Path, required=True,
                        help="Путь к CSS файлу (Media/UUID.css)")
    parser.add_argument("--token", default="",
                        help="Bearer-токен для загрузки иконок (опционально)")
    parser.add_argument("--converter", type=Path,
                        default=SCRIPT_DIR / "converter.py",
                        help="Путь к converter.py")
    parser.add_argument("--dry-run", action="store_true",
                        help="Только показать что будет, не записывать")
    args = parser.parse_args()

    css_path = args.css
    media_dir = css_path.parent  # иконки лежат рядом с CSS
    converter_path = args.converter

    print(f"=== Сборка CSS из {css_path.name} ===\n")

    if not css_path.exists():
        print(f"✗ CSS файл не найден: {css_path}")
        sys.exit(1)

    # 1. Парсим CSS
    print("Парсим CSS...")
    suffix_css, prefix = parse_css_file(css_path, media_dir, args.token)
    print(f"\nНайдено суффиксов: {len(suffix_css)}")
    for s in sorted(suffix_css):
        print(f"  .{s}")

    # 2. Генерируем код
    css_code = build_css_dict_code(suffix_css)
    aliases_code = build_aliases_code(suffix_css, {})

    if args.dry_run:
        print(f"\n--- CSS dict (preview) ---")
        print(css_code[:500] + "...")
        print(f"\n--- ALIASES ---")
        print(aliases_code)
        print("\n[dry-run] Файлы не изменены")
        return

    # 3. Обновляем converter.py
    print(f"\nОбновляем {converter_path}...")
    ok = update_converter(converter_path, css_code, aliases_code)

    if ok:
        print(f"\n✓ Готово! converter.py настроен под книгу с PREFIX kit-{prefix}-*")
        print("  cssPresetId не нужны — стили передаются через style-node")
        print("  Иконки загружены на сервер с реальными URL")
    else:
        print("\n✗ Ошибка обновления")


if __name__ == "__main__":
    main()
