import asyncio
import logging
import os
import sqlite3
from pathlib import Path

from aiogram import Bot, Dispatcher, F, Router
from aiogram.enums import ParseMode
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

try:
    from dotenv import load_dotenv
    load_dotenv()  # подтягивает .env при локальном запуске; на Railway не нужен
except ImportError:
    pass

# =========================
#         НАСТРОЙКИ
# =========================
BOT_TOKEN = os.environ["BOT_TOKEN"]

# OWNER_IDS: один или несколько id через запятую, например "111111,222222"
OWNER_IDS = [
    int(x.strip()) for x in os.environ["OWNER_IDS"].split(",") if x.strip()
]

# Имя, которое видит спрашивающий в приветствии, например "Asya Chinnova"
OWNER_NAME = os.environ.get("OWNER_NAME", "владельцу")

DB_PATH = Path(__file__).parent / "anon_bot.db"

logging.basicConfig(level=logging.INFO)
router = Router()


# =========================
#           БАЗА
# =========================
def db_connect():
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id INTEGER,
            asker_id INTEGER
        )
        """
    )
    conn.commit()
    return conn


def save_question(owner_id: int, asker_id: int) -> int:
    conn = db_connect()
    cur = conn.execute(
        "INSERT INTO questions (owner_id, asker_id) VALUES (?, ?)",
        (owner_id, asker_id),
    )
    conn.commit()
    question_id = cur.lastrowid
    conn.close()
    return question_id


def get_question(question_id: int):
    conn = db_connect()
    row = conn.execute(
        "SELECT owner_id, asker_id FROM questions WHERE id = ?",
        (question_id,),
    ).fetchone()
    conn.close()
    return row  # (owner_id, asker_id) или None


# =========================
#         СОСТОЯНИЯ
# =========================
class AnswerState(StatesGroup):
    waiting_for_answer = State()


# =========================
#         ХЭНДЛЕРЫ
# =========================
@router.message(CommandStart())
async def cmd_start(message: Message):
    if message.from_user.id in OWNER_IDS:
        await message.answer(
            "Привет! Это твой бот анонимных вопросов.\n\n"
            "Просто перешли ссылку на бота своим подписчикам — всё, что "
            "тебе напишут, будет приходить сюда анонимно.\n"
            "Чтобы ответить — нажми кнопку «Ответить ✍️» под сообщением."
        )
    else:
        await message.answer(
            f"Привет! Напиши прямо сюда в бота сообщение — оно анонимно "
            f"отправится к {OWNER_NAME} 🕵️\n"
            "Отправитель не будет раскрыт."
        )


@router.callback_query(F.data.startswith("reply:"))
async def on_reply_button(callback: CallbackQuery, state: FSMContext):
    question_id = int(callback.data.split(":")[1])
    row = get_question(question_id)

    if not row or callback.from_user.id != row[0]:
        await callback.answer("Этот вопрос уже не активен.", show_alert=True)
        return

    await state.set_state(AnswerState.waiting_for_answer)
    await state.update_data(question_id=question_id)

    await callback.answer()
    await callback.message.answer("Напиши ответ следующим сообщением 👇")


@router.message(AnswerState.waiting_for_answer)
async def send_answer(message: Message, state: FSMContext):
    data = await state.get_data()
    question_id = data.get("question_id")
    row = get_question(question_id) if question_id else None

    if not row:
        await message.answer("Не нашёл, кому отвечать — попробуй ещё раз через кнопку «Ответить».")
        await state.clear()
        return

    owner_id, asker_id = row

    try:
        await message.bot.copy_message(
            chat_id=asker_id,
            from_chat_id=message.chat.id,
            message_id=message.message_id,
        )
        await message.answer("Ответ отправлен ✅")
    except Exception as e:
        logging.exception(e)
        await message.answer("Не удалось отправить ответ — возможно, пользователь заблокировал бота.")

    await state.clear()


@router.message(F.from_user.id.in_(OWNER_IDS))
async def owner_other_messages(message: Message):
    await message.answer(
        "Это твои личные сообщения в боте. Чтобы ответить на вопрос — "
        "нажми кнопку «Ответить ✍️» под нужным сообщением."
    )


@router.message()
async def relay_question(message: Message):
    """Любой, кто не владелец, пишет боту — сообщение анонимно уходит всем владельцам"""
    delivered = False
    for owner_id in OWNER_IDS:
        try:
            question_id = save_question(owner_id, message.from_user.id)

            await message.bot.send_message(
                chat_id=owner_id,
                text="📩 <b>Получено сообщение!</b>",
                parse_mode=ParseMode.HTML,
            )
            await message.bot.copy_message(
                chat_id=owner_id,
                from_chat_id=message.chat.id,
                message_id=message.message_id,
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[
                        [InlineKeyboardButton(text="Ответить ✍️", callback_data=f"reply:{question_id}")]
                    ]
                ),
            )
            delivered = True
        except Exception as e:
            logging.exception(e)

    if delivered:
        await message.answer("Готово! Сообщение отправлено анонимно ✅")
    else:
        await message.answer("Не удалось отправить сообщение, попробуй позже.")


# =========================
#           ЗАПУСК
# =========================
async def main():
    bot = Bot(token=BOT_TOKEN)
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
