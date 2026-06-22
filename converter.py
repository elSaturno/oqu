"""
Opiq HTML → Lexical JSON конвертер (версия 2, рекурсивная).
Структура: section > container > block > [main|side|wide] > [p|kit-div]
Ничего не теряет, сохраняет порядок.
"""

import re
import uuid
from bs4 import BeautifulSoup, NavigableString, Tag

from mathml2latex import mathml_to_latex
try:
    from formula_api import mathml_to_latex_api
    HAS_FORMULA_API = True
except ImportError:
    HAS_FORMULA_API = False

_FORMULA_API_KEY = None
_TASK_CREATOR = None  # функция(composite_html_element) -> task_id или None

def set_formula_api_key(key):
    global _FORMULA_API_KEY
    _FORMULA_API_KEY = key

def set_task_creator(fn):
    """fn принимает BeautifulSoup-элемент composite, возвращает task_id (str) или None."""
    global _TASK_CREATOR
    _TASK_CREATOR = fn


# ── Конструкторы узлов ──────────────────────────────────────

def tf(bold=False, italic=False, sub=False, sup=False):
    f = 0
    if bold: f |= 1
    if italic: f |= 2
    if sub: f |= 32
    if sup: f |= 64
    return f

def make_text(text, bold=False, italic=False, sub=False, sup=False, style=""):
    return {"detail": 0, "format": tf(bold, italic, sub, sup), "mode": "normal",
            "style": style, "text": text, "type": "text", "version": 1}

def make_glossary(text, definition, bold=False, italic=False):
    return {"detail": 0, "format": tf(bold, italic), "mode": "normal", "style": "",
            "text": text, "type": "glossary", "version": 1, "definition": definition}

def make_equation(latex, size="24px"):
    return {"equation": latex, "inline": True, "size": size,
            "type": "equation", "version": 1}

def make_linebreak():
    return {"type": "linebreak", "version": 1}

def make_paragraph(children, align="left", text_format=0, text_style=""):
    return {"children": children, "direction": "ltr" if children else None,
            "format": align, "indent": 0, "type": "paragraph", "version": 1,
            "textFormat": text_format, "textStyle": text_style}

def make_heading(text, tag="h2", align="start", style=""):
    return {"children": [make_text(text, style=style)] if style else [make_text(text)],
            "direction": "ltr", "format": align, "indent": 0,
            "type": "heading", "version": 1, "tag": tag}

def make_block_bg():
    return {"style": "", "fileID": "", "type": "block-background", "version": 1}

def make_block(children, block_type="main", class_name="", css_preset_id=None,
               text_format=None, text_style=None):
    node = {"children": [make_block_bg()] + children, "direction": None,
            "format": "", "indent": 0, "type": "block", "version": 1,
            "blockType": block_type, "backgroundColor": "transparent",
            "className": class_name, "id": "", "style": ""}
    if css_preset_id:
        node["cssPresetId"] = css_preset_id
    if text_format is not None:
        node["textFormat"] = text_format
    if text_style is not None:
        node["textStyle"] = text_style
    return node

def make_style_node(css):
    return {"children": [], "direction": "ltr", "format": "", "indent": 0,
            "type": "style-node", "version": 1, "styleText": css}

def make_section_bg(bg_style="", file_id=""):
    return {"style": bg_style, "fileID": file_id, "customCSS": "",
            "type": "section-background", "version": 1}

def make_section(children, class_name="", css_preset_id=None, bg_style="",
                 text_format=None, file_id=""):
    node = {"children": [make_section_bg(bg_style, file_id)] + children, "direction": None,
            "format": "", "indent": 0, "type": "section", "version": 1,
            "style": "", "className": class_name, "id": ""}
    if css_preset_id:
        node["cssPresetId"] = css_preset_id
    if text_format is not None:
        node["textFormat"] = text_format
    return node

def make_image(file_id, caption_text="", media_type="image"):
    cap = []
    if caption_text:
        cap = [make_paragraph([make_text(caption_text, style="font-size: 16px;")],
                              align="center", text_style="font-size: 16px;")]
    return {"altText": "", "caption": {"editorState": {"root": {
                "children": cap, "direction": "ltr" if cap else None, "format": "",
                "indent": 0, "type": "root", "version": 1,
                "textStyle": "font-size: 16px;" if cap else ""}}},
            "height": 0, "maxWidth": 500, "showCaption": bool(caption_text),
            "fileID": file_id, "mediaType": media_type,
            "type": "repository-image", "version": 1, "width": 0}

def make_scroll_block(pages_content, height=500):
    """
    pages_content: список списков Lexical-узлов (каждый список — children одной страницы).
    Соответствует HTML: div.media[data-media-type="excerpt"] > div.mediaGalleryNode
    """
    pages = []
    for children in pages_content:
        pages.append({
            "editorState": {
                "root": {
                    "children": children,
                    "direction": "ltr" if children else None,
                    "format": "",
                    "indent": 0,
                    "type": "root",
                    "version": 1
                }
            }
        })
    return {"type": "scroll-block", "version": 1, "pages": pages, "height": height}


# ── CSS-пресеты ─────────────────────────────────────────────

CSS = {
"key_p": (1281, """.key_p {
  padding-left: 45px !important;
padding-top: 8px !important;
padding-right: 8px !important;
padding-bottom: 8px !important;
margin-bottom: 16px !important;
clear: left !important;
overflow: auto !important;
border-top-left-radius: 16px !important;
border-bottom-right-radius: 16px !important;
background: rgba(242, 242, 242, 0.9) url('https://object.pscloud.io:443/pi-microscopium/original/common/image/9ecb8f67-1fb2-41c3-8db4-4b9609a4aaa8.png?AWSAccessKeyId=PUN03IOM5N9MK1JY5L5K&Signature=COuiVii%2Bke52fWW4pXIWtUsHZZU%3D&Expires=1780306199') no-repeat !important;
background-size: 40px !important;
box-shadow: 10px 10px 5px grey !important;
}"""),
"bugin_s": (1260, """.bugin_s {
  padding: 8px 8px 8px 15px;
  margin-bottom: 16px;
  color: rgb(0, 145, 172) !important;

  border-bottom-right-radius: 20px;
  background-color: rgba(242, 242, 242, 0.9) !important;

  box-shadow: 
    inset 7px 0 0 rgb(0, 145, 172),
    10px 10px 5px grey !important;
}"""),
"fontext": (1270, """.fontext {
  clear: left;
    overflow: auto;
    padding: 8px;
    background: rgba(255, 255, 255, 0.7) !important;
    box-shadow: 0px 6px 15px 0px rgba(0, 40, 79, 0.5) !important;
    margin-bottom: 16px;
}"""),
"surah_t": (1265, """.surah_t {
  clear: left;
    overflow: auto;
    padding-top: 8px;
    box-shadow: 0px 6px 15px 0px rgba(0, 40, 79, 0.5) !important;
    padding-left: 45px;
    padding-right: 8px;
    padding-bottom: 8px;
    margin-top: 8px;
    margin-bottom: 16px;
    border-radius: 12px;
    background: no-repeat;
    background-color: #E0EBF5 !important;
    background-size: 40px;
background-image: url("https://object.pscloud.io:443/pi-microscopium/original/common/image/4ac3f955-6411-45d0-b7ac-abe606e45648.png?AWSAccessKeyId=PUN03IOM5N9MK1JY5L5K&Signature=d0BHEGYIJHJl3Dj%2F43LMGGggmEs%3D&Expires=1780306458");
}"""),
"video_r": (1279, """.video_r {
  clear: left;
    overflow: auto;
    padding: 8px;
    border: #c27153 solid 1px !important;
    background: #fef5ea !important;
    box-shadow: 0px 6px 15px 0px rgba(0, 40, 79, 0.5) !important;
    margin-bottom: 16px;
}"""),
"podumai": (None, """.podumai {
  padding: 8px 8px 8px 15px;
  margin-bottom: 16px;
  clear: left;
  overflow: auto;
  border-left: 7px solid rgb(0, 145, 172);
  border-bottom-right-radius: 20px;
  background-color: rgba(242, 242, 242, 0.5);
  box-shadow: 0px 6px 15px 0px rgba(0, 40, 79, 0.5) !important;
}"""),
"text_sin": (None, """.text_sin {
  clear: left;
  overflow: auto;
  color: rgb(0, 145, 172);
  padding: 12px;
  margin-bottom: 16px;
}"""),
"eksper": (1264, """.eksper {
  clear: left;
    overflow: auto;
    padding-top: 8px;
    padding-left: 42px;
    padding-right: 8px;
    padding-bottom: 8px;
    border: rgb(0, 157, 187) double 4px !important;
    margin-bottom: 16px;
    border-radius: 24px;
    background: no-repeat;
    background-size: 36px;
background-image: url("https://object.pscloud.io:443/pi-microscopium/original/common/image/396d2840-0139-493f-bd50-ae81a02cc8f7.png?AWSAccessKeyId=PUN03IOM5N9MK1JY5L5K&Signature=rFGDycVStYvpHy0TKvn2uHG58hI%3D&Expires=1780311369");
}"""),
"obyas": (1266, """.obyas {
  clear: left;
overflow: auto;
padding-top: 8px;
padding-left: 42px;
padding-right: 8px;
padding-bottom: 8px;
border: rgb(0, 157, 187) double 4px;
margin-bottom: 16px;
border-radius: 24px;
background: url("https://object.pscloud.io:443/pi-microscopium/original/common/image/b3aa0216-9dfb-4042-a1dc-7c77e3323403.png?AWSAccessKeyId=PUN03IOM5N9MK1JY5L5K&Signature=1wJ3qp%2BMK71mqasHv8wiVsyP2vc%3D&Expires=1780311680") 2px 2px no-repeat;
background-size: 36px;
h5 {
    color: rgb(0, 157, 187);
    font-weight: bold;
}
}"""),
"issled": (1263, """.issled {
  clear: left;
overflow: auto;
padding-top: 8px;
padding-left: 42px;
padding-right: 8px;
padding-bottom: 8px;
border: rgb(0, 157, 187) double 4px !important;
margin-bottom: 16px;
border-radius: 24px;
background: url("https://object.pscloud.io:443/pi-microscopium/original/common/image/c3fe90bd-cb53-44ae-8aa7-d58ca40831cf.png?AWSAccessKeyId=PUN03IOM5N9MK1JY5L5K&Signature=BMmj7LCYMqGGtSj5HlrPZDEd2xk%3D&Expires=1780312025") 2px 2px no-repeat;
background-size: 36px;

h5 {
    color: rgb(0, 157, 187) !important;
    font-weight: bold;
}
}"""),
"analyz": (1255, """.analyz {
  clear: left;
overflow: auto;
padding-top: 8px;
padding-left: 42px;
padding-right: 8px;
padding-bottom: 8px;
border: rgb(0, 157, 187) double 4px !important;
margin-bottom: 16px;
border-radius: 24px;
background: url("https://object.pscloud.io:443/pi-microscopium/original/common/image/6584db98-b539-4334-b669-f2d138af0e39.png?AWSAccessKeyId=PUN03IOM5N9MK1JY5L5K&Signature=zx4yQVogXYDVm1bNCD2PJQWO%2F3g%3D&Expires=1780312147") 2px 2px no-repeat;
background-size: 36px;

h5 {
    color: rgb(0, 157, 187) !important;
    font-weight: bold;
}
}"""),
"tvor": (1277, """.tvor {
  clear: left;
overflow: auto;
padding-top: 8px;
padding-left: 42px;
padding-right: 8px;
padding-bottom: 8px;
border: rgb(0, 157, 187) double 4px !important;
margin-bottom: 16px;
border-radius: 24px;
background: url("https://object.pscloud.io:443/pi-microscopium/original/common/image/9c80445e-5895-49dd-8795-b21d4f2219fb.png?AWSAccessKeyId=PUN03IOM5N9MK1JY5L5K&Signature=XvmQKw4h3XVw8iq8egnsw3irWRs%3D&Expires=1780312298") 2px 2px no-repeat;
background-size: 36px;

h5 {
    color: rgb(0, 157, 187) !important;
    font-weight: bold;
}
}"""),
"k3": (1269, """.k3 {
  padding: 12px;
    border-radius: 16px;
    margin-bottom: 16px;
    clear: left;
    overflow: auto;
  background-color: #CAE9E3 !important;
}"""),
"aa": (1256, """.aa {
  padding-top: 12px !important;
padding-left: 12px !important;
padding-right: 8px !important;
padding-bottom: 8px !important;
border: rgb(136,159,30) solid 3px !important;
margin-bottom: 16px !important;
border-radius: 16px !important;
}"""),
"bb": (1276, """.bb {
  clear: left;
    overflow: auto;
    padding-top: 12px;
    padding-left: 12px;
    padding-right: 8px;
    padding-bottom: 8px;
    border: rgb(249, 146, 32) solid 3px !important;
    margin-bottom: 16px;
    border-radius: 16px;
}"""),
"cc": (1271, """.cc {
  clear: left;
    overflow: auto;
    padding-top: 12px;
    padding-left: 12px;
    padding-right: 8px;
    padding-bottom: 8px;
    border: rgb(215, 35, 10) solid 3px !important;
    margin-bottom: 16px;
    border-radius: 16px;
}"""),
"k5": (1278, """.k5 {
  padding: 12px;
    border-radius: 16px;
    margin-bottom: 16px;
    clear: left;
    overflow: auto;

 background-color: #eeeeee !important;
}"""),
"tvorm": (None, """.tvorm {
  background: linear-gradient(to bottom, rgb(173,223,229), #ffffff);
}
.tvorm h2 { color: rgb(0,145,172); }"""),
"resh": (None, """.resh {
  background: linear-gradient(to bottom, rgb(248,237,213), #ffffff);
}
.resh h2 { color: rgb(0,145,172); }"""),
}

ALIASES = {
    "ristext": "fontext", "ristexttt": "fontext", "ristextt": "fontext",
    "tapsyrma_m": "fontext",
}

PROZ_CSS = """.proz {
  position: relative;
    z-index: 1;
}

.proz::before {
  content: '';
    position: absolute;
    top: 0;
    bottom: 0;
    left: calc(-50vw + 50%);
    right: calc(-50vw + 50%);
    background: rgba(255,255,255,0.7) !important;
    z-index: -1;
}"""

UUID_RE = r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"


def get_kit_class(el, composite_title=None):
    """Возвращает kit-суффикс. Если несколько — берём последний значимый,
    или тот что соответствует data-title composite (а→aa, в→bb, с→cc)."""
    # Сопоставление заголовков с суффиксами
    TITLE_SUFFIX = {"а": "aa", "a": "aa", "b": "bb", "в": "bb", "c": "cc", "с": "cc"}
    if composite_title:
        want = TITLE_SUFFIX.get(composite_title.lower().strip())
    else:
        want = None

    names = []
    for cls in el.get("class", []):
        m = re.match(r"kit-\w+-(\w+)", cls)
        if m:
            name = m.group(1)
            if name.startswith("yl") or name == "scope":
                continue
            names.append(name)

    if not names:
        return None
    if want and want in names:
        return want
    return names[-1]  # последний значимый

def get_all_kit_classes(el):
    res = []
    for cls in el.get("class", []):
        m = re.match(r"kit-\w+-(\w+)", cls)
        if m:
            res.append(m.group(1))
    return res

def resolve_class(name):
    eff = ALIASES.get(name, name)
    if eff in CSS:
        preset, css = CSS[eff]
        return eff, preset, css
    return eff, None, None


# ── Inline-парсинг ──────────────────────────────────────────

def convert_math(el):
    latex = None
    if HAS_FORMULA_API and _FORMULA_API_KEY:
        latex = mathml_to_latex_api(str(el), api_key=_FORMULA_API_KEY)
    if not latex:
        latex = mathml_to_latex(str(el))
    if latex and not latex.startswith("%"):
        return make_equation(latex)
    return make_equation("% " + el.get_text(" ").strip()[:80])

def parse_inline(el, b=False, i=False, sub=False, sup=False):
    out = []
    if isinstance(el, NavigableString):
        s = str(el)
        if s:
            out.append(make_text(s, b, i, sub, sup))
        return out
    if not isinstance(el, Tag):
        return out
    tag = el.name.lower()
    if tag == "math":
        out.append(convert_math(el))
    elif tag in ("b", "strong"):
        for c in el.children: out += parse_inline(c, True, i, sub, sup)
    elif tag in ("em",) or (tag == "i" and not el.find("math")):
        for c in el.children: out += parse_inline(c, b, True, sub, sup)
    elif tag == "i":
        for c in el.children: out += parse_inline(c, b, True, sub, sup)
    elif tag == "sub":
        for c in el.children: out += parse_inline(c, b, i, True, sup)
    elif tag == "sup":
        for c in el.children: out += parse_inline(c, b, i, sub, True)
    elif tag == "br":
        out.append(make_linebreak())
    elif tag == "span":
        cls = " ".join(el.get("class", []))
        title = el.get("title", "") or el.get("data-definition", "")
        if title and ("definition" in cls or "tooltip" in cls or "glossary" in cls
                      or "moiste" in cls):
            out.append(make_glossary(el.get_text(), title, b, i))
        else:
            for c in el.children: out += parse_inline(c, b, i, sub, sup)
    else:
        for c in el.children: out += parse_inline(c, b, i, sub, sup)
    return out

def get_align(el):
    cls = " ".join(el.get("class", []))
    if "text-align-center" in cls: return "center"
    if "text-align-right" in cls: return "right"
    return "left"

def parse_p(p):
    return make_paragraph(parse_inline(p), align=get_align(p))


# ── Медиа ───────────────────────────────────────────────────

def parse_media(media_div):
    # ── scroll-block: div.media[data-media-type="excerpt"] ──────────────────
    if media_div.get("data-media-type") == "excerpt":
        gallery = media_div.find(class_="mediaGalleryNode")
        if gallery:
            text_node = gallery.find(
                lambda t: t.name == "div" and "text" in (t.get("class") or [])
            ) or gallery.find(class_="text")
            if text_node:
                inner = text_node.find("div") or text_node
                paras = inner.find_all("p")
                # Вставляем пустой параграф-разделитель между абзацами
                # (как это делает браузер — создаёт визуальный отступ)
                page_children = []
                for p in paras:
                    if p.get_text(strip=True):
                        page_children.append(parse_p(p))
                        page_children.append(make_paragraph([]))
                # Убираем последний лишний разделитель
                if page_children and page_children[-1]["children"] == []:
                    page_children.pop()
                if page_children:
                    return make_scroll_block([page_children])

    # ── обычные медиа: картинка / видео ─────────────────────────────────────
    img = media_div.find("img")
    video = media_div.find("video")
    cap_el = media_div.find(class_="caption")
    caption = cap_el.get_text(strip=True) if cap_el else ""
    src, mtype = "", "image"
    if video:
        mtype = "video"
        source = video.find("source")
        src = source.get("src", "") if source else video.get("src", "")
    elif img:
        src = img.get("src", "")
    m = re.search(UUID_RE, src, re.I)
    return make_image(m.group(1) if m else src, caption_text=caption, media_type=mtype)


# ── Колонка (main/side/wide) ────────────────────────────────

def parse_column(col, block_type):
    out = []
    # kit-div внутри?
    kit_div = None
    for child in col.find_all("div", recursive=False):
        if get_all_kit_classes(child):
            kit_div = child
            break
        # div.reflect — обёртка для заданий (exercise composite внутри)
        if "reflect" in child.get("class", []):
            composite = child.find(class_=re.compile(r"exercise\s+composite"))
            if composite:
                kit_div = child  # передаём reflect как kit_div
                break
    if kit_div:
        return parse_kit_div(kit_div, block_type)

    # <p> напрямую?
    paras = col.find_all("p", recursive=False)
    if paras:
        bc = []
        for pi, p in enumerate(paras):
            bc.append(parse_p(p))
            if pi < len(paras) - 1:
                bc.append(make_paragraph([]))
        out.append(make_block(bc, block_type=block_type))
        return out

    # media напрямую?
    media = col.find(class_="media", recursive=False)
    if media:
        out.append(make_block([make_paragraph([parse_media(media)])],
                              block_type=block_type))
        return out

    # фолбэк
    deep = [parse_p(p) for p in col.find_all("p")]
    deep = [d for d in deep if d["children"]]
    if deep:
        out.append(make_block(deep, block_type=block_type))
    return out


def parse_kit_div(kit_div, block_type):
    out = []
    # Если это reflect-обёртка — ищем composite внутри (нужен title для выбора пресета)
    exercise = kit_div.find(class_=re.compile(r"exercise\s+composite"))
    root = exercise if exercise else kit_div

    # Определяем kit-суффикс с учётом data-title composite (А→aa, В→bb, С→cc)
    comp_title_raw = exercise.get("data-title", "") if exercise else ""
    import html as _html_mod
    comp_title = re.sub(r"<[^>]+>", "", _html_mod.unescape(comp_title_raw)).strip()
    kit_name = get_kit_class(kit_div, composite_title=comp_title if comp_title else None)
    eff_cls, preset, css = resolve_class(kit_name) if kit_name else ("", None, None)

    media = root.find(class_="media")
    custom = root.find(class_=re.compile(r"exercise\s+(custom|connectPairs|gaps|select|choice|radio)"))
    paras = root.find_all("p", recursive=True)

    bc = []
    if custom:
        # composite — родитель custom; создаём задание через коллбэк
        composite = kit_div.find(class_=re.compile(r"exercise\s+composite"))
        tid = None
        if _TASK_CREATOR and composite:
            tid = _TASK_CREATOR(composite)
        if not tid:
            tid = custom.get("data-key") or str(uuid.uuid4())
        # tid может быть строкой (1 задание) или списком (N вопросов в тесте)
        if isinstance(tid, list):
            for t in tid:
                bc.append(make_paragraph([{"taskID": t, "type": "task", "version": 1}]))
        else:
            bc.append(make_paragraph([{"taskID": tid, "type": "task", "version": 1}]))
    elif media:
        # Проверяем: есть ли div.twoCols/div.threeCols с несколькими media (рисунки рядом)
        two_cols = root.find(class_=re.compile(r"twoCols|threeCols|fourCols|fiveCols"))
        if two_cols:
            all_media = two_cols.find_all(class_="media")
            if len(all_media) > 1:
                # Несколько рисунков → каждый в отдельный side-блок (рядом горизонтально)
                for m in all_media:
                    img_node = parse_media(m)
                    img_block = make_block([make_paragraph([img_node])],
                                          block_type="side",
                                          class_name=eff_cls or "",
                                          css_preset_id=preset)
                    out.append(img_block)
                if css:
                    out.append(make_style_node(css))
                return out  # возвращаем досрочно, bc не используем
            else:
                bc.append(make_paragraph([parse_media(media)]))
        else:
            bc.append(make_paragraph([parse_media(media)]))
    elif paras:
        # Если composite с data-title (Анализируйте, Объясните и т.д.) — добавляем заголовок
        # Пропускаем однобуквенные заголовки задач (А, В, С)
        _is_task_label = comp_title.strip() in {"А", "В", "С", "A", "B", "C",
                                                  "Задание", "Творите", ""}
        if exercise and comp_title and not _is_task_label:
            bc.append(make_paragraph([make_text(comp_title, bold=True)]))
            bc.append(make_paragraph([]))
        # Для блоков с несколькими абзацами добавляем пустой параграф-разделитель
        for pi, p in enumerate(paras):
            bc.append(parse_p(p))
            if pi < len(paras) - 1:
                bc.append(make_paragraph([]))
    else:
        txt = root.get_text(strip=True)
        if txt:
            bc.append(make_paragraph(parse_inline(root)))

    if not bc:
        return out
    out.append(make_block(bc, block_type=block_type,
                          class_name=eff_cls or "", css_preset_id=preset))
    # style-node добавляем только если нет cssPresetId (портал не знает этот CSS)
    if css and not preset:
        out.append(make_style_node(css))
    return out


# ── Секция ──────────────────────────────────────────────────

def get_section_bg(sec):
    kc = get_all_kit_classes(sec)
    if "tvorm" in kc: return "background-color:#addfe5"
    if "resh" in kc: return "background-color:#f8edd5"
    return "background-color:#ffffff"

def parse_section(sec):
    container = sec.find(class_="container") or sec
    children = []
    bg = get_section_bg(sec)

    # Извлекаем UUID фонового изображения (div.background data-bind="backstretch: {src: 'Media/UUID'}")
    _bg_file_id = ""
    bg_div = sec.find("div", class_="background")
    if bg_div:
        bg_bind = bg_div.get("data-bind", "")
        _bg_uuid_m = re.search(UUID_RE, bg_bind, re.I)
        if _bg_uuid_m:
            _bg_file_id = _bg_uuid_m.group(1)

    for el in container.find_all(recursive=False):
        if not el.name:
            continue
        cls = el.get("class", [])
        if el.name in ("h1", "h2", "h3", "h4"):
            t = el.get_text(strip=True)
            if t:
                children.append(make_heading(t, tag=el.name, align="start"))
        elif "block" in cls:
            for col in el.find_all("div", recursive=False):
                cc = col.get("class", [])
                if "main" in cc:
                    children += parse_column(col, "main")
                elif "side" in cc:
                    children += parse_column(col, "side")
                elif "wide" in cc:
                    children += parse_column(col, "wide")

    if not children:
        return None
    return make_section(children, bg_style=bg, file_id=_bg_file_id)


# ── Шапка ───────────────────────────────────────────────────

def parse_header(soup):
    out = []
    h1 = soup.find("h1", class_="chapterTitle")
    title = h1.get_text(strip=True) if h1 else ""
    hc = []
    if title:
        node = make_heading(title, tag="h1", align="start", style="font-size: 48px;")
        node["textStyle"] = "font-size: 48px;"
        hc.append(node)

    key_div = soup.find(class_=re.compile(r"kit-\w+-key_p"))
    if key_div:
        p = key_div.find("p")
        ch = parse_inline(p) if p else parse_inline(key_div)
        hc.append(make_block([make_paragraph(ch, align="")], block_type="main",
                             class_name="key_p", css_preset_id=1281,
                             text_format=1, text_style="font-size: 20px;"))
        hc.append(make_style_node(CSS["key_p"][1]))

    bugin_div = soup.find(class_=re.compile(r"kit-\w+-bugin_s"))
    if bugin_div:
        p = bugin_div.find("p")
        ch = parse_inline(p) if p else parse_inline(bugin_div)
        hc.append(make_block([make_paragraph(ch, align="left")], block_type="side",
                             class_name="bugin_s", css_preset_id=1260, text_format=1))
        hc.append(make_style_node(CSS["bugin_s"][1]))

    # Извлекаем bg UUID из opacity50 шапки-секции
    _hdr_bg_id = ""
    _hdr_sec = soup.find("div", class_=lambda c: c and "section" in c and "opacity50" in c)
    if _hdr_sec:
        _hdr_bg_div = _hdr_sec.find("div", class_="background")
        if _hdr_bg_div:
            _hdr_bg_bind = _hdr_bg_div.get("data-bind", "")
            _hdr_bg_m = re.search(UUID_RE, _hdr_bg_bind, re.I)
            if _hdr_bg_m:
                _hdr_bg_id = _hdr_bg_m.group(1)

    if hc:
        out.append(make_section(hc, class_name="proz", css_preset_id=1280,
                                bg_style="", text_format=1, file_id=_hdr_bg_id))
        out.append(make_style_node(PROZ_CSS))
    return out


# ── Главная функция ─────────────────────────────────────────

def convert_html_to_lexical(html_content: str) -> dict:
    soup = BeautifulSoup(html_content, "html.parser")
    root_children = []

    root_children += parse_header(soup)

    content = soup.find(id="content") or soup.body
    if content:
        for sec in content.find_all("div", class_="section", recursive=False):
            # Пропускаем opacity50 только если это шапка-секция с h1 (обрабатывается parse_header)
            if "opacity50" in sec.get("class", []) and sec.find("h1", class_="chapterTitle"):
                continue
            node = parse_section(sec)
            if node:
                root_children.append(node)

    root_children.append(make_paragraph([], text_format=0))
    return {"root": {"children": root_children, "direction": None, "format": "",
                     "indent": 0, "type": "root", "version": 1}}
