"""
Конвертер MathML → LaTeX без внешних зависимостей.
Покрывает основные конструкции из учебников физики:
дроби, индексы, степени, вектора (mover со стрелкой), корни, скобки.
"""
from bs4 import BeautifulSoup, Tag, NavigableString
import re

# Греческие буквы и спецсимволы
ENTITY_MAP = {
    '\u2192': r'\vec{}',  # → стрелка (особый случай, обрабатываем в mover)
    '\u2206': r'\Delta ',  # ∆
    '\u0394': r'\Delta ',  # Δ
    '\u03c4': r'\tau ',     # τ
    '\u03c0': r'\pi ',      # π
    '\u03b1': r'\alpha ',
    '\u03b2': r'\beta ',
    '\u03b3': r'\gamma ',
    '\u03c9': r'\omega ',
    '\u03bc': r'\mu ',
    '\u043c': r'\text{м}',  # м (кириллица, единицы)
    '\u0441': r'\text{с}',  # с
    '\u00a0': ' ',
    '\u2212': '-',
    '\u00b7': r'\cdot ',
    '\u2264': r'\leq ',
    '\u2265': r'\geq ',
}

def _conv(el):
    """Рекурсивно конвертирует MathML-узел в LaTeX."""
    if isinstance(el, NavigableString):
        s = str(el)
        for k, v in ENTITY_MAP.items():
            if k == '\u2192':
                continue
            s = s.replace(k, v)
        return s

    if not isinstance(el, Tag):
        return ""

    tag = el.name.lower()
    children = [c for c in el.children]

    if tag in ('math', 'mrow', 'mstyle'):
        return "".join(_conv(c) for c in children)

    if tag == 'mi':  # переменная
        t = el.get_text()
        return _sym(t)
    if tag == 'mn':  # число
        return el.get_text()
    if tag == 'mo':  # оператор
        t = el.get_text().strip()
        return _op(t)
    if tag == 'mtext':
        return r'\text{' + el.get_text() + '}'

    if tag == 'mfrac':  # дробь
        if len(children) >= 2:
            num = _conv(children[0])
            den = _conv(children[1])
            return r'\frac{' + num + '}{' + den + '}'
        return ""

    if tag == 'msup':  # степень
        if len(children) >= 2:
            base = _conv(children[0])
            sup = _conv(children[1])
            return base + '^{' + sup + '}'
        return ""

    if tag == 'msub':  # индекс
        if len(children) >= 2:
            base = _conv(children[0])
            sub = _conv(children[1])
            return base + '_{' + sub + '}'
        return ""

    if tag == 'msubsup':  # индекс и степень
        if len(children) >= 3:
            base = _conv(children[0])
            sub = _conv(children[1])
            sup = _conv(children[2])
            return base + '_{' + sub + '}^{' + sup + '}'
        return ""

    if tag == 'msqrt':  # корень
        return r'\sqrt{' + "".join(_conv(c) for c in children) + '}'

    if tag == 'mroot':
        if len(children) >= 2:
            return r'\sqrt[' + _conv(children[1]) + ']{' + _conv(children[0]) + '}'
        return ""

    if tag == 'mover':  # надстрочный знак (вектор!)
        if len(children) >= 2:
            base = _conv(children[0])
            over_el = children[1]
            over_text = over_el.get_text() if isinstance(over_el, Tag) else str(over_el)
            if '\u2192' in over_text or '→' in over_text:
                return r'\vec{' + base + '}'
            if '\u00af' in over_text or '\u0305' in over_text:  # черта
                return r'\overline{' + base + '}'
            if '^' in over_text or '\u005e' in over_text:
                return r'\hat{' + base + '}'
            return base
        return ""

    if tag == 'munder':
        if len(children) >= 2:
            base = _conv(children[0])
            under = children[1]
            under_text = under.get_text() if isinstance(under, Tag) else str(under)
            # munder со стрелкой над дельтой — частный случай Δs
            if '\u2206' in under_text or '∆' in under_text:
                inner = "".join(_conv(c) for c in children[0:1])
                return r'\Delta ' + _conv(children[1]) if False else base
            return base
        return ""

    if tag == 'mfenced':  # скобки
        opening = el.get('open', '(')
        closing = el.get('close', ')')
        inner = "".join(_conv(c) for c in children)
        op_map = {'[': r'\left[', '(': r'\left(', '{': r'\left\{', '|': r'\left|'}
        cl_map = {']': r'\right]', ')': r'\right)', '}': r'\right\}', '|': r'\right|'}
        return op_map.get(opening, r'\left(') + inner + cl_map.get(closing, r'\right)')

    # fallback — собираем детей
    return "".join(_conv(c) for c in children)


def _sym(t):
    """Переменная — возможно греческая буква."""
    for k, v in ENTITY_MAP.items():
        if k == t and k not in ('\u2192',):
            return v
    # кириллические единицы измерения
    if t in ('м', 'с', 'кг', 'Н', 'Дж'):
        return r'\text{' + t + '}'
    return t


def _op(t):
    """Оператор."""
    m = {
        '=': ' = ', '+': ' + ', '-': ' - ', '−': ' - ',
        '·': r' \cdot ', '×': r' \times ', '/': '/',
        '∆': r'\Delta ', 'Δ': r'\Delta ',
        '∑': r'\sum ', '∫': r'\int ',
        '≈': r' \approx ', '≤': r' \leq ', '≥': r' \geq ',
        '→': '', '(': '(', ')': ')',
    }
    if t in m:
        return m[t]
    for k, v in ENTITY_MAP.items():
        if k == t:
            return v
    return t


def mathml_to_latex(mathml_str: str) -> str:
    """Главная функция: строка MathML → строка LaTeX."""
    try:
        soup = BeautifulSoup(mathml_str, "html.parser")
        math = soup.find("math")
        if not math:
            return ""
        latex = _conv(math)
        # чистим лишние пробелы
        latex = re.sub(r'\s+', ' ', latex).strip()
        return latex
    except Exception as e:
        return f"% ошибка: {e}"


if __name__ == "__main__":
    # Тесты на реальных формулах из 4.html
    tests = [
        '<math><mover><mi>s</mi><mo>→</mo></mover><mo>=</mo><msub><mover><mi>r</mi><mo>→</mo></mover><mn>2</mn></msub><mo>-</mo><msub><mover><mi>r</mi><mo>→</mo></mover><mn>1</mn></msub></math>',
        '<math><mi>v</mi><mo>=</mo><mfrac><mi>l</mi><mi>t</mi></mfrac></math>',
        '<math><mfenced open="[" close="]"><mover><mi>a</mi><mo>→</mo></mover></mfenced><mo>=</mo><mfrac><mi>м</mi><msup><mi>с</mi><mn>2</mn></msup></mfrac></math>',
    ]
    for t in tests:
        print("MathML:", t[:60])
        print("LaTeX: ", mathml_to_latex(t))
        print()
