import asyncio
import os
import logging
from dataclasses import dataclass

from aiogram import Bot, Dispatcher
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from dotenv import load_dotenv

from .handlers import register_handlers


# Configure logging
logging.basicConfig(
	level=logging.INFO,
	format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


@dataclass
class Config:
	bot_token: str
	default_start_url: str


async def create_bot_and_dispatcher() -> tuple[Bot, Dispatcher, Config]:
	load_dotenv()
	bot_token = os.getenv("BOT_TOKEN", "").strip()
	if not bot_token:
		raise RuntimeError("BOT_TOKEN is not set")
	default_start_url = os.getenv("DEFAULT_START_URL", "https://example.org").strip()
	config = Config(bot_token=bot_token, default_start_url=default_start_url)

	# Clear proxy-related env vars to avoid aiohttp picking wrong proxy and causing 404
	for key in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "http_proxy", "all_proxy", "NO_PROXY", "no_proxy"):
		os.environ.pop(key, None)

	api_server = TelegramAPIServer.from_base("https://api.telegram.org")
	session = AiohttpSession(api=api_server)
	bot = Bot(token=config.bot_token, session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
	dp = Dispatcher(storage=MemoryStorage())
	register_handlers(dp, config)
	return bot, dp, config


async def run_bot() -> None:
	bot, dp, config = await create_bot_and_dispatcher()
	logger.info("Starting bot...")
	
	try:
		await bot.set_my_commands([
			BotCommand(command="start", description="Приветствие и помощь"),
			BotCommand(command="go", description="Открыть URL (/go <url>)"),
		])
	except Exception as e:
		logger.warning(f"Could not set bot commands: {e}")
	
	try:
		logger.info("Bot started successfully")
		await dp.start_polling(bot)
	except KeyboardInterrupt:
		logger.info("Bot stopping due to keyboard interrupt")
	finally:
		# Cleanup browser resources
		try:
			ctx = dp.get("ctx")
			if ctx and hasattr(ctx, "browser"):
				logger.info("Closing browser resources...")
				await ctx.browser.close()
		except Exception as e:
			logger.error(f"Error during cleanup: {e}")
		
		try:
			await bot.session.close()
		except Exception as e:
			logger.error(f"Error closing bot session: {e}")
			
		logger.info("Bot stopped")


if __name__ == "__main__":
	asyncio.run(run_bot())
