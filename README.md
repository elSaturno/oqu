# Opiq → oqulyqtar Uploader

Скрипт конвертирует HTML-параграфы из книги Opiq в формат Lexical-редактора
и загружает их на портал oqulyqtar через API.

---

## Установка

```bash
pip install requests beautifulsoup4
```

---

## Настройка (ОБЯЗАТЕЛЬНО перед первым запуском)

Открой `uploader.py`, найди блок `CONFIG` в начале файла и заполни:

```python
CONFIG = {
    "jwt_refresh": "ВСТАВЬ_СЮДА",  # ← главное
    ...
}
```

### Как получить jwt_refresh:
1. Открой портал oqulyqtar в браузере, залогинься
2. F12 → Application → Local Storage → https://oqulyqtar-workspace.kz
3. Скопируй значение ключа `jwt_refresh`
4. Вставь в CONFIG

**Токен живёт несколько дней.** Когда истечёт — повтори шаги 1-4.

---

## Структура файлов

```
твоя_папка/
├── 4.html          ← HTML-параграф
├── Media/          ← картинки и видео рядом с HTML
│   ├── 86923a85-2fa7-46df-8f37-5670f94b5bab_xl.jpg
│   ├── 037318338-7053-46b1-b627-c7dc729d0db1_xl.jpg
│   └── ...
├── 5.html
├── Media/          ← если папка одна на все файлы — тоже сработает
└── ...
```

Папка `Media/` должна лежать **рядом с HTML-файлом** (или в той же директории).

---

## Запуск

### Один файл (с проверкой перед отправкой):
```bash
python uploader.py --html 4.html --dry-run
```

### Один файл (боевой запуск):
```bash
python uploader.py --html 4.html
```

### Вся папка сразу:
```bash
python uploader.py --dir ./html_files/
```

### Вся папка, только проверка:
```bash
python uploader.py --dir ./html_files/ --dry-run
```

---

## Что делает скрипт

1. Читает список параграфов книги 2584 через API
2. Извлекает заголовок из `<title>` HTML-файла
3. Матчит заголовок с параграфом в книге по названию
4. Загружает картинки/видео из папки `Media/` через `/media/save-file`
5. Конвертирует HTML → Lexical JSON (формат редактора)
6. Заменяет локальные UUID картинок на серверные file_id
7. Отправляет `PUT /library/edit-paragraph-content`
8. Сохраняет debug-файл `4.lexical.json` для проверки

---

## Что конвертируется автоматически

| HTML-элемент                | Lexical-узел                |
|----------------------------|-----------------------------|
| `<h1 class="chapterTitle">` | heading h1 в section.proz  |
| `kit-*-key_p`              | block.key_p (Ключевые понятия) |
| `kit-*-bugin_s`            | block.bugin_s (На этом уроке) |
| `<h2 class="sectionTitle">` | heading h2                 |
| `kit-*-ristext`            | block.fontext с картинкой   |
| `kit-*-surah_t`            | block.surah_t (вопросы)    |
| `kit-*-fontext`            | block.fontext (сайдбар)    |
| `kit-*-video_r`            | block.video_r с видео      |
| `<math>` (MathML)          | equation-узел (placeholder) |
| `<b>`, `<i>`, `<sub>`, `<sup>` | format битмаска         |
| `.definition.tooltip`      | glossary-узел с definition  |
| `exercise composite`       | task-узел с taskID          |
| `kit-*-eksper/obyas/issled/analyz/tvor` | соответствующие task-блоки |
| `kit-*-aa/bb/cc`           | task-блоки уровней А/В/С   |

---

## Логи

Все действия пишутся в `uploader.log` и в консоль.

---

## Ограничения

- **Формулы MathML** → конвертируются в `equation`-узел с placeholder-комментарием.
  Портал хранит LaTeX. Если в исходном параграфе 8285 уже были LaTeX-формулы
  (не MathML) — они перенесутся корректно. Для MathML потребуется ручная правка
  или дополнительный MathML→LaTeX конвертер (pandoc).

- **Задания** (`exercise composite`) переносятся как `task`-узлы по `data-key` ID.
  Сами задания (вопросы, варианты, ключи) живут в отдельной системе заданий портала
  и должны быть созданы там отдельно.

- **Параграфы с `is_locked: true`** пропускаются автоматически.
