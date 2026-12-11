"""Планировщик занятий репетитора — интерфейс (Streamlit).

Логика и работа с БД — в db.py. Здесь только UI.
"""

from __future__ import annotations

import html
import logging
import os
from datetime import date, timedelta

import streamlit as st
from dotenv import load_dotenv

# Секреты и настройки — только в .env (правило 6 из AGENTS.md).
# Загружаем ДО import db: db.py читает DB_NAME из окружения.
load_dotenv()

import db  # noqa: E402

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

st.set_page_config(
    page_title="Планировщик репетитора",
    layout="wide",
    page_icon="📚",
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
DAY_ABBR = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]

# --- Мобильная вёрстка ----------------------------------------------------
# Streamlit 1.68 не отдаёт ширину экрана в Python (st.context без viewport),
# поэтому проверка ширины < 600px выполняется в браузере через CSS
# media query: на телефоне колонки складываются в одну, кнопки становятся
# крупнее, формы занимают всю ширину.
MOBILE_CSS = """
<style>
  /* Заголовок дня: на десктопе компактный (Пн 07.12),
     на мобильном — полный (Понедельник, 07.12.2026) */
  .day-head { font-size: 1.05rem; margin: 0.3rem 0 0.2rem; }
  .day-head .d-full { display: none; }

  @media (max-width: 600px) {
    .day-head .d-full { display: inline; }
    .day-head .d-short { display: none; }

    /* Все колонки складываются в одну (дни недели, навигация,
       кнопки действий в карточке, кнопки в формах) */
    [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
      flex: 1 1 100% !important;
      width: 100% !important;
      max-width: 100% !important;
      min-width: 0 !important;
      margin-bottom: 0.5rem;
    }

    /* Крупные кнопки под палец: на всю ширину, высота >= 48px */
    [data-testid="stButton"] > button {
      width: 100%;
      min-height: 48px;
      font-size: 17px;
      padding: 8px 14px;
    }

    /* Формы добавления — на всю ширину; поля 16px, чтобы iOS Safari
       не зумил при фокусе */
    [data-testid="stForm"] { width: 100%; }
    [data-testid="stForm"] input,
    [data-testid="stForm"] textarea,
    [data-testid="stForm"] [role="combobox"],
    [data-testid="stTextInput"] input,
    [data-testid="stTextArea"] textarea {
      font-size: 16px !important;
      min-height: 44px;
    }
  }
</style>
"""
st.markdown(MOBILE_CSS, unsafe_allow_html=True)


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


def _try_db(op, *args, **kwargs) -> bool:
    """Выполнить операцию с БД без трейсбека в интерфейсе.

    ValueError — ошибка валидации, показываем её текст как есть;
    всё остальное (сбой БД, диск, права) — общий текст st.error.
    """
    try:
        op(*args, **kwargs)
        return True
    except ValueError as exc:
        st.error(str(exc))
    except Exception:
        st.error("Не удалось сохранить данные. Попробуйте ещё раз.")
    return False


def _generate_hw(topic: str) -> str:
    """Короткое домашнее задание от ИИ по теме урока.

    Импорт openai ленивый: без установленного пакета или при сбое
    сеть исключение поднимется сюда и будет поймано вызывающим кодом.
    """
    from openai import OpenAI

    client = OpenAI(api_key=OPENAI_API_KEY)
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {
                "role": "user",
                "content": (
                    f"Ты репетитор. На основе темы урока '{topic}' "
                    "предложи короткое домашнее задание (3-5 пунктов). "
                    "Формат: список."
                ),
            }
        ],
        temperature=0.7,
        max_tokens=500,
    )
    return (response.choices[0].message.content or "").strip()


def _show_ai_error(exc: Exception) -> None:
    """Понятное сообщение об ошибке ИИ; детали — в лог сервера."""
    logging.getLogger(__name__).exception("Сбой генерации ДЗ: %s", exc)
    status = getattr(exc, "status_code", None)
    if status == 401:
        st.error("Неверный OPENAI_API_KEY в файле .env.")
    elif status == 403:
        st.error(
            "OpenAI недоступен из вашего региона. Добавьте HTTPS_PROXY "
            "в .env или укажите OPENAI_BASE_URL для другого провайдера."
        )
    elif status == 429:
        st.error("Лимит запросов к ИИ исчерпан. Попробуйте позже.")
    else:
        st.error("Не удалось получить ответ от ИИ. Попробуйте ещё раз.")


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
    if total_count == 0:
        st.info("На этой неделе занятий нет. Создайте первое!")

    students = db.list_students()
    if not students:
        st.info("Добавьте первого ученика, чтобы начать планировать занятия")
        return

    # --- Новое занятие ---
    # clear_on_submit убран: поля переживают отправку — это нужно для
    # подтверждения «дата в прошлом» (п.3) и чтобы ошибки валидации
    # не стирали введённые данные.
    with st.expander("➕ Новое занятие"):
        with st.form("new_lesson"):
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
                student = students[int(student_idx) - 1]
                if (
                    lesson_date < date.today()
                    and not st.session_state.get("confirm_past_lesson")
                ):
                    # Дата в прошлом: сначала предупреждение,
                    # повторное нажатие «Добавить» подтверждает
                    st.warning("Дата занятия в прошлом. Вы уверены?")
                    st.session_state["confirm_past_lesson"] = True
                else:
                    st.session_state["confirm_past_lesson"] = False
                    if _try_db(
                        db.add_lesson,
                        student_id=student["id"],
                        lesson_date=lesson_date,
                        lesson_time=lesson_time.strftime("%H:%M"),
                        note=note,
                    ):
                        st.success(
                            f"Занятие добавлено: {student['name']}, "
                            f"{lesson_date.strftime('%d.%m')} "
                            f"{lesson_time.strftime('%H:%M')}"
                        )
                        st.rerun()  # неделя перечитывается — занятие сразу видно

    # --- Дни недели: на десктопе 7 колонок (горизонтально),
    # на мобильном (< 600px) CSS складывает колонки в один столбец,
    # и дни идут один под другим ---
    day_cols = st.columns(7)
    for i, col in enumerate(day_cols):
        day = monday + timedelta(days=i)
        day_lessons = sorted(
            [l for l in lessons if l["date"] == day.isoformat()],
            key=lambda l: (l["time"] or "", l["student_name"]),
        )

        with col:
            st.markdown(
                f"<div class='day-head'>"
                f"<span class='d-short'><b>"
                f"{DAY_ABBR[i]} {day.strftime('%d.%m')}</b></span>"
                f"<span class='d-full'><b>"
                f"{DAY_NAMES[i]}, {day.strftime('%d.%m.%Y')}</b></span>"
                f"</div>",
                unsafe_allow_html=True,
            )
            if not day_lessons:
                st.caption("Нет занятий")
            for lesson in day_lessons:
                _render_lesson_card(lesson)


def _color_dot(color: str | None, muted: bool = False) -> str:
    """Цветной кружок ученика (HEX из Students.color)."""
    if not color or len(color) != 7 or not color.startswith("#"):
        color = "#B0B0B0"
    opacity = " opacity:.45;" if muted else ""
    return (
        "<span style='display:inline-block; width:10px; height:10px; "
        f"border-radius:50%; background:{color}; margin-right:6px;{opacity}'"
        " aria-hidden='true'></span>"
    )


def _render_lesson_card(lesson: dict) -> None:
    """Карточка занятия в дне недели."""
    status = lesson["status"]
    canceled = status == "canceled"
    title = (
        f"{lesson['time']} {lesson['student_name']} "
        f"{STATUS_LABELS[status]}"
    )
    with st.expander(title):
        dot = _color_dot(lesson.get("color"), muted=canceled)
        # --- Визуальное отличие отменённых: серый фон + зачёркнутый текст ---
        if canceled:
            st.markdown(
                "<div style='background:#f0f0f0; color:#9e9e9e; "
                "padding:6px 10px; border-radius:6px; "
                "text-decoration:line-through;'>"
                f"{lesson['time']} · {dot}"
                f"{html.escape(lesson['student_name'])} · (отменено)"
                "</div>",
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                f"{dot}<span style='color:#666; font-size:0.9em;'>"
                f"{html.escape(lesson['student_name'])} · "
                f"ставка {lesson['rate']:.0f}</span>",
                unsafe_allow_html=True,
            )

        # --- Заметка: есть — показываем, нет — курсивом-заглушка ---
        note = (lesson["note"] or "").strip()
        if note:
            with st.expander("👁 Заметка"):
                st.write(note)
        else:
            st.markdown("*Заметка не добавлена*")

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
            if _try_db(db.set_lesson_status, lesson["id"], new_status):
                st.rerun()

        # --- Кнопки действий (вне формы) ---
        col_note, col_move, col_cancel = st.columns(3)
        with col_note:
            if st.button("✏️ Редактировать заметку", key=f"note_{lesson['id']}"):
                st.session_state[f"show_note_{lesson['id']}"] = True
                # поле формы: значение по умолчанию = текущая заметка
                st.session_state[f"note_input_{lesson['id']}"] = (
                    lesson["note"] or ""
                )
        with col_move:
            if st.button("Перенести", key=f"move_{lesson['id']}"):
                st.session_state[f"show_reschedule_{lesson['id']}"] = True
        with col_cancel:
            if not canceled and st.button(
                "Отменить", key=f"cancel_{lesson['id']}"
            ):
                if _try_db(db.set_lesson_status, lesson["id"], "canceled"):
                    st.rerun()

        # --- Inline-форма заметки + ИИ-генерация ДЗ ---
        if st.session_state.get(f"show_note_{lesson['id']}"):
            note_key = f"note_input_{lesson['id']}"
            draft_key = f"ai_draft_{lesson['id']}"

            # Результат ИИ приходит с прошлого рерана и должен попасть
            # в поле ДО создания виджета — иначе Streamlit запретит
            # менять state уже отрисованного text_area.
            if draft_key in st.session_state:
                st.session_state[note_key] = st.session_state.pop(draft_key)

            with st.form(f"note_form_{lesson['id']}"):
                note_value = st.text_area(
                    "Заметка: что прошли на уроке, домашнее задание",
                    key=note_key,
                    height=120,
                )
                col_save, col_back = st.columns(2)
                with col_save:
                    note_saved = st.form_submit_button("Сохранить заметку")
                with col_back:
                    note_discarded = st.form_submit_button("Отмена")
                ai_generate = st.form_submit_button(
                    "✨ Сгенерировать ДЗ с помощью ИИ"
                )

            if ai_generate:
                topic = (st.session_state.get(note_key) or "").strip()
                if not OPENAI_API_KEY:
                    st.warning(
                        "Добавьте OPENAI_API_KEY в файл .env "
                        "для использования ИИ"
                    )
                elif not topic:
                    st.warning("Сначала напишите тему урока в заметке.")
                else:
                    try:
                        with st.spinner("ИИ генерирует домашнее задание…"):
                            st.session_state[draft_key] = _generate_hw(topic)
                    except Exception as exc:
                        _show_ai_error(exc)
                    else:
                        st.rerun()
            elif note_discarded:
                st.session_state[f"show_note_{lesson['id']}"] = False
                st.rerun()
            elif note_saved:
                if _try_db(db.update_lesson, lesson["id"], note=note_value):
                    st.session_state[f"show_note_{lesson['id']}"] = False
                    st.success("Заметка сохранена.")
                    st.rerun()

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
                    if _try_db(
                        db.update_lesson,
                        lesson["id"],
                        lesson_date=move_date,
                        lesson_time=move_time.strftime("%H:%M"),
                    ):
                        st.session_state[f"show_reschedule_{lesson['id']}"] = False
                        st.success(
                            f"Перенесено: {move_date.strftime('%d.%m')} "
                            f"{move_time.strftime('%H:%M')}"
                        )
                        st.rerun()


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
            if _try_db(db.add_student, name, subject, contact, rate):
                st.success("Ученик добавлен.")
                st.rerun()

    if not students:
        st.info("Добавьте первого ученика, чтобы начать планировать занятия")
        return

    # Список учеников: HTML-таблица с цветными чипами —
    # st.dataframe не умеет рисовать HEX-цвета в ячейках.
    header = (
        "<tr style='text-align:left; color:#888; font-size:0.85em;'>"
        "<th>Имя</th><th>Предмет</th><th>Контакт</th>"
        "<th style='text-align:right;'>Ставка</th></tr>"
    )
    rows = []
    for s in students:
        color = s["color"] or "#CCCCCC"
        cell = "padding:7px 8px; border-top:1px solid #eee;"
        rows.append(
            "<tr>"
            f"<td style='{cell}'><span style='display:inline-block; "
            f"width:12px; height:12px; border-radius:4px; "
            f"background:{color}; margin-right:8px; "
            f"vertical-align:middle;'></span>"
            f"<b>{html.escape(s['name'])}</b></td>"
            f"<td style='{cell}'>{html.escape(s['subject'] or '—')}</td>"
            f"<td style='{cell}'>{html.escape(s['contact'] or '—')}</td>"
            f"<td style='{cell} text-align:right;'>{s['rate']:.0f}</td>"
            "</tr>"
        )
    st.markdown(
        "<div style='overflow-x:auto;'>"
        "<table style='width:100%; border-collapse:collapse;'>"
        f"{header}{''.join(rows)}</table></div>",
        unsafe_allow_html=True,
    )


# --- Навигация ------------------------------------------------------------

page = st.radio("Раздел", ["Неделя", "Ученики"], horizontal=True)

if page == "Неделя":
    render_week()
else:
    render_students()
