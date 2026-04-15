"""
Job Application Agent
Читает вакансию → анализирует → пишет сопроводительное письмо под CV Ивана
"""

import os
import sys
import requests
from bs4 import BeautifulSoup
import anthropic

# ── Config ────────────────────────────────────────────────────────────────────

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")

CV = """
IVAN MESHALKIN — Working Student / Research & Analytics
Karlsruhe, Germany | meshala321@gmail.com

EDUCATION
- M.A. Sociology, Quantitative Methods & Computational Social Science — Uni Mannheim (2024–2027), GPA 2.1
- B.A. Sociology, Methodology of Social Research — Moscow State University (2017–2021)

SKILLS
- Python (pandas, requests, BeautifulSoup, automation), R (tidyverse, regression, NLP), SQL
- Google Apps Script, Excel VBA, API integration
- Figma, Canva, CRM, Notion, SMM
- Languages: Russian (native), English (C1), German (B1)

EXPERIENCE
- B2B Sales Consultant @ Tomoru (2022–2023): closed 8 deals/day, CRM analytics, 30% revenue growth
- Student Council Chair @ MSU (2018–2022): led events 5000+ people, automated Gmail outreach
- Chief Treasurer @ MSU Sailing Club (2018–2022): built automated donation tracking in Google Sheets

PROJECTS
- Job scraper: парсит LinkedIn/StepStone, фильтрует по языку, пишет в Google Sheets, уведомления в Telegram
- Строит AI-автоматизации и агентов с помощью Claude, Python, n8n
"""

# ── Fetch job description ─────────────────────────────────────────────────────

def fetch_job(url: str) -> str:
    """Скачивает описание вакансии по URL."""
    headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
    try:
        resp = requests.get(url, headers=headers, timeout=15)
        soup = BeautifulSoup(resp.text, "html.parser")
        # LinkedIn
        for selector in [".show-more-less-html__markup", ".description__text", ".job-description"]:
            el = soup.select_one(selector)
            if el:
                return el.get_text(separator="\n", strip=True)[:4000]
        # Общий fallback — самый длинный div
        best = ""
        for div in soup.find_all(["div", "section", "article"]):
            text = div.get_text(separator=" ", strip=True)
            if 300 < len(text) < 8000 and len(text) > len(best):
                best = text
        return best[:4000]
    except Exception as e:
        return f"Ошибка загрузки: {e}"

# ── Agent ─────────────────────────────────────────────────────────────────────

def analyze_job(job_text: str) -> dict:
    """Анализирует вакансию и генерирует сопроводительное письмо через Claude."""
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

    prompt = f"""You are a career coach helping Ivan Meshalkin apply for working student positions in Germany.

Here is Ivan's CV:
{CV}

Here is the job description:
{job_text}

Please do the following:

1. MATCH SCORE (0–100): How well does Ivan match this role?
2. KEY REQUIREMENTS: List the top 5 requirements from the job.
3. IVAN'S STRENGTHS: Which parts of his CV are most relevant?
4. GAPS: What's missing or could be improved for this application?
5. COVER LETTER: Write a professional cover letter in English (max 250 words) tailored to this specific job. Mention specific skills and experiences from his CV that match the role. Sound human and motivated, not generic.

Format your response with clear headers for each section."""

    message = client.messages.create(
        model="claude-opus-4-6",
        max_tokens=1500,
        messages=[{"role": "user", "content": prompt}]
    )

    return {
        "analysis": message.content[0].text,
        "tokens_used": message.usage.input_tokens + message.usage.output_tokens
    }

# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    if not ANTHROPIC_API_KEY:
        print("❌ Нет ANTHROPIC_API_KEY. Добавьте в .env файл или переменные окружения.")
        sys.exit(1)

    print("\n🤖 Job Application Agent")
    print("=" * 50)

    # Получаем URL или текст вакансии
    if len(sys.argv) > 1:
        source = sys.argv[1]
    else:
        source = input("\nВставьте URL вакансии или текст описания:\n> ").strip()

    if source.startswith("http"):
        print(f"\n📥 Загружаю вакансию...")
        job_text = fetch_job(source)
        if not job_text or job_text.startswith("Ошибка"):
            print("⚠️  Не удалось загрузить. Вставьте текст вакансии вручную:")
            job_text = input("> ").strip()
    else:
        job_text = source

    if len(job_text) < 100:
        print("❌ Слишком мало текста.")
        sys.exit(1)

    print(f"\n🧠 Анализирую вакансию ({len(job_text)} символов)...")
    result = analyze_job(job_text)

    print("\n" + "=" * 50)
    print(result["analysis"])
    print("=" * 50)
    print(f"\n💰 Потрачено токенов: {result['tokens_used']} (~${result['tokens_used'] * 0.000015:.4f})")

    # Сохраняем результат
    output_file = "last_cover_letter.txt"
    with open(output_file, "w") as f:
        f.write(result["analysis"])
    print(f"💾 Сохранено в {output_file}")

if __name__ == "__main__":
    main()
