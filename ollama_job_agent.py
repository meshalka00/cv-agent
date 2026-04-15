"""
Ollama Job Agent
Читает вакансию → анализирует → спрашивает про пробелы → пишет адаптированное CV + сопроводительное письмо
Использует локальную Ollama (llama3.1:8b) — без API ключей
"""

import sys
import re
import os
import requests
from bs4 import BeautifulSoup
from datetime import datetime

# ── Paths ─────────────────────────────────────────────────────────────────────

CV_RMD_PATH = os.path.expanduser(
    "~/Desktop/Jobs/Идеальное резюме/CV_Meshalkin_3.Rmd"
)
OUTPUT_DIR = os.path.expanduser("~/Desktop/CV Agent")

# ── Ollama config ─────────────────────────────────────────────────────────────

OLLAMA_URL = "http://localhost:11434/api/chat"
MODEL = "llama3.1:8b"

# ── Load CV ───────────────────────────────────────────────────────────────────

def load_cv() -> tuple:
    """Загружает CV из Rmd файла. Возвращает (rmd_full, plain_text)."""
    if not os.path.exists(CV_RMD_PATH):
        print(f"Ошибка: CV файл не найден: {CV_RMD_PATH}")
        sys.exit(1)
    with open(CV_RMD_PATH, "r", encoding="utf-8") as f:
        rmd = f.read()
    plain = rmd_to_plain(rmd)
    return rmd, plain

def rmd_to_plain(rmd: str) -> str:
    """Убирает YAML, LaTeX команды и R-чанки — оставляет читаемый текст для анализа."""
    # Убрать YAML frontmatter (между ---)
    text = re.sub(r"^---[\s\S]+?---\n", "", rmd, count=1)
    # Убрать R-чанки ```{r ... }``` ... ```
    text = re.sub(r"```\{r[\s\S]*?```", "", text)
    # Убрать HTML-комментарии
    text = re.sub(r"<!--[\s\S]*?-->", "", text)
    # Убрать LaTeX окружения \begin{...}...\end{...}
    text = re.sub(r"\\begin\{[^}]+\}[\s\S]*?\\end\{[^}]+\}", _clean_tabular, text)
    # Убрать оставшиеся LaTeX команды с аргументами \cmd{text} → text
    text = re.sub(r"\\[a-zA-Z]+\*?\{([^}]*)\}", r"\1", text)
    # Убрать LaTeX команды без аргументов
    text = re.sub(r"\\[a-zA-Z]+\*?", " ", text)
    # Убрать LaTeX спецсимволы
    text = re.sub(r"[\\{}\[\]$&]", " ", text)
    # Схлопнуть лишние пробелы
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    return text.strip()

def _clean_tabular(match):
    r"""Из tabularx вытаскивает только текст внутри \item{}."""
    content = match.group(0)
    items = re.findall(r"\\item\s+(.*?)(?=\\item|\\end|$)", content, re.DOTALL)
    if items:
        return "\n".join(f"- {i.strip()}" for i in items)
    # fallback: просто убрать LaTeX
    text = re.sub(r"\\[a-zA-Z]+\*?\{([^}]*)\}", r"\1", content)
    text = re.sub(r"\\[a-zA-Z]+\*?", " ", text)
    return text

# ── Fetch job description ─────────────────────────────────────────────────────

def fetch_job(url: str) -> tuple:
    """Скачивает вакансию. Возвращает (job_text, company, job_title)."""
    headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
    company, job_title = "", ""
    try:
        try:
            resp = requests.get(url, headers=headers, timeout=15)
            html_content = resp.text
        except Exception as ssl_err:
            if "SSL" in str(ssl_err) or "ssl" in str(ssl_err).lower():
                # Fallback: fetch via system curl which uses OS-level OpenSSL
                import subprocess as _sp
                result = _sp.run(
                    ["curl", "-s", "-L", "--max-time", "15",
                     "-A", headers["User-Agent"], url],
                    capture_output=True, timeout=20,
                )
                if result.returncode != 0 or not result.stdout:
                    raise
                html_content = result.stdout.decode("latin-1", errors="replace")
            else:
                raise
        soup = BeautifulSoup(html_content, "html.parser")

        # ── Извлекаем компанию и должность ──
        # LinkedIn: title обычно "Job Title at Company | LinkedIn"
        page_title = soup.find("title")
        if page_title:
            t = page_title.get_text(strip=True)
            # "Working Student CRM Marketing at IU International University | LinkedIn"
            m = re.match(r"^(.+?)\s+at\s+(.+?)\s*[|\-–]", t)
            if m:
                job_title = m.group(1).strip()
                company   = m.group(2).strip()

        # LinkedIn CSS селекторы как fallback
        if not company:
            for sel in [".job-details-jobs-unified-top-card__company-name",
                        ".topcard__org-name-link", "[data-tracking-control-name='public_jobs_topcard-org-name']"]:
                el = soup.select_one(sel)
                if el:
                    company = el.get_text(strip=True)
                    break
        if not job_title:
            for sel in [".job-details-jobs-unified-top-card__job-title",
                        ".topcard__title", "h1.top-card-layout__title"]:
                el = soup.select_one(sel)
                if el:
                    job_title = el.get_text(strip=True)
                    break

        # Generic fallback: look for h1/h2 that likely contains job title
        if not job_title:
            for tag in soup.find_all(["h1", "h2"]):
                t = tag.get_text(strip=True)
                # Skip navigation headers, pick first substantive heading
                if len(t) > 10 and not any(skip in t.lower() for skip in [
                        "navigation", "suche", "startseite", "karriere", "menu", "header"]):
                    job_title = t[:80]
                    break

        # Generic fallback for company: og:site_name or domain name
        if not company:
            og = soup.find("meta", property="og:site_name")
            if og and og.get("content"):
                company = og["content"]
            else:
                from urllib.parse import urlparse as _up
                domain = _up(url).netloc
                # Strip www. and TLD to get readable company name
                parts = domain.lstrip("www.").split(".")
                if parts:
                    company = parts[0].replace("-", " ").title()

        # ── Извлекаем текст вакансии ──
        job_text = ""
        for selector in [".show-more-less-html__markup", ".description__text", ".job-description"]:
            el = soup.select_one(selector)
            if el:
                job_text = el.get_text(separator="\n", strip=True)[:4000]
                break
        if not job_text:
            best = ""
            for div in soup.find_all(["div", "section", "article"]):
                text = div.get_text(separator=" ", strip=True)
                if 300 < len(text) < 8000 and len(text) > len(best):
                    best = text
            job_text = best[:4000]

        return job_text, company, job_title

    except Exception as e:
        return f"Ошибка загрузки: {e}", "", ""

def sanitize_folder_name(name: str) -> str:
    """Делает строку безопасной для имени папки/файла."""
    name = re.sub(r'[<>:"/\\|?*]', "", name)   # запрещённые символы
    name = re.sub(r"\s+", " ", name).strip()
    return name[:60]  # ограничиваем длину

# ── Ollama client ─────────────────────────────────────────────────────────────

def ollama(messages: list) -> str:
    """Отправляет запрос в Ollama и возвращает текст ответа."""
    payload = {
        "model": MODEL,
        "messages": messages,
        "stream": False,
        "options": {"temperature": 0.3}
    }
    try:
        resp = requests.post(OLLAMA_URL, json=payload, timeout=300)
        resp.raise_for_status()
        return resp.json()["message"]["content"]
    except requests.exceptions.ConnectionError:
        print("\nОшибка: Ollama не запущена. Запустите: ollama serve")
        sys.exit(1)
    except Exception as e:
        print(f"\nОшибка Ollama: {e}")
        sys.exit(1)

# ── Helpers ───────────────────────────────────────────────────────────────────

def extract_section(text: str, header: str) -> str:
    """Вытаскивает секцию из ответа модели. Поддерживает разные форматы заголовков."""
    h = re.escape(header)
    # Граница конца секции: следующий ## заголовок (с любым числом пустых строк перед ним) или конец текста
    end = r"(?=\n\s*#{1,3}\s+[A-Z]|\Z)"
    patterns = [
        rf"##\s+\*{{0,2}}{h}\*{{0,2}}\s*\n(.*?){end}",   # ## MATCH SCORE
        rf"\*{{2}}{h}\*{{2}}[:\s]*\n(.*?){end}",           # **MATCH SCORE**
        rf"^{h}[:\s]*\n(.*?){end}",                        # MATCH SCORE: (начало строки)
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.DOTALL | re.IGNORECASE | re.MULTILINE)
        if match:
            return match.group(1).strip()
    return ""

def parse_gaps(analysis: str) -> list:
    """Парсит CRITICAL и MODERATE пробелы из анализа."""
    section = extract_section(analysis, "GAPS & RISKS")
    if not section:
        return []
    gaps = []
    for line in section.splitlines():
        line = line.strip()
        if re.search(r"\[(CRITICAL|MODERATE)\]", line, re.IGNORECASE):
            clean = re.sub(r"^[-*•]\s*", "", line)
            clean = re.sub(r"\[CRITICAL\]|\[MODERATE\]", "", clean, flags=re.IGNORECASE).strip()
            description = clean.split(" — ")[0].strip() if " — " in clean else clean
            if description:
                gaps.append(description)
    return gaps

def collect_additions(gaps: list) -> dict:
    """Интерактивный CLI-опрос по каждому пробелу (на русском)."""
    if '--auto' in sys.argv:
        return {}
    if not gaps:
        return {}
    print("\n" + "─" * 50)
    print("Дополни резюме")
    print("─" * 50)
    print("Нашёл пробелы относительно вакансии. Опиши свой опыт на русском —")
    print("модель переведёт и впишет в CV. Enter чтобы пропустить.\n")

    additions = {}
    for gap in gaps:
        print(f"Пробел: {gap}")
        user_input = input("Твой опыт: ").strip()
        if user_input:
            additions[gap] = user_input
        print()
    return additions

# ── Prompts ───────────────────────────────────────────────────────────────────

def analyze(job_text: str, cv_plain: str) -> str:
    """Промпт 1: анализ соответствия."""
    print("  Шаг 1/3: анализирую соответствие CV вакансии...", end="", flush=True)
    messages = [
        {
            "role": "system",
            "content": "You are a strict, honest career coach. You give direct, specific feedback without sugarcoating."
        },
        {
            "role": "user",
            "content": f"""Analyze how well Ivan's CV matches this job. Use EXACTLY the headers shown below — no other formatting.

CV:
{cv_plain}

JOB DESCRIPTION:
{job_text}

Your response must follow this EXACT format. Copy the headers exactly as shown:

## MATCH SCORE
72
Breakdown: Ivan has strong data skills and Python/R experience that match the analytics requirements. However, he lacks direct work experience in a research role and his German is only B1.

## KEY REQUIREMENTS
1. Python/data analysis — core skill for this role
2. SQL proficiency — needed for database queries
3. Statistical modelling — required for research tasks
4. German B2+ — needed for team communication
5. Research experience — role involves independent research

## GAPS & RISKS
- [CRITICAL] No formal research internship experience — hiring managers will prefer candidates with prior research roles
- [MODERATE] German only B1 — may struggle in German-only team meetings
- [MINOR] No experience with specific tool X — mentioned in job but not required

## STRENGTHS
- R and Python skills directly match the data analysis requirements
- Academic background in quantitative methods is highly relevant
- CRM analytics at Tomoru shows real-world data work

---

Now write the ACTUAL analysis for Ivan's CV and the job description above. Follow the same format exactly.

## MATCH SCORE"""
        }
    ]
    # Модель продолжает с "## MATCH SCORE" — дописываем заголовок обратно если его нет
    raw = ollama(messages)
    if re.search(r"##\s*MATCH SCORE", raw, re.IGNORECASE):
        result = raw  # модель сама написала заголовок
    else:
        result = "## MATCH SCORE\n" + raw
    print(" готово")
    return result

def tailor_cv(job_text: str, analysis: str, additions: dict, cv_rmd: str) -> str:
    """Промпт 2: адаптированное CV — модифицированный Rmd с сохранением LaTeX структуры."""
    print("  Шаг 2/3: генерирую адаптированное CV...", end="", flush=True)

    additions_text = ""
    if additions:
        additions_text = (
            "\nADDITIONAL EXPERIENCE IN RUSSIAN — translate to English and incorporate into the CV:\n"
        )
        for gap, exp in additions.items():
            additions_text += f"- Regarding '{gap}': {exp}\n"

    messages = [
        {
            "role": "system",
            "content": (
                "You are a professional CV writer who works with R Markdown (.Rmd) files. "
                "You modify text content while preserving all LaTeX commands and formatting exactly."
            )
        },
        {
            "role": "user",
            "content": f"""Below is Ivan's CV as an R Markdown (.Rmd) file that compiles to a PDF via LaTeX.
Modify it to better match the target job.

JOB DESCRIPTION:
{job_text}

ANALYSIS — what to emphasise and what gaps to address:
{analysis}
{additions_text}

RULES — follow these exactly:
1. Output the COMPLETE .Rmd file from --- to the last line
2. Keep ALL LaTeX commands, YAML header, \\begin{{tabularx}}, \\item, \\textbf, \\textcolor etc. UNCHANGED
3. Only change the actual text content inside commands (the words inside \\item, profile paragraph, skill names)
4. In the Profile section: rewrite to target this specific role
5. In Technical Skills: put job-relevant skills first
6. In Experience/Leadership \\item bullets: reframe wording to highlight relevance to this job
7. If additional experience was provided: add it as new \\item bullets in the most relevant section
8. Do NOT add or remove LaTeX environments — only change text inside existing ones
9. Do NOT invent new facts — only use content from the original CV and the additional experience provided

Output ONLY the complete .Rmd file. No explanations before or after.

ORIGINAL CV (.Rmd):
{cv_rmd}"""
        }
    ]
    result = ollama(messages)
    print(" готово")

    # Убедиться что вывод начинается с ---
    if not result.strip().startswith("---"):
        # Модель могла добавить текст перед файлом — обрезаем
        match = re.search(r"^---", result, re.MULTILINE)
        if match:
            result = result[match.start():]
    return result

def cover_letter(job_text: str, analysis: str) -> str:
    """Промпт 3: сопроводительное письмо."""
    print("  Шаг 3/3: пишу сопроводительное письмо...", end="", flush=True)
    gaps_section = extract_section(analysis, "GAPS & RISKS")

    messages = [
        {
            "role": "system",
            "content": "You are a professional cover letter writer. You write concise, human, compelling cover letters."
        },
        {
            "role": "user",
            "content": f"""Write a cover letter in English for Ivan Meshalkin applying to this job.

CV SUMMARY:
Ivan Meshalkin — M.A. Sociology student at Uni Mannheim (Quantitative Methods & Computational Social Science, 2024–2027).
Skills: R (advanced), Python (pandas, automation), SQL, NLP, API integration, Google Apps Script.
Experience: B2B Sales Consultant at Tomoru (8 deals/day, 30% revenue growth), Student Council Chair (5000+ attendees), Treasurer (Google Sheets automation).

JOB DESCRIPTION:
{job_text}

GAPS TO ACKNOWLEDGE (pick the strongest one, frame it positively):
{gaps_section}

RULES:
- Maximum 250 words
- Do NOT start with "I am writing to apply..." or any generic opener
- BANNED phrases (do not use any of these or paraphrases): "shape the future of", "shaping the future", "I would love to", "I'd love to", "I am excited to", "I'm excited to", "please feel free to contact me", "I look forward to hearing from you", "I am passionate about"
- Open with a SPECIFIC hook: name one concrete thing from the job description (a specific technology, a named project, a specific challenge) and link it to ONE specific thing Ivan did (with a number)
- Body: mention 2-3 concrete achievements with numbers from the CV summary
- Acknowledge ONE gap in one sentence, framed as a concrete learning plan ("I plan to close this gap by...")
- Final sentence: a direct call to action, e.g. "I would welcome a 30-minute call to discuss how I can contribute to [specific project/goal from the job]"
- Sound like a real human who actually read the posting, not a template

Output ONLY the cover letter text. No subject line, no date, no headers."""
        }
    ]
    result = ollama(messages)
    print(" готово")
    return result

# ── Save outputs ──────────────────────────────────────────────────────────────

def save_outputs(analysis: str, cv_rmd: str, letter: str,
                 job_url: str, company: str, job_title: str) -> tuple:
    """Создаёт папку Company — Job Title и сохраняет три файла."""
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    # Имя подпапки
    company_s   = sanitize_folder_name(company)   if company   else "Unknown Company"
    job_title_s = sanitize_folder_name(job_title) if job_title else "Position"
    folder_name = f"{company_s} — {job_title_s}"
    job_dir = os.path.join(OUTPUT_DIR, folder_name)

    # Если папка уже есть (повторный запуск) — добавляем время
    if os.path.exists(job_dir):
        timestamp = datetime.now().strftime("%H%M")
        job_dir = f"{job_dir} ({timestamp})"

    os.makedirs(job_dir, exist_ok=True)

    analysis_path = os.path.join(job_dir, "analysis.txt")
    cv_path       = os.path.join(job_dir, "CV_Ivan_Meshalkin.Rmd")
    letter_path   = os.path.join(job_dir, "cover_letter.txt")

    with open(analysis_path, "w", encoding="utf-8") as f:
        f.write(f"Job: {job_url}\nCompany: {company}\nPosition: {job_title}\n{'='*50}\n\n{analysis}")

    with open(cv_path, "w", encoding="utf-8") as f:
        f.write(cv_rmd)

    with open(letter_path, "w", encoding="utf-8") as f:
        f.write(letter)

    return cv_path, letter_path, analysis_path, job_dir

# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    print("\nOllama Job Agent")
    print("=" * 50)
    print(f"Модель: {MODEL}")
    print(f"CV: {CV_RMD_PATH}")
    print(f"Вывод: {OUTPUT_DIR}")

    # Загружаем CV
    cv_rmd, cv_plain = load_cv()
    print(f"\nCV загружено ({len(cv_rmd)} символов)")

    # Получаем URL или текст вакансии
    auto_mode = '--auto' in sys.argv
    url_args = [a for a in sys.argv[1:] if not a.startswith('--')]
    if url_args:
        source = url_args[0]
    elif not auto_mode:
        source = input("\nВставьте URL вакансии или текст описания:\n> ").strip()
    else:
        print("--auto: URL не передан, завершение.")
        sys.exit(1)

    job_url = source if source.startswith("http") else "(текст напрямую)"
    company, job_title = "", ""

    if source.startswith("http"):
        print("\nЗагружаю вакансию...")
        job_text, company, job_title = fetch_job(source)
        if not job_text or job_text.startswith("Ошибка"):
            print("Не удалось загрузить страницу. Вставьте текст вакансии вручную:")
            job_text = input("> ").strip()
    else:
        job_text = source

    if len(job_text) < 100:
        print("Слишком мало текста. Попробуйте ещё раз.")
        sys.exit(1)

    # Если компанию не удалось определить — спросить у пользователя (или использовать дефолт в --auto)
    if not company:
        company = "Unknown" if auto_mode else (input("Название компании (для имени папки): ").strip() or "Unknown")
    if not job_title:
        job_title = "Position" if auto_mode else (input("Должность (для имени папки): ").strip() or "Position")

    print(f"\nВакансия: {job_title} @ {company} ({len(job_text)} символов)")
    print("\nАнализирую...\n")

    # Шаг 1: анализ
    analysis = analyze(job_text, cv_plain)

    # Показываем match score и gaps
    score_section = extract_section(analysis, "MATCH SCORE")
    gaps_section = extract_section(analysis, "GAPS & RISKS")

    print("\n" + "=" * 50)
    if score_section or gaps_section:
        print("MATCH SCORE")
        print(score_section or "—")
        print("\nGAPS & RISKS")
        print(gaps_section or "—")
    else:
        # Парсинг не сработал — показываем весь ответ
        print("Анализ (сырой вывод модели):")
        print(analysis)
    print("=" * 50)

    # Интерактивный сбор дополнительного опыта
    gaps = parse_gaps(analysis)
    additions = collect_additions(gaps)

    print("\nГенерирую документы...\n")

    # Шаг 2: адаптированный Rmd
    tailored_rmd = tailor_cv(job_text, analysis, additions, cv_rmd)

    # Шаг 3: сопроводительное письмо
    letter = cover_letter(job_text, analysis)

    # Сохраняем
    cv_path, letter_path, analysis_path, job_dir = save_outputs(
        analysis, tailored_rmd, letter, job_url, company, job_title
    )

    print("\n" + "=" * 50)
    print(f"Готово! Папка: {job_dir}")
    print("  analysis.txt")
    print("  CV_Ivan_Meshalkin.Rmd")
    print("  cover_letter.txt")
    print("=" * 50)

    print("\nСОПРОВОДИТЕЛЬНОЕ ПИСЬМО:\n")
    print(letter)

if __name__ == "__main__":
    main()
