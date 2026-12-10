"""Планировщик занятий репетитора — интерфейс (Streamlit).

Логика и работа с БД — в db.py. Здесь только UI.
"""

from __future__ import annotations

import html
from datetime import date, timedelta

import streamlit as st

import db

st.set_page_config(
    page_title="Планировщик занятий репетитора",
    page_icon="📚",
    layout="wide",
)

db.init_db()

STATUS_LABELS = {
    "planned": "🔵 запланировано",
    "completed": "✅ проведено",
    "canceled": "❌ (отменено)",
}

# Порядок недели начинается с понедельника (правило 1 из AGENTS.md)
DAY_NAMES = [
    "Понедельник",
    "Вторник",
    "Среда",
    "Четверг",
    "Пятница",
    "Суббота",
    "Воскресенье",
]


# --- Утилиты UI -----------------------------------------------------------

def _week_offset() -> int:
    """Смещение текущей недели относительно сегодня (хранится в session)."""
    if "week_offset" not in st.session_state:
        st.session_state.week_offset = 0
    return st.session_state.week_offset


def _current_monday() -> date:
    today = date.today()
    return today - timedelta(days=today.weekday()) + timedelta(
        days=7 * _week_offset()
    )


def _plural(n: int, one: str, few: str, many: str) -> str:
    """Склонение существительного: 1 занятие, 2 занятия, 5 занятий."""
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


# --- Экран: неделя --------------------------------------------------------

def render_week() -> None:
    monday = _current_monday()
    sunday = monday + timedelta(days=6)

    col_prev, col_title, col_next = st.columns([1, 6, 1])
    with col_prev:
        if st.button("← Пред. неделя"):
            st.session_state.week_offset -= 1
            st.rerun()
    with col_title:
        st.subheader(
            f"📅 {monday.strftime('%d.%m')} – {sunday.strftime('%d.%m.%Y')}"
        )
    with col_next:
        if st.button("След. неделя →"):
            st.session_state.week_offset += 1
            st.rerun()

    if st.button("Сегодня"):
        st.session_state.week_offset = 0
        st.rerun()

    lessons = db.lessons_for_week(monday)
    total_count, active_count, canceled_count, paid = db.week_summary(monday)
    total_part = f"**{total_count}** {_plural(total_count, 'занятие', 'занятия', 'занятий')}"
    if canceled_count:
        total_part += f" (**{canceled_count}** отменено)"
    st.info(
        f"Итог недели: {total_part}, "
        f"к проведению **{active_count}**, "
        f"к оплате **{paid:.0f}**"
    )

    students = db.list_students()
    if not students:
        st.warning("Сначала добавьте учеников во вкладке «Ученики».")
        return

    # --- Новое занятие ---
    with st.expander("➕ Новое занятие"):
        with st.form("new_lesson", clear_on_submit=True):
            names = ["— выберите ученика —"] + [
                f"{s['name']} ({s['subject']})" for s in students
            ]
            # options — int, чтобы selectbox возвращал индекс, а не строку
            student_idx = st.selectbox(
                "Ученик *",
                range(len(names)),
                format_func=lambda i: names[i],
            )
            lesson_date = st.date_input("Дата *", value=monday)
            lesson_time = st.time_input("Время *", value=None)
            note = st.text_area("Заметка (что прошли, ДЗ)",
                                placeholder="необязательно")
            submitted = st.form_submit_button("Добавить")

        if submitted:
            # Валидация (правило 4 из AGENTS.md) — конкретные сообщения
            if student_idx == 0:
                st.error("Выберите ученика из списка.")
            elif lesson_date is None:
                st.error("Укажите дату занятия.")
            elif lesson_time is None:
                st.error("Укажите время начала занятия.")
            else:
                try:
                    student = students[int(student_idx) - 1]
                    db.add_lesson(
                        student_id=student["id"],
                        lesson_date=lesson_date,
                        lesson_time=lesson_time.strftime("%H:%M"),
                        note=note,
                    )
                    st.success(
                        f"Занятие добавлено: {student['name']}, "
                        f"{lesson_date.strftime('%d.%m')} "
                        f"{lesson_time.strftime('%H:%M')}"
                    )
                    st.rerun()  # неделя перечитывается — занятие сразу видно
                except ValueError as exc:
                    st.error(str(exc))

    # --- Дни недели: день за днём, понедельник → воскресенье ---
    for i in range(7):
        day = monday + timedelta(days=i)
        day_lessons = sorted(
            [l for l in lessons if l["date"] == day.isoformat()],
            key=lambda l: (l["time"] or "", l["student_name"]),
        )

        st.markdown(f"### {DAY_NAMES[i]}, {day.strftime('%d.%m.%Y')}")

        if not day_lessons:
            st.caption("Нет занятий")
        for lesson in day_lessons:
            _render_lesson_card(lesson)

        st.divider()


def _render_lesson_card(lesson: dict) -> None:
    """Карточка занятия в дне недели."""
    status = lesson["status"]
    canceled = status == "canceled"
    title = (
        f"{lesson['time']} {lesson['student_name']} "
        f"{STATUS_LABELS[status]}"
    )
    with st.expander(title):
        # --- Визуальное отличие отменённых: серый фон + зачёркнутый текст ---
        if canceled:
            st.markdown(
                "<div style='background:#f0f0f0; color:#9e9e9e; "
                "padding:6px 10px; border-radius:6px; "
                "text-decoration:line-through;'>"
                f"{lesson['time']} · {html.escape(lesson['student_name'])} "
                f"· (отменено)"
                "</div>",
                unsafe_allow_html=True,
            )
        else:
            st.caption(
                f"{lesson['student_name']} · ставка {lesson['rate']:.0f}"
            )

        # --- Существующая заметка (п.5: показ под информацией о занятии) ---
        note = (lesson["note"] or "").strip()
        if note:
            with st.expander("📝 Заметка"):
                st.write(note)

        # --- Основная форма: статус (заметка редактируется кнопкой) ---
        with st.form(f"lesson_{lesson['id']}"):
            new_status = st.selectbox(
                "Статус",
                db.STATUSES,
                index=db.STATUSES.index(status),
                format_func=lambda s: STATUS_LABELS[s],
            )
            saved = st.form_submit_button("Сохранить")

        if saved and new_status != status:
            try:
                db.set_lesson_status(lesson["id"], new_status)
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))

        # --- Кнопки действий (вне формы) ---
        col_note, col_move, col_cancel = st.columns(3)
        with col_note:
            if st.button("📝 Заметка", key=f"note_{lesson['id']}"):
                st.session_state[f"show_note_{lesson['id']}"] = True
        with col_move:
            if st.button("Перенести", key=f"move_{lesson['id']}"):
                st.session_state[f"show_reschedule_{lesson['id']}"] = True
        with col_cancel:
            if not canceled and st.button(
                "Отменить", key=f"cancel_{lesson['id']}"
            ):
                db.set_lesson_status(lesson["id"], "canceled")
                st.rerun()

        # --- Inline-форма заметки (п.2, п.4) ---
        if st.session_state.get(f"show_note_{lesson['id']}"):
            with st.form(f"note_form_{lesson['id']}"):
                note_value = st.text_area(
                    "Заметка: что прошли на уроке, домашнее задание",
                    value=lesson["note"],
                    height=120,
                )
                col_save, col_back = st.columns(2)
                with col_save:
                    note_saved = st.form_submit_button("Сохранить заметку")
                with col_back:
                    note_discarded = st.form_submit_button("Отмена")

            if note_discarded:
                st.session_state[f"show_note_{lesson['id']}"] = False
                st.rerun()
            if note_saved:
                try:
                    db.update_lesson(lesson["id"], note=note_value)
                    st.session_state[f"show_note_{lesson['id']}"] = False
                    st.success("Заметка сохранена.")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))

        # --- Inline-форма переноса ---
        if st.session_state.get(f"show_reschedule_{lesson['id']}"):
            with st.form(f"reschedule_{lesson['id']}"):
                move_date = st.date_input(
                    "Новая дата", value=date.fromisoformat(lesson["date"])
                )
                move_time = st.time_input(
                    "Новое время",
                    value=(_parse_time(lesson["time"])
                           if lesson["time"] else None),
                )
                col_ok, col_back = st.columns(2)
                with col_ok:
                    confirmed = st.form_submit_button("Подтвердить перенос")
                with col_back:
                    discarded = st.form_submit_button("Отмена")

            if discarded:
                st.session_state[f"show_reschedule_{lesson['id']}"] = False
                st.rerun()
            if confirmed:
                if move_date is None:
                    st.error("Укажите новую дату занятия.")
                elif move_time is None:
                    st.error("Укажите новое время занятия.")
                else:
                    try:
                        db.update_lesson(
                            lesson["id"],
                            lesson_date=move_date,
                            lesson_time=move_time.strftime("%H:%M"),
                        )
                        st.session_state[f"show_reschedule_{lesson['id']}"] = False
                        st.success(
                            f"Перенесено: {move_date.strftime('%d.%m')} "
                            f"{move_time.strftime('%H:%M')}"
                        )
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))


def _parse_time(value: str):
    from datetime import time as dt_time

    hh, mm = value.split(":")
    return dt_time(int(hh), int(mm))


# --- Экран: ученики -------------------------------------------------------

def render_students() -> None:
    students = db.list_students()

    with st.expander("➕ Новый ученик"):
        with st.form("new_student", clear_on_submit=True):
            name = st.text_input("Имя *")
            subject = st.text_input("Предмет")
            contact = st.text_input("Контакт (телефон/telegram)")
            rate = st.number_input("Ставка за занятие", min_value=0.0,
                                   step=100.0)
            submitted = st.form_submit_button("Добавить")
        if submitted:
            try:
                db.add_student(name, subject, contact, rate)
                st.success("Ученик добавлен.")
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))

    if not students:
        st.caption("Учеников пока нет.")
        return

    st.dataframe(
        [
            {
                "Имя": s["name"],
                "Предмет": s["subject"],
                "Контакт": s["contact"],
                "Ставка": s["rate"],
            }
            for s in students
        ],
        width="stretch",
        hide_index=True,
    )


# --- Навигация ------------------------------------------------------------

page = st.radio("Раздел", ["Неделя", "Ученики"], horizontal=True)

if page == "Неделя":
    render_week()
else:
    render_students()
