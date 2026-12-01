from aiogram import Router, types
from aiogram.filters import CommandStart

router = Router()


@router.message(CommandStart())
async def start_handler(message: types.Message):
    await message.answer(
        "Привет! Я SoundCloud Бот для скачивания музыки! 🎵\n\n"
        "Отправь мне ссылку на композицию SoundCloud, "
        "и я попробую получить информацию о ней."
    )


@router.message()
async def message_handler(message: types.Message):
    if message.text:
        await message.answer(
            "Я получил твоё сообщение!\n"
            "Пока я умею только принимать текст и команду /start."
        )