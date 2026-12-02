from aiogram import Router, types
from aiogram.filters import CommandStart
from bot.services.link_validator import is_valid_soundcloud_url
from aiogram.types import FSInputFile

from bot.services.sc_downloader import (
    download_track,
    TrackDownloadUnavailableError,
    SoundCloudDownloadError,
)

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
        await message.answer("Пожалуйста, отправь текстовое сообщение.")
        return

    text = message.text.strip()

    if not is_valid_soundcloud_url(text):
        await message.answer(
            "Это не похоже на корректную ссылку SoundCloud."
        )
        return

    await message.answer("Получаю аудиофайл... 🎵")

    audio = None

    try:
        audio = await download_track(text)

        await message.answer_audio(
            audio=FSInputFile(audio.path),
            title=audio.title,
            performer=audio.artist,
        )

    except TrackDownloadUnavailableError as exc:
        await message.answer(str(exc))

    except SoundCloudDownloadError as exc:
        await message.answer(str(exc))

    finally:
        if audio is not None:
            audio.cleanup()
