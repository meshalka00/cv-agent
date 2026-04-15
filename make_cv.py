#!/usr/bin/env python3
"""
make_cv.py — ручной запуск генерации заявок из Google Sheets.

Читает листы 'linkedin' и 'linkedin_promoted' в таблице 'Job Tracker'.
Для каждой вакансии со статусом "норм" в колонке G:
  1. Берёт URL из колонки E
  2. Запускает ollama_job_agent.py --auto <URL>
  3. Меняет статус на "cv готов"

Запуск: python make_cv.py
"""

import subprocess
import sys
import os
import gspread

# ── Config ────────────────────────────────────────────────────────────────────

SERVICE_ACCOUNT = os.path.join(os.path.dirname(__file__), "service_account.json")
SPREADSHEET_NAME = "Job Tracker"
SHEETS = ["linkedin", "linkedin_promoted"]
COL_URL    = 5   # E (1-based)
COL_STATUS = 7   # G (1-based)
STATUS_TODO = "норм"
STATUS_DONE = "cv готов"

AGENT = os.path.join(os.path.dirname(__file__), "ollama_job_agent.py")

# ── Подключение к Sheets ──────────────────────────────────────────────────────

print("Подключаюсь к Google Sheets...")
gc = gspread.service_account(filename=SERVICE_ACCOUNT)
sh = gc.open(SPREADSHEET_NAME)

# ── Собрать все вакансии со статусом "норм" ───────────────────────────────────

jobs = []  # (worksheet, row_index, url, title)

for sheet_name in SHEETS:
    try:
        ws = sh.worksheet(sheet_name)
    except gspread.exceptions.WorksheetNotFound:
        print(f"  Лист '{sheet_name}' не найден — пропускаю")
        continue

    rows = ws.get_all_values()
    for i, row in enumerate(rows[1:], start=2):  # пропускаем заголовок
        status = row[COL_STATUS - 1].strip() if len(row) >= COL_STATUS else ""
        if status.lower() != STATUS_TODO.lower():
            continue
        url = row[COL_URL - 1].strip() if len(row) >= COL_URL else ""
        if not url.startswith("http"):
            print(f"  [{sheet_name}] строка {i}: нет URL — пропускаю")
            continue
        title = row[4].strip() if len(row) > 4 else ""  # col E обычно title, но у нас E=url
        # Попробуем взять title из col A или соседних
        title = row[0].strip() if row else f"строка {i}"
        jobs.append((ws, i, url, title, sheet_name))

if not jobs:
    print(f"\nНет вакансий со статусом '{STATUS_TODO}' ни в одном листе.")
    sys.exit(0)

print(f"\nНайдено {len(jobs)} вакансий для обработки:\n")
for _, row_i, url, title, sheet in jobs:
    print(f"  [{sheet}] строка {row_i}: {url}")

print()

# ── Генерировать заявки ───────────────────────────────────────────────────────

ok = 0
failed = 0

for ws, row_i, url, title, sheet_name in jobs:
    print(f"{'─'*60}")
    print(f"[{sheet_name}] строка {row_i}")
    print(f"URL: {url}\n")

    result = subprocess.run(
        [sys.executable, AGENT, "--auto", url],
        cwd=os.path.dirname(AGENT),
    )

    if result.returncode == 0:
        # Обновить статус в таблице
        ws.update_cell(row_i, COL_STATUS, STATUS_DONE)
        print(f"\n✓ Готово — статус обновлён на '{STATUS_DONE}'")
        ok += 1
    else:
        print(f"\n✗ Ошибка (exit {result.returncode}) — статус не изменён")
        failed += 1

# ── Итог ──────────────────────────────────────────────────────────────────────

print(f"\n{'='*60}")
print(f"Готово: {ok}   Ошибок: {failed}")
print(f"Результаты: ~/Desktop/CV Agent/")
