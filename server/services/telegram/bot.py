"""python-telegram-bot long polling, run as a background task so bot errors never stop FastAPI."""
import asyncio
import logging

from server.core.config import settings
from server.services.telegram.handlers import COMMANDS, process_simulated_command

logger = logging.getLogger("server.services.telegram.bot")

DUPLICATE_ALBUM = "duplicate_album_ignored"


async def start_telegram_polling_safe(stop_event: asyncio.Event) -> None:
    if not settings.TELEGRAM_BOT_TOKEN:
        logger.info("TELEGRAM_BOT_TOKEN not set; bot polling disabled.")
        return
    try:
        from telegram import Update
        from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters
    except ImportError:
        logger.warning("python-telegram-bot is not installed; bot polling disabled.")
        return

    async def reply(update: Update, text: str) -> None:
        try:
            await update.message.reply_markdown(text)
        except Exception:
            await update.message.reply_text(text)

    async def on_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        command = update.message.text.split()[0].split("@")[0]
        text = " ".join([command, *context.args])
        result = await asyncio.to_thread(process_simulated_command, update.effective_chat.id, text)
        await reply(update, result["response"])

    async def on_image(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        message = update.message
        try:
            if message.photo:
                file_obj, filename = await message.photo[-1].get_file(), "shopee_upload.jpg"
            else:
                file_obj, filename = await message.document.get_file(), message.document.file_name or "document.jpg"
            photo = bytes(await file_obj.download_as_bytearray())
            result = await asyncio.to_thread(
                process_simulated_command,
                chat_id=update.effective_chat.id,
                text="",
                photo_bytes=photo,
                filename=filename,
                media_group_id=message.media_group_id,
            )
            if result["response"] != DUPLICATE_ALBUM:
                await reply(update, result["response"])
        except Exception as exc:
            logger.error("Telegram image handling failed: %s", exc)
            await message.reply_text("❌ Lỗi xử lý ảnh đơn hàng. Vui lòng thử lại.")

    application = None
    try:
        application = (
            Application.builder()
            .token(settings.TELEGRAM_BOT_TOKEN)
            .connect_timeout(15.0)
            .read_timeout(20.0)
            .write_timeout(20.0)
            .pool_timeout(10.0)
            .build()
        )
        application.add_handler(CommandHandler([c.lstrip("/") for c in COMMANDS], on_command))
        application.add_handler(
            MessageHandler(filters.PHOTO | (filters.Document.ALL & filters.Document.MimeType("image/*")), on_image)
        )
        await application.initialize()
        await application.start()
        await application.updater.start_polling(drop_pending_updates=True)
        logger.info("Telegram bot polling started.")
        await stop_event.wait()
    except Exception as exc:
        logger.warning("Telegram bot polling stopped: %s (FastAPI keeps running)", exc)
    finally:
        if application is not None:
            try:
                if application.updater and application.updater.running:
                    await application.updater.stop()
                if application.running:
                    await application.stop()
                    await application.shutdown()
            except Exception as exc:
                logger.warning("Error stopping Telegram bot: %s", exc)
