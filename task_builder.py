import uuid as uuid_mod
"""
Создание заданий на портале oqulyqtar из HTML-разметки.
Поддерживает типы:
  - custom/gap → insert_text (вписать ответ)
  - connectPairs → match_pairs (сопоставление)
Парсит вопрос, варианты и ПРАВИЛЬНЫЕ ОТВЕТЫ из data-correct-answers.
"""

import re
import json
import time
import random
import string
import html as html_module
from bs4 import BeautifulSoup

from mathml2latex import mathml_to_latex
try:
    from formula_api import mathml_to_latex_api
    HAS_API = True
except ImportError:
    HAS_API = False

_API_KEY = None
def set_task_api_key(key):
    global _API_KEY
    _API_KEY = key


def _latex_of_math(math_el):
    """MathML-элемент → LaTeX (API или локально)."""
    s = str(math_el)
    latex = None
    if HAS_API and _API_KEY:
        latex = mathml_to_latex_api(s, api_key=_API_KEY)
    if not latex:
        latex = mathml_to_latex(s)
    return latex or ""


def _rand_id(prefix):
    ts = int(time.time() * 1000)
    suf = "".join(random.choices(string.ascii_lowercase + string.digits, k=9))
    return f"{prefix}_{ts}_{suf}"


def _clean(text):
    """Декодирует html-сущности и чистит пробелы."""
    if not text:
        return ""
    text = html_module.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


# ──────────────────────────────────────────────
# Парсинг текста <li> или <p> с возможной формулой
# ──────────────────────────────────────────────

def _parse_cell_content(el):
    """
    Возвращает список text-частей для поля задания.
    Формулы → {"text": latex, "formula": true}, текст → {"text": "..."}.
    """
    parts = []
    math = el.find("math")
    if math:
        latex = _latex_of_math(math)
        if latex:
            parts.append({"text": latex + "\\;", "formula": True})
            parts.append({"text": " \n"})
            return parts
    # обычный текст
    txt = _clean(el.get_text())
    parts.append({"text": txt + "\n"})
    return parts


# ──────────────────────────────────────────────
# Тип 1: connectPairs → match_pairs
# ──────────────────────────────────────────────

def build_match_pairs(composite, title="Задание"):
    """
    Парсит connectPairs и собирает payload для add-task-to-bank.
    """
    cp = composite.find(class_=re.compile(r"exercise\s+connectPairs"))
    if not cp:
        return None

    drag_ul = cp.find("ul", class_="drag")
    drop_ul = cp.find("ul", class_="drop")
    if not drag_ul or not drop_ul:
        return None

    drag_items = drag_ul.find_all("li", recursive=False)
    drop_items = drop_ul.find_all("li", recursive=False)

    # карта HTML-ключей: drag_key → drop_key (из data-correct-answers)
    raw = composite.get("data-correct-answers", "{}")
    raw = html_module.unescape(raw)
    try:
        correct_map = json.loads(raw)
    except Exception:
        correct_map = {}
    # correct_map = {cp_key: {drag_key: drop_key}}
    pair_map = {}
    for cp_key, mapping in correct_map.items():
        pair_map.update(mapping)

    # индексируем drop по data-key
    drop_by_key = {li.get("data-key"): li for li in drop_items}

    pairs = []
    correct_answers = {}

    for drag_li in drag_items:
        drag_key = drag_li.get("data-key")
        drop_key = pair_map.get(drag_key)
        drop_li = drop_by_key.get(drop_key)
        if not drop_li:
            continue

        new_pair_id = _rand_id("pair")
        left_id = "left_" + new_pair_id
        right_id = "right_" + new_pair_id

        # left = формула (drop обычно формула), right = текст (drag — термин)
        # В match_pairs: left показывает формулу, right — термин
        left_parts = _parse_cell_content(drop_li)   # формула
        right_parts = _parse_cell_content(drag_li)  # термин

        pairs.append({
            "id": new_pair_id,
            "left": {"id": left_id, "text": left_parts},
            "right": {"id": right_id, "text": right_parts},
        })
        correct_answers[left_id] = right_id

    if not pairs:
        return None

    title_txt = title + "\n"
    description = _clean(composite.get("data-description", "")) or "Найдите соответствие."

    return {
        "title": [{"text": title_txt}],
        "type": "match_pairs",
        "task_value": {
            "title": [{"text": title_txt}],
            "tasks": [{
                "pairs": pairs,
                "question": "",
                "description": {"text": [{"text": description + "\n"}]}
            }]
        },
        "correct_answer": {"correct_answers": [correct_answers]},
        "is_auto_checked": True,
        "is_archived": False,
        "is_published": True,
        "version": "1.0"
    }


# ──────────────────────────────────────────────
# Тип 2: custom/gap → insert_text
# ──────────────────────────────────────────────

def _parse_gap_block(custom_el, correct_map):
    """
    Разбирает один div.exercise.custom → block для insert_text task.
    Возвращает (block_dict, has_real_answer).

    Поддерживает:
    - нет gap: пустое поле, correct_answer=[""], size=["L"]
    - один gap: до_gap + после_gap, correct_answer=[val], size=["S"]
    - несколько gap: несколько пар, correct_answer=[v1,v2,...], size=["S","S",...]
    """
    # Собираем правильные ответы для этого custom из correct_map
    ck = custom_el.get("data-key", "")
    gap_answers = correct_map.get(ck, {})  # {gap_key: "val"}

    # Ищем <p> с gap-ами (поле ответа)
    answer_p = custom_el.find("p")
    gaps = custom_el.find_all(class_="gap") if answer_p is None else answer_p.find_all(class_="gap")

    if not gaps:
        # Нет gap — свободный ответ большого размера
        # Текст из <p> если есть
        p_text = _clean(answer_p.get_text()) if answer_p else ""
        # Строим пустой блок с двумя пустыми частями (как в браузере "Объясните")
        block = {
            "type": "text",
            "text": [{"parts": [{"text": ""}]}, {"parts": [{"text": ""}]}],
            "correct_answer": [""],
            "correct_answers_size": ["L"]
        }
        return block, False

    # Есть gap-и — разбираем <p> на сегменты вокруг gap-ов
    text_parts = []
    correct_answers = []
    correct_sizes = []

    source = answer_p if answer_p else custom_el
    # Обходим всех потомков первого уровня source
    children = list(source.children)
    buf = ""  # накапливаем текст до/между/после gap-ов

    for node in children:
        from bs4 import NavigableString, Tag
        if isinstance(node, NavigableString):
            buf += str(node)
        elif isinstance(node, Tag):
            cls = node.get("class", [])
            if "gap" in cls:
                # Сохраняем накопленный текст как "до gap" часть
                text_parts.append({"parts": [{"text": _clean(buf)}]})
                buf = ""
                # Правильный ответ для этого gap
                gk = node.get("data-key", "")
                val = gap_answers.get(gk, "")
                correct_answers.append(val)
                correct_sizes.append("S")
            else:
                buf += node.get_text()

    # Остаток после последнего gap
    if buf.strip() or text_parts:
        text_parts.append({"parts": [{"text": _clean(buf)}]})

    # Если text_parts меньше expected: добавляем пустую часть после последнего gap
    # (браузер всегда делает N+1 частей для N gap-ов)
    while len(text_parts) < len(correct_answers) + 1:
        text_parts.append({"parts": [{"text": ""}]})

    has_real = any(v for v in correct_answers)
    block = {
        "type": "text",
        "text": text_parts,
        "correct_answer": correct_answers,
        "correct_answers_size": correct_sizes
    }
    return block, has_real


def build_insert_text(composite, title="A"):
    """
    Парсит custom/gap задание → payload insert_text.

    Поддерживает multi-task: один composite с N custom-блоками
    (паттерн "Объясните") или N <p>-вопросов в description перед custom
    (паттерн задач с gap-ами).

    Стратегия:
    1. Собираем все div.exercise.custom в composite.
    2. Для каждого custom определяем description = предшествующий <p> вопроса.
    3. Строим tasks: [{description, blocks}]
    """
    customs = composite.find_all(class_=re.compile(r"exercise\s+custom"))

    # Composite без custom но с <p> вопросами → insert_text со свободными ответами
    if not customs:
        question_ps = [p for p in composite.find_all("p") if _clean(p.get_text())]
        if not question_ps:
            return None
        tasks = []
        for q_p in question_ps:
            tasks.append({
                "question": "",
                "blocks": [{
                    "type": "text",
                    "text": [{"parts": [{"text": ""}]}, {"parts": [{"text": ""}]}],
                    "correct_answer": [""],
                    "correct_answers_size": ["L"]
                }],
                "description": {"text": [{"text": _clean(q_p.get_text()) + "\n"}]}
            })
        title_txt = title + "                           \n"
        return {
            "title": [{"text": title_txt}],
            "type": "insert_text",
            "task_value": {"title": [{"text": title_txt}], "tasks": tasks},
            "correct_answer": {"correct_answers": [None] * len(tasks)},
            "is_auto_checked": False,
            "is_archived": False,
            "is_published": True,
            "version": "1.0"
        }

    # Правильные ответы: {custom_key: {gap_key: "val"}}
    raw = html_module.unescape(composite.get("data-correct-answers", "{}"))
    try:
        correct_map = json.loads(raw)
    except Exception:
        correct_map = {}

    # Все прямые дети composite по порядку
    all_children = [el for el in composite.children
                    if hasattr(el, "name") and el.name]

    tasks = []
    all_correct = []
    has_any_real = False

    # Ассоциируем каждый custom с его вопросом (<p> перед ним)
    for custom in customs:
        # Ищем <p> вопроса — элемент перед custom в дереве
        desc_parts = []
        prev = custom.find_previous_sibling()
        while prev is not None:
            if prev.name == "p":
                txt = _clean(prev.get_text())
                if txt:
                    desc_parts.insert(0, {"text": txt + "\n"})
                # Берём только ближайший <p> (если у каждого custom свой вопрос)
                break
            elif prev.name in ("div",) and any(
                "exercise" in c for c in prev.get("class", [])
            ):
                break
            prev = prev.find_previous_sibling()

        # Если description не нашли — всё равно создаём task (пустой)
        if not desc_parts:
            desc_parts = [{"text": "\n"}]

        block, has_real = _parse_gap_block(custom, correct_map)
        if has_real:
            has_any_real = True

        tasks.append({
            "question": "",
            "blocks": [block],
            "description": {"text": desc_parts}
        })
        all_correct.append(None)

    # Если custom только один, но вопросов несколько — альтернативный паттерн:
    # все <p> не внутри custom идут как отдельные tasks с одним shared custom
    if len(customs) == 1:
        # Проверяем: сколько <p> вопросов вне custom
        question_ps = []
        for p in composite.find_all("p", recursive=True):
            if customs[0] in p.parents:
                continue
            t = _clean(p.get_text())
            if t:
                question_ps.append(t)

        if len(question_ps) > 1:
            # Паттерн "Объясните": N вопросов, один (пустой) custom шаблон
            block_tmpl, has_real = _parse_gap_block(customs[0], correct_map)
            tasks = []
            all_correct = []
            for i, q_text in enumerate(question_ps):
                # Копируем блок (у каждого task свой блок)
                import copy
                block_copy = copy.deepcopy(block_tmpl)
                tasks.append({
                    "question": "",
                    "blocks": [block_copy],
                    "description": {"text": [{"text": q_text + "\n"}]}
                })
                all_correct.append(None)
            has_any_real = has_real

    title_txt = title + "                           \n"

    return {
        "title": [{"text": title_txt}],
        "type": "insert_text",
        "task_value": {
            "title": [{"text": title_txt}],
            "tasks": tasks
        },
        "correct_answer": {"correct_answers": all_correct},
        "is_auto_checked": has_any_real,
        "is_archived": False,
        "is_published": True,
        "version": "1.0"
    }




# ──────────────────────────────────────────────
# Тип 3: radio → выбор одного варианта
# Поддерживает multi-question (20 вопросов в одном composite)
# ──────────────────────────────────────────────

def _parse_li_text(li):
    """Текст/формула внутри <li> варианта ответа."""
    math = li.find("math")
    if math:
        latex = _latex_of_math(math)
        return [{"text": latex + "\\;", "formula": True}, {"text": " \n"}]
    txt = _clean(li.get_text())
    return [{"text": txt + " \n"}]


def _parse_question_text(question_el):
    """
    Текст вопроса из div.twoCols или <p>.
    Для twoCols: берём текст из первого <div>, картинку из второго.
    Возвращает список text-частей для description.
    """
    if not question_el:
        return [{"text": "\n"}]

    parts = []

    # Для twoCols: первый div — текст, второй div — картинка
    if "twoCols" in question_el.get("class", []):
        divs = question_el.find_all("div", recursive=False)
        text_div = divs[0] if divs else question_el
        img_div = divs[1] if len(divs) > 1 else None

        # Текст
        txt = _clean(text_div.get_text())
        if txt:
            parts.append({"text": txt})

        # Картинка (UUID из img src)
        if img_div:
            img = img_div.find("img")
            if img:
                src = img.get("src", "")
                m = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", src, re.I)
                if m:
                    parts.append({"text": m.group(1), "image": True})
    else:
        # Обычный <p> — просто текст с возможными формулами
        for child in question_el.descendants:
            if not hasattr(child, 'name'):
                s = _clean(str(child))
                if s:
                    parts.append({"text": s})
            elif child.name == "math":
                latex = _latex_of_math(child)
                if latex:
                    parts.append({"text": latex, "formula": True})

    if not parts:
        parts.append({"text": question_el.get_text(strip=True)})

    parts.append({"text": "\n"})
    return parts


def build_radio(composite, title="Выберите правильный вариант ответа.", media_uploader=None):
    """
    Парсит все radio-вопросы в composite и создаёт ОДИН payload
    с tasks: [вопрос1, вопрос2, ...] — как делает браузер.
    media_uploader: функция(uuid_str) -> server_file_id, для картинок в описании.
    """
    raw = html_module.unescape(composite.get("data-correct-answers", "{}"))
    try:
        correct_map = json.loads(raw)
    except Exception:
        correct_map = {}

    # Собираем пары (вопрос_элементы, radio) по порядку.
    # Паттерны:
    #   <p>вопрос</p> → <radio>
    #   <p>вопрос</p> → <twoCols>картинка</twoCols> → <p>Рис.N</p> → <radio>
    #   <twoCols>вопрос+картинка</twoCols> → <radio>
    pairs = []
    children = list(composite.find_all(recursive=False))
    i = 0
    while i < len(children):
        child = children[i]
        cls = child.get("class", [])
        is_radio = any("radio" in c for c in cls)

        if is_radio:
            # radio без предшествующего вопроса
            pairs.append(([], child))
            i += 1
            continue

        # Начало вопроса: <p> с текстом или twoCols
        is_q_start = (
            (child.name == "p" and child.get_text(strip=True)) or
            "twoCols" in cls
        )
        if is_q_start:
            # Собираем все элементы до следующего radio
            q_parts = [child]
            j = i + 1
            while j < len(children):
                nc = children[j]
                nc_cls = nc.get("class", [])
                if any("radio" in c for c in nc_cls):
                    pairs.append((q_parts, nc))
                    i = j + 1
                    break
                q_parts.append(nc)
                j += 1
            else:
                i = j
            continue
        i += 1

    if not pairs:
        for radio in composite.find_all(class_=re.compile(r"exercise\s+radio")):
            pairs.append(([], radio))

    if not pairs:
        return None

    tasks = []
    all_correct = []

    for q_idx, (q_parts, radio) in enumerate(pairs):
        radio_key = radio.get("data-key", "")
        answers_ul = radio.find("ul")
        if not answers_ul:
            continue
        ul_cls = " ".join(answers_ul.get("class", []))
        if "cols2" in ul_cls:
            layout = "cols-2"
        elif "cols3" in ul_cls:
            layout = "cols-3"
        elif "cols4" in ul_cls:
            layout = "cols-4"
        else:
            layout = "cols-1"

        correct_for_radio = correct_map.get(radio_key, {})
        correct_keys = [k for k, v in correct_for_radio.items() if v]

        # Варианты ответов
        answers = []
        for li in answers_ul.find_all("li", recursive=False):
            ans_key = li.get("data-key", str(uuid_mod.uuid4()))
            answers.append({"id": ans_key, "text": _parse_li_text(li)})

        # Описание вопроса — обходим все q_parts по порядку
        desc_parts = []
        for qel in q_parts:
            qcls = qel.get("class", [])
            if "twoCols" in qcls or "fiveCols" in qcls or "threeCols" in qcls or "fourCols" in qcls:
                # Колонки: ищем текст в первом div, картинки — во всех div-ах
                divs = qel.find_all("div", recursive=False)
                text_added = False
                for di, div in enumerate(divs):
                    # Если в div есть картинка — добавляем картинку
                    imgs_in_div = div.find_all("img")
                    if imgs_in_div:
                        for img in imgs_in_div:
                            src = img.get("src", "")
                            m2 = re.search(
                                r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
                                src, re.I)
                            if m2:
                                local_uuid = m2.group(1)
                                if media_uploader:
                                    server_id = media_uploader(local_uuid)
                                    if server_id:
                                        desc_parts.append({"text": server_id, "image": True, "fromServer": True})
                                else:
                                    desc_parts.append({"text": local_uuid, "image": True})
                    else:
                        # Текстовый div
                        txt = _clean(div.get_text())
                        if txt and not txt.lower().startswith("рис") and not text_added:
                            desc_parts.append({"text": txt + "\n"})
                            text_added = True
            elif qel.name == "p":
                txt = _clean(qel.get_text())
                # пропускаем подписи "Рис. N" — они уже в картинке
                if txt and not txt.lower().startswith("рис"):
                    desc_parts.append({"text": txt + "\n"})
            else:
                # любой другой элемент — ищем картинки
                img = qel.find("img")
                if img:
                    src = img.get("src", "")
                    m2 = re.search(
                        r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
                        src, re.I)
                    if m2:
                        local_uuid = m2.group(1)
                        if media_uploader:
                            server_id = media_uploader(local_uuid)
                            if server_id:
                                desc_parts.append({"text": server_id, "image": True, "fromServer": True})
                        else:
                            desc_parts.append({"text": local_uuid, "image": True})
                else:
                    txt = _clean(qel.get_text())
                    if txt:
                        desc_parts.append({"text": txt + "\n"})

        if not desc_parts:
            desc_parts = [{"text": "\n"}]

        task_id = str(uuid_mod.uuid4())
        tasks.append({
            "id": task_id,
            "question": "",
            "answers": answers,
            "layout": layout,
            "description": {"text": desc_parts}
        })
        all_correct.append(correct_keys)

    if not tasks:
        return None

    title_txt = title + "\n"
    return [{
        "title": [{"text": title_txt}],
        "type": "radio",
        "task_value": {
            "title": [{"text": title_txt}],
            "tasks": tasks
        },
        "correct_answer": {"correct_answers": all_correct},
        "is_auto_checked": any(all_correct),
        "is_archived": False,
        "is_published": True,
        "version": "1.0"
    }]



# ──────────────────────────────────────────────
# Тип 4: custom+select → select_from_list (выпадающий список)
# ──────────────────────────────────────────────

def build_select(composite, title="A"):
    """
    Парсит задание с <select> внутри custom → payload select_from_list.

    HTML:
      <div class="exercise composite" data-correct-answers=\'{"custom_key":{"select_key":"правильный текст"}}\'">
        <p>Текст вопроса</p>
        <div class="exercise custom" data-key="custom_key">
          <p><i>Ответ</i>: <select data-key="select_key"><option/><option>вар1</option>...</select></p>
        </div>
      </div>

    Для нескольких custom с select → несколько tasks в одном payload.
    """
    import html as html_module_local
    import uuid as _uuid

    # Правильные ответы: {custom_key: {select_key: "текст_правильного_варианта"}}
    raw = html_module.unescape(composite.get("data-correct-answers", "{}"))
    try:
        correct_map = json.loads(raw)
    except Exception:
        correct_map = {}

    customs = composite.find_all(class_=re.compile(r"exercise\s+custom"))

    # Composite без custom но с <p> вопросами → insert_text со свободными ответами
    if not customs:
        question_ps = [p for p in composite.find_all("p") if _clean(p.get_text())]
        if not question_ps:
            return None
        tasks = []
        for q_p in question_ps:
            tasks.append({
                "question": "",
                "blocks": [{
                    "type": "text",
                    "text": [{"parts": [{"text": ""}]}, {"parts": [{"text": ""}]}],
                    "correct_answer": [""],
                    "correct_answers_size": ["L"]
                }],
                "description": {"text": [{"text": _clean(q_p.get_text()) + "\n"}]}
            })
        title_txt = title + "                           \n"
        return {
            "title": [{"text": title_txt}],
            "type": "insert_text",
            "task_value": {"title": [{"text": title_txt}], "tasks": tasks},
            "correct_answer": {"correct_answers": [None] * len(tasks)},
            "is_auto_checked": False,
            "is_archived": False,
            "is_published": True,
            "version": "1.0"
        }

    # Проверяем что хоть один custom содержит <select>
    has_select = any(c.find("select") for c in customs)
    if not has_select:
        return None

    tasks = []
    all_correct = []
    has_real = False

    for custom in customs:
        ck = custom.get("data-key", "")
        gap_answers = correct_map.get(ck, {})

        selects = custom.find_all("select")
        if not selects:
            continue

        # Текст вопроса — <p> вне custom
        desc_parts = []
        prev = custom.find_previous_sibling()
        while prev:
            if prev.name == "p":
                txt = _clean(prev.get_text())
                if txt:
                    # Парсим с формулами/sup/sub
                    from bs4 import BeautifulSoup as _BS
                    p_parsed = _parse_desc_p(prev)
                    desc_parts = p_parsed + [{"text": "\n\n"}]
                break
            prev = prev.find_previous_sibling()
        if not desc_parts:
            desc_parts = [{"text": "\n"}]

        # Текст вокруг <select> (до/после внутри <p>)
        answer_p = custom.find("p")
        before_text = ""
        if answer_p:
            # Текст до первого select
            for node in answer_p.children:
                from bs4 import Tag, NavigableString
                if isinstance(node, Tag) and node.name == "select":
                    break
                txt = node.get_text() if hasattr(node, "get_text") else str(node)
                before_text += txt
        before_text = _clean(before_text) + " " if before_text.strip() else "Ответ: "

        # Строим blocks — один блок на каждый <select>
        blocks = []
        for sel in selects:
            sk = sel.get("data-key", "")
            correct_text = gap_answers.get(sk, "")

            # Варианты: все option кроме пустого первого
            options = sel.find_all("option")
            answers = []
            correct_id = None
            for opt in options:
                opt_txt = _clean(opt.get_text())
                if not opt_txt:
                    continue
                aid = str(_uuid.uuid4())
                answers.append({
                    "id": aid,
                    "text": [{"text": opt_txt + "\n"}]
                })
                if opt_txt == correct_text or correct_text in opt_txt:
                    correct_id = aid
                    has_real = True

            block = {
                "type": "text",
                "text": [
                    {"text": before_text},
                    {"text": ""}
                ],
                "answers": [answers],
                "correct_answer": [correct_id] if correct_id else []
            }
            blocks.append(block)

        tasks.append({
            "taskQuestion": "",
            "blocks": blocks,
            "description": {"text": desc_parts}
        })
        all_correct.append(None)

    if not tasks:
        return None

    title_txt = title + "                                    \n"

    return {
        "title": [{"text": title_txt}],
        "type": "select_from_list",
        "task_value": {
            "title": [{"text": title_txt}],
            "tasks": tasks
        },
        "correct_answer": {"correct_answers": all_correct},
        "is_auto_checked": has_real,
        "is_archived": False,
        "is_published": True,
        "version": "1.0"
    }


def _parse_desc_p(p_el):
    """Парсит <p> вопроса → список text-частей с поддержкой формул и sup/sub."""
    from bs4 import Tag, NavigableString
    parts = []
    for node in p_el.descendants:
        if isinstance(node, NavigableString):
            txt = _clean(str(node))
            if txt and not any(isinstance(p.parent, Tag) and p.parent.name == "math"
                               for p in [node]):
                parts.append({"text": txt})
        elif isinstance(node, Tag):
            if node.name == "math":
                latex = _latex_of_math(node)
                if latex:
                    parts.append({"text": latex, "formula": True})
            elif node.name == "sup":
                txt = _clean(node.get_text())
                if txt:
                    # Простой случай — добавляем как текст с ^
                    pass  # обрабатывается через NavigableString
    # Упрощённый вариант: текст + math
    parts = []
    cur_text = ""
    for node in p_el.children:
        if isinstance(node, NavigableString):
            cur_text += str(node)
        elif isinstance(node, Tag):
            if node.name == "math":
                if cur_text.strip():
                    parts.append({"text": _clean(cur_text)})
                    cur_text = ""
                latex = _latex_of_math(node)
                if latex:
                    parts.append({"text": latex, "formula": True})
            else:
                cur_text += node.get_text()
    if cur_text.strip():
        parts.append({"text": _clean(cur_text)})
    return parts if parts else [{"text": ""}]

def build_task_payload(composite, media_uploader=None):
    """
    Определяет тип задания и возвращает список payload-ов для add-task-to-bank,
    либо None если тип не поддержан.
    """
    title_raw = composite.get("data-title", "")
    title = re.sub(r"<[^>]+>", "", html_module.unescape(title_raw)).strip() or "Задание"

    if composite.find(class_=re.compile(r"exercise\s+connectPairs")):
        return [build_match_pairs(composite, title=title)]
    if composite.find(class_=re.compile(r"exercise\s+radio")):
        result = build_radio(composite, title=title, media_uploader=media_uploader)
        return result if isinstance(result, list) else ([result] if result else None)
    if composite.find(class_=re.compile(r"exercise\s+custom")):
        # Проверяем: есть ли <select> внутри custom → select_from_list
        custom_el = composite.find(class_=re.compile(r"exercise\s+custom"))
        if custom_el and custom_el.find("select"):
            result = build_select(composite, title=title)
            if result:
                return [result]
        return [build_insert_text(composite, title=title)]
    return None


def get_task_type(composite):
    """Краткое имя типа для лога."""
    if composite.find(class_=re.compile(r"exercise\s+connectPairs")):
        return "match_pairs"
    if composite.find(class_=re.compile(r"exercise\s+radio")):
        return "radio"
    if composite.find(class_=re.compile(r"exercise\s+custom")):
        custom_el = composite.find(class_=re.compile(r"exercise\s+custom"))
        if custom_el and custom_el.find("select"):
            return "select_from_list"
        return "insert_text"
    if composite.find_all("p"):
        return "insert_text(free)"
    return "unknown"
