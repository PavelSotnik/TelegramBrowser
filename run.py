import asyncio
import os

if os.name != "nt":
	try:
		import uvloop  # type: ignore
		uvloop.install()
	except Exception:
		pass

from src.bot.main import run_bot

if __name__ == "__main__":
	asyncio.run(run_bot())
