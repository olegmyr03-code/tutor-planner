"""Работа с базой данных SQLite для планировщика занятий репетитора.

Модель данных (см. README.md):
- Students: id, name, subject, contact, rate
- Lessons: id, student_id, date, time, status, note

Правила:
- База tutor_planner.db создаётся автоматически при первом запуске.
- Занятия не удаляются физически — только меняют статус.
- Все даты хранятся в формате ISO (YYYY-MM-DD), время — HH:MM.
"""

from __future__ import annotations

import os
import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

# Имя файла БД можно переопределить в .env (DB_NAME=...),
# по умолчанию — локальный файл рядом с db.py.
DB_NAME = os.getenv("DB_NAME", "tutor_planner.db")
DB_PATH = Path(__file__).resolve().parent / DB_NAME

# Допустимые статусы занятия
STATUSES = ("planned", "completed", "canceled")

# Палитра цветов учеников (приятные, контрастные на белом фоне)
PALETTE = [
    "#FF6B6B", "#4ECDC4", "#45B7D1", "#FFA07A", "#98D8C8",
    "#F7DC6F", "#BB8FCE", "#85C1E2", "#F1948A", "#82E0AA",
    "#F8C471", "#AED6F1",
]


def random_color() -> str:
    """Случайный цвет из палитры."""
    return random.choice(PALETTE)


def _is_hex_color(value: str) -> bool:
    """Проверка формата #RRGGBB."""
    if not value or len(value) != 7 or not value.startswith("#"):
        return False
    return all(c in "0123456789abcdefABCDEF" for c in value[1:])


class DBError(Exception):
    """Сбой обращения к базе (в отличие от ошибки валидации — ValueError).

    Функции ниже ловят sqlite3.Error и поднимают DBError,
    чтобы UI показал st.error вместо трейсбека.
    """

_SCHEMA = """
CREATE TABLE IF NOT EXISTS Students (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    name    TEXT    NOT NULL,
    subject TEXT    NOT NULL DEFAULT '',
    contact TEXT    NOT NULL DEFAULT '',
    rate    REAL    NOT NULL DEFAULT 0,
    color   TEXT    NOT NULL DEFAULT ''   -- HEX #RRGGBB из PALETTE
);

CREATE TABLE IF NOT EXISTS Lessons (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    date       TEXT    NOT NULL,           -- YYYY-MM-DD
    time       TEXT    NOT NULL,           -- HH:MM
    status     TEXT    NOT NULL DEFAULT 'planned'
               CHECK (status IN ('planned', 'completed', 'canceled')),
    note       TEXT    NOT NULL DEFAULT '',
    FOREIGN KEY (student_id) REFERENCES Students (id)
);

CREATE INDEX IF NOT EXISTS idx_lessons_date ON Lessons (date);
"""


# --- Подключение и инициализация -----------------------------------------

def get_connection() -> sqlite3.Connection:
    """Открыть соединение с БД (строки в виде sqlite3.Row)."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    """Создать таблицы (если нет) и прогнать миграции."""
    with get_connection() as conn:
        conn.executescript(_SCHEMA)
    migrate_add_color()


def migrate_add_color() -> None:
    """Миграция: добавить Students.color и заполнить цвета существующим.

    Идемпотентна: если поле уже есть и у всех учеников задан цвет —
    повторный вызов ничего не меняет.
    """
    with get_connection() as conn:
        columns = [
            row[1] for row in conn.execute("PRAGMA table_info(Students)")
        ]
        if "color" not in columns:
            # у существующей таблицы нет колонки — добавляем
            conn.execute(
                "ALTER TABLE Students ADD COLUMN "
                "color TEXT NOT NULL DEFAULT ''"
            )
        # ученики без цвета (в т.ч. только что добавленные колонкой)
        without_color = conn.execute(
            "SELECT id FROM Students WHERE color IS NULL OR color = ''"
        ).fetchall()
        for row in without_color:
            conn.execute(
                "UPDATE Students SET color = ? WHERE id = ?",
                (random_color(), row["id"]),
            )


# --- Ученики --------------------------------------------------------------

def list_students() -> list[dict]:
    """Список всех учеников (по имени)."""
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM Students ORDER BY name").fetchall()
    return [dict(row) for row in rows]


def get_student(student_id: int) -> dict | None:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM Students WHERE id = ?", (student_id,)
        ).fetchone()
    return dict(row) if row else None


def add_student(name: str, subject: str = "", contact: str = "",
                rate: float = 0.0, color: str | None = None) -> int:
    """Добавить ученика. Имя обязательно. Ставка не отрицательная.

    color — HEX #RRGGBB; если не задан — случайный из PALETTE.
    """
    name = (name or "").strip()
    if not name:
        raise ValueError("Имя ученика обязательно")
    if rate < 0:
        raise ValueError("Ставка не может быть отрицательной")
    if color is None:
        color = random_color()
    elif not _is_hex_color(color):
        raise ValueError("Цвет должен быть в формате #RRGGBB")

    try:
        with get_connection() as conn:
            cur = conn.execute(
                "INSERT INTO Students (name, subject, contact, rate, color) "
                "VALUES (?, ?, ?, ?, ?)",
                (name, subject.strip(), contact.strip(), float(rate), color),
            )
            return cur.lastrowid
    except sqlite3.Error as exc:
        raise DBError(f"Не удалось сохранить ученика: {exc}") from exc


def update_student(student_id: int, name: str, subject: str,
                   contact: str, rate: float) -> None:
    """Обновить данные ученика."""
    name = (name or "").strip()
    if not name:
        raise ValueError("Имя ученика обязательно")
    if rate < 0:
        raise ValueError("Ставка не может быть отрицательной")

    try:
        with get_connection() as conn:
            conn.execute(
                "UPDATE Students SET name = ?, subject = ?, contact = ?, "
                "rate = ? WHERE id = ?",
                (name, subject.strip(), contact.strip(), float(rate),
                 student_id),
            )
    except sqlite3.Error as exc:
        raise DBError(f"Не удалось обновить ученика: {exc}") from exc


# --- Занятия --------------------------------------------------------------

def add_lesson(student_id: int, lesson_date: date, lesson_time: str,
               note: str = "") -> int:
    """Создать занятие. Ученик и дата/время обязательны."""
    if not student_id:
        raise ValueError("Выберите ученика")
    if lesson_date is None:
        raise ValueError("Укажите дату занятия")
    if not lesson_time:
        raise ValueError("Укажите время занятия")

    try:
        if not get_student(student_id):
            raise ValueError("Ученик не найден")
        with get_connection() as conn:
            cur = conn.execute(
                "INSERT INTO Lessons (student_id, date, time, status, note) "
                "VALUES (?, ?, ?, 'planned', ?)",
                (student_id, lesson_date.isoformat(), str(lesson_time),
                 (note or "").strip()),
            )
            return cur.lastrowid
    except sqlite3.Error as exc:
        raise DBError(f"Не удалось сохранить занятие: {exc}") from exc


def update_lesson(lesson_id: int, *, lesson_date: date | None = None,
                  lesson_time: str | None = None,
                  student_id: int | None = None,
                  note: str | None = None) -> None:
    """Обновить отдельные поля занятия (перенос, заметка, ученик)."""
    fields, values = [], []
    if lesson_date is not None:
        fields.append("date = ?")
        values.append(lesson_date.isoformat())
    if lesson_time:
        fields.append("time = ?")
        values.append(str(lesson_time))
    if student_id:
        if not get_student(student_id):
            raise ValueError("Ученик не найден")
        fields.append("student_id = ?")
        values.append(student_id)
    if note is not None:
        fields.append("note = ?")
        values.append(note.strip())
    if not fields:
        return

    values.append(lesson_id)
    try:
        with get_connection() as conn:
            conn.execute(
                f"UPDATE Lessons SET {', '.join(fields)} WHERE id = ?",
                values,
            )
    except sqlite3.Error as exc:
        raise DBError(f"Не удалось обновить занятие: {exc}") from exc


def set_lesson_status(lesson_id: int, status: str) -> None:
    """Сменить статус занятия (без физического удаления)."""
    if status not in STATUSES:
        raise ValueError(f"Недопустимый статус: {status}")
    try:
        with get_connection() as conn:
            conn.execute(
                "UPDATE Lessons SET status = ? WHERE id = ?",
                (status, lesson_id),
            )
    except sqlite3.Error as exc:
        raise DBError(f"Не удалось изменить статус: {exc}") from exc


def get_lesson(lesson_id: int) -> dict | None:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT l.*, s.name AS student_name, s.rate AS rate, "
            "s.color AS color "
            "FROM Lessons l JOIN Students s ON s.id = l.student_id "
            "WHERE l.id = ?",
            (lesson_id,),
        ).fetchone()
    return dict(row) if row else None


# --- Неделя (понедельник — первый день) -----------------------------------

def week_bounds(anchor: date) -> tuple[date, date]:
    """Границы недели для даты: (понедельник, воскресенье)."""
    monday = anchor - timedelta(days=anchor.weekday())
    return monday, monday + timedelta(days=6)


def lessons_for_week(monday: date) -> list[dict]:
    """Все занятия недели (пн–вс) с именем и ставкой ученика."""
    sunday = monday + timedelta(days=6)
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT l.*, s.name AS student_name, s.rate AS rate, "
            "s.color AS color "
            "FROM Lessons l JOIN Students s ON s.id = l.student_id "
            "WHERE l.date BETWEEN ? AND ? "
            "ORDER BY l.date, l.time",
            (monday.isoformat(), sunday.isoformat()),
        ).fetchall()
    return [dict(row) for row in rows]


def week_summary(monday: date) -> tuple[int, int, int, float]:
    """Итог недели.

    Возвращает (всего занятий, из них к проведению,
    из них отменённых, сумма к оплате).

    Всего — включая отменённые (они видны и помечены).
    К проведению — статусы completed и planned.
    Сумма = количество к проведению × ставка ученика,
    отменённые в сумму не входят.
    """
    lessons = lessons_for_week(monday)
    active = [l for l in lessons if l["status"] in ("completed", "planned")]
    canceled = [l for l in lessons if l["status"] == "canceled"]
    # ставка ученика приходит из JOIN Students (lessons_for_week)
    paid = sum((l["rate"] or 0.0) for l in active)
    return len(lessons), len(active), len(canceled), paid


# --- Точка входа ----------------------------------------------------------

if __name__ == "__main__":
    init_db()
    print(f"База создана: {DB_PATH}")
