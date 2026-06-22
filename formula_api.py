"""
Конвертация формул в LaTeX через Claude API (по промпту пользователя).
Берёт MathML/текст формулы → отдаёт чистый LaTeX.
Кэширует результаты в formula_cache.json чтобы не дёргать API повторно.
"""
import os
import json
import hashlib
from pathlib import Path

try:
    import anthropic
    HAS_ANTHROPIC = True
except ImportError:
    HAS_ANTHROPIC = False

CACHE_FILE = Path(__file__).parent / "formula_cache.json"

# Промпт пользователя для конвертации формул
SYSTEM_PROMPT = """Ты конвертируешь формулы в LaTeX. Правила:

- Выводи ТОЛЬКО код LaTeX, без пояснений, без тройных кавычек, без слова latex — только саму формулу одной строкой
- Используй \\text{} для обычного текста внутри формул
- Для химических уравнений используй \\xrightarrow{t^\\circ} для стрелок с условиями, \\uparrow и \\downarrow для газов и осадков
- Для русских/казахских слов внутри формул используй \\text{}
- Дроби — \\frac{}{}, для вложенных дробей — \\dfrac{}{}, корни — \\sqrt{}, индексы — _{}, степени — ^{}
- Тригонометрические функции на русский манер: \\tg, \\ctg
- Пробелы между блоками: \\qquad для большого, \\quad для среднего
- Для обратимых реакций используй \\rightleftharpoons
- Степени окисления пишутся как ^{+2}, ^{-4} и т.д.
- Векторы — \\overrightarrow{}, модули вектора — |\\overrightarrow{}|
- Для пояснительного текста внутри формулы (например "или", "и", "т. е.", "отсюда") используй \\text{}
- Системы уравнений с фигурной скобкой слева — \\left\\{\\begin{aligned}...\\end{aligned}\\right.
- Десятичные числа в русском формате — через {,}, например 0{,}5
- Единицы измерения внутри формул — через \\text{}
- Текст подписей к формулам внутри индексов — через \\text{}"""


def _load_cache():
    if CACHE_FILE.exists():
        try:
            return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_cache(cache):
    try:
        CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=2),
                              encoding="utf-8")
    except Exception:
        pass


_cache = _load_cache()


def mathml_to_latex_api(mathml_str: str, api_key: str = None,
                        model: str = "claude-opus-4-8") -> str:
    """
    Конвертирует MathML/текст формулы в LaTeX через Claude API.
    Кэширует по хэшу. Возвращает LaTeX-строку или None при ошибке.
    """
    if not mathml_str or not mathml_str.strip():
        return None

    # Ключ кэша
    key = hashlib.md5(mathml_str.encode("utf-8")).hexdigest()
    if key in _cache:
        return _cache[key]

    if not HAS_ANTHROPIC:
        return None

    api_key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return None

    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(mathml_str, "html.parser")
        math_el = soup.find("math")
        readable = math_el.get_text(" ") if math_el else mathml_str

        client = anthropic.Anthropic(api_key=api_key)
        msg = client.messages.create(
            model=model,
            max_tokens=500,
            system=SYSTEM_PROMPT,
            messages=[{
                "role": "user",
                "content": (
                    "Сконвертируй эту формулу в LaTeX. "
                    "Вот её MathML-представление:\n\n" + mathml_str +
                    "\n\nА вот как она читается: " + readable
                )
            }]
        )
        latex = "".join(
            block.text for block in msg.content if hasattr(block, "text")
        ).strip()

        # чистим если ИИ всё же обернул в кавычки
        latex = latex.replace("```latex", "").replace("```", "").strip()

        if latex:
            _cache[key] = latex
            _save_cache(_cache)
            return latex
    except Exception as e:
        print(f"  [API формул] ошибка: {e}")
        return None

    return None
