from aiogram import Router, types
from aiogram.filters import CommandStart
from bot.services.link_validator import is_valid_soundcloud_url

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
    if not message.text:
        await message.answer("Будь другом, отправь текстовое сообщение.")
        return

    text = message.text.strip()

    if is_valid_soundcloud_url(text):
        await message.answer(
            "Ссылка SoundCloud распознана! 🎶\n"
            "Получаю информацию о треке. 💤"
        )
    else:
        await message.answer(
            "Это не похоже на корректную ссылку релиза на SoundCloud.😲\n"
            "Отправь ссылку вида https://soundcloud.com/твойлюбимыйисполнитель/отпадныйтрек"
        )
