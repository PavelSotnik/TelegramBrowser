import logging
import re
import io
from typing import Optional, Tuple
import asyncio

import aiohttp
from aiogram.types import BufferedInputFile
from aiogram import Router, Dispatcher, F
from aiogram.filters import Command, CommandStart, CommandObject
from aiogram.types import Message, CallbackQuery

from ..browser.controller import BrowserManager
from ..state.session import SessionStore
from ..utils.render import render_page_message


logger = logging.getLogger(__name__)


class AppContext:
	def __init__(self, default_start_url: str):
		self.browser = BrowserManager()
		self.sessions = SessionStore()
		self.default_start_url = default_start_url


router = Router()


def register_handlers(dp: Dispatcher, config) -> None:
	ctx = AppContext(default_start_url=config.default_start_url)
	
	# Используем workflow_data для передачи контекста
	dp.workflow_data.update({"ctx": ctx})
	dp.include_router(router)


async def _download_bytes(url: str, *, timeout_sec: int = 15) -> Tuple[Optional[bytes], Optional[str]]:
	"""Скачать содержимое по URL. Возвращает (bytes, content_type) или (None, None)."""
	try:
		conn_timeout = aiohttp.ClientTimeout(total=timeout_sec)
		headers = {
			"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36",
		}
		async with aiohttp.ClientSession(timeout=conn_timeout, headers=headers) as session:
			async with session.get(url, allow_redirects=True, ssl=False) as resp:
				if resp.status >= 200 and resp.status < 300:
					content_type = resp.headers.get("Content-Type")
					data = await resp.read()
					return data, content_type
				else:
					return None, None
	except Exception:
		return None, None


@router.message(Command("start"))
async def cmd_start(message: Message, ctx: AppContext, **kwargs):
	await message.answer(
		"🌐 Привет! Я браузер-бот с поддержкой JavaScript и медиа.\n\n"
		"📋 Основные команды:\n"
		"• /go <url> - открыть страницу\n"
		"• /go0, /go1... - перейти по ссылке\n"
		"• /media0, /media1... - открыть медиа\n\n"
		"⚡ JavaScript взаимодействие:\n"
		"• /js0, /js1... - клик по кнопкам и элементам\n"
		"• /enter0 текст, /enter1 текст... - ввод в поля\n\n"
		"🔍 Поддерживаемые медиа:\n"
		"• 📸 Изображения (как фото)\n"
		"• 🎬 Видео (как видео)\n"
		"• 🎵 Аудио (как аудио)\n"
		"• 📄 Документы (PDF, DOC, XLS)\n\n"
		"Пример: /go localhost:8001"
	)
	# Авто-открытие стартовой страницы (опционально)
	# await open_and_render(message, ctx.default_start_url, ctx)


@router.message(Command("go"))
async def cmd_go(message: Message, ctx: AppContext):
	parts = message.text.split(maxsplit=1) if message.text else []
	if len(parts) < 2:
		await message.answer("Укажите URL: /go https://example.org")
		return
	url = parts[1].strip()
	await open_and_render(message, url, ctx)


# Обработчик команд вида /go0, /go1, /go2, и т.д.
@router.message(F.text.regexp(r'^/go([0-9]+)$'))
async def cmd_go_index(message: Message, ctx: AppContext):
	try:
		# Получаем индекс из команды
		link_index_match = re.match(r'^/go([0-9]+)$', message.text)
		if not link_index_match:
			return
		
		link_index = int(link_index_match.group(1))
		user_id = message.from_user.id
		
		# Открываем ссылку по индексу
		page = await ctx.browser.open_link_by_index(user_id, link_index)
		text, kb = render_page_message(page)
		await message.answer(text, reply_markup=kb)
	
	except (ValueError, IndexError) as e:
		logger.error(f"Link command error: {e}")
		await message.answer(f"Некорректный индекс ссылки: {message.text}")
	except Exception as e:
		logger.error(f"Link command error: {e}")
		await message.answer(f"Ошибка при открытии ссылки: {str(e)}")


# Обработчик команд вида /media0, /media1, /media2, и т.д.
@router.message(F.text.regexp(r'^/media([0-9]+)$'))
async def cmd_media_index(message: Message, ctx: AppContext):
	try:
		# Получаем индекс из команды
		media_index_match = re.match(r'^/media([0-9]+)$', message.text)
		if not media_index_match:
			return
		
		media_index = int(media_index_match.group(1))
		user_id = message.from_user.id
		
		# Получаем текущий снимок страницы для доступа к медиа
		if user_id not in ctx.browser._user_pages:
			await message.answer("Сначала откройте страницу командой /go <url>")
			return
			
		user_page = ctx.browser._user_pages[user_id]
		if user_page.is_closed():
			await message.answer("Страница была закрыта. Откройте новую страницу командой /go <url>")
			return
			
		current_page = await ctx.browser._snapshot(user_page)
		
		# Проверяем, что индекс медиа существует
		if media_index >= len(current_page.media):
			await message.answer(f"Медиа с индексом {media_index} не найдено")
			return
		
		media_item = current_page.media[media_index]
		
		# Обрабатываем разные типы медиа
		if media_item.type == "image":
			# Для изображений: сначала пробуем отправить прямо по URL, затем — байтами
			caption = f"📸 {media_item.alt_text}" if media_item.alt_text else "📸 Изображение"
			try:
				await message.answer_photo(media_item.url, caption=caption)
			except Exception:
				data, content_type = await _download_bytes(media_item.url)
				if data:
					filename = "image.jpg"
					if content_type and "png" in content_type:
						filename = "image.png"
					elif content_type and "webp" in content_type:
						filename = "image.webp"
					await message.answer_photo(BufferedInputFile(data, filename=filename), caption=caption)
				else:
					await message.answer(
						f"📸 Изображение: {media_item.alt_text or 'Без описания'}\n"
						f"🔗 <a href='{media_item.url}'>Открыть изображение</a>",
						parse_mode="HTML"
					)
			
		elif media_item.type == "video":
			# Для видео: сначала по URL, затем — байтами (если размер допускает)
			caption = f"🎬 Видео {media_index}"
			try:
				await message.answer_video(media_item.url, caption=caption)
			except Exception:
				data, content_type = await _download_bytes(media_item.url)
				if data and len(data) < 45 * 1024 * 1024:  # лимит ~50 МБ с запасом
					ext = "mp4"
					if content_type and "webm" in content_type:
						ext = "webm"
					await message.answer_video(BufferedInputFile(data, filename=f"video.{ext}"), caption=caption)
				else:
					await message.answer(
						f"🎬 Видео {media_index}\n"
						f"🔗 <a href='{media_item.url}'>Открыть видео</a>",
						parse_mode="HTML"
					)
			
		elif media_item.type == "audio":
			# Для аудио: сначала по URL, затем — байтами
			caption = f"🎵 Аудио {media_index}"
			try:
				await message.answer_audio(media_item.url, caption=caption)
			except Exception:
				data, content_type = await _download_bytes(media_item.url)
				if data:
					ext = "mp3"
					if content_type and "ogg" in content_type:
						ext = "ogg"
					elif content_type and "mpeg" in content_type:
						ext = "mp3"
					await message.answer_audio(BufferedInputFile(data, filename=f"audio.{ext}"), caption=caption)
				else:
					await message.answer(
						f"🎵 Аудио {media_index}\n"
						f"🔗 <a href='{media_item.url}'>Открыть аудио</a>",
						parse_mode="HTML"
					)
			
		elif media_item.type == "document":
			# Для документов открываем URL в браузере
			page = await ctx.browser.open_media_by_index(user_id, media_index)
			text, kb = render_page_message(page)
			await message.answer(text, reply_markup=kb)
			
		else:
			# Неизвестный тип медиа
			await message.answer(
				f"❓ Неизвестный тип медиа: {media_item.type}\n"
				f"🔗 <a href='{media_item.url}'>Открыть</a>",
				parse_mode="HTML"
			)
		
	except (ValueError, IndexError) as e:
		logger.error(f"Media command error: {e}")
		await message.answer(f"Некорректный индекс медиа: {message.text}")
	except Exception as e:
		logger.error(f"Media command error: {e}")
		await message.answer(f"Ошибка при открытии медиа: {str(e)}")


# Обработчик команд вида /js0, /js1, /js2, и т.д. (для кликов по JavaScript элементам)
@router.message(F.text.regexp(r'^/js([0-9]+)$'))
async def cmd_js_click(message: Message, ctx: AppContext):
	try:
		# Получаем индекс из команды
		js_index_match = re.match(r'^/js([0-9]+)$', message.text)
		if not js_index_match:
			return
		
		js_index = int(js_index_match.group(1))
		user_id = message.from_user.id
		
		# Выполняем клик по JS элементу
		page = await ctx.browser.handle_js_action(user_id, "click", js_index)
		text, kb = render_page_message(page)
		await message.answer(text, reply_markup=kb)
	
	except (ValueError, IndexError) as e:
		logger.error(f"JS click command error: {e}")
		await message.answer(f"Некорректный индекс JavaScript элемента: {message.text}")
	except Exception as e:
		logger.error(f"JS click command error: {e}")
		await message.answer(f"Ошибка при клике по JavaScript элементу: {str(e)}")


# Обработчик команд вида /enter0 текст, /enter1 текст, и т.д. (для ввода в JS поля)
@router.message(F.text.regexp(r'^/enter([0-9]+)\s+(.+)$'))
async def cmd_enter(message: Message, ctx: AppContext):
	try:
		input_match = re.match(r'^/enter([0-9]+)\s+(.+)$', message.text)
		if not input_match:
			return
		js_index = int(input_match.group(1))
		input_text = input_match.group(2).strip()
		user_id = message.from_user.id
		page = await ctx.browser.handle_js_action(user_id, "input", js_index, input_text)
		text, kb = render_page_message(page)
		await message.answer(text, reply_markup=kb)
	except (ValueError, IndexError) as e:
		logger.error(f"Enter command error: {e}")
		await message.answer(f"Некорректный индекс поля ввода: {message.text}")
	except Exception as e:
		logger.error(f"Enter command error: {e}")
		await message.answer(f"Ошибка при вводе в поле: {str(e)}")


# Обработчик команд /input без параметров - показывает справку
@router.message(F.text.regexp(r'^/enter([0-9]+)$'))
async def cmd_enter_help(message: Message, ctx: AppContext):
	input_match = re.match(r'^/enter([0-9]+)$', message.text)
	if input_match:
		js_index = input_match.group(1)
		await message.answer(
			f"💡 Для ввода текста в поле {js_index} используйте:\n"
			f"<code>/enter{js_index} ваш текст</code>\n\n",
			parse_mode="HTML"
		)


@router.callback_query(F.data.startswith("nav:"))
async def on_nav(cb: CallbackQuery, ctx: AppContext):
	try:
		user_id = cb.from_user.id
		action = cb.data.split(":", 1)[1] if cb.data else ""
		page = await ctx.browser.navigate(user_id, action)
		text, kb = render_page_message(page)
		
		try:
			await cb.message.edit_text(text, reply_markup=kb)
		except Exception as edit_error:
			if "message is not modified" in str(edit_error):
				# Сообщение не изменилось, это нормально
				pass
			else:
				raise edit_error
				
		await cb.answer()
	except Exception as e:
		logger.error(f"Navigation handler error: {e}")
		await cb.answer("Ошибка при навигации")


@router.callback_query(F.data.startswith("link:"))
async def on_link(cb: CallbackQuery, ctx: AppContext):
	try:
		user_id = cb.from_user.id
		index = int(cb.data.split(":", 1)[1])
		page = await ctx.browser.open_link_by_index(user_id, index)
		text, kb = render_page_message(page)
		
		try:
			await cb.message.edit_text(text, reply_markup=kb)
		except Exception as edit_error:
			if "message is not modified" in str(edit_error):
				pass
			else:
				raise edit_error
				
		await cb.answer()
	except (ValueError, IndexError) as e:
		logger.error(f"Link handler error: {e}")
		await cb.answer("Некорректный индекс ссылки")
	except Exception as e:
		logger.error(f"Link handler error: {e}")
		await cb.answer("Ошибка при открытии ссылки")


@router.callback_query(F.data.startswith("form:"))
async def on_form(cb: CallbackQuery, ctx: AppContext):
	try:
		user_id = cb.from_user.id
		payload = cb.data.split(":", 1)[1]
		page = await ctx.browser.handle_form_action(user_id, payload)
		text, kb = render_page_message(page)
		
		try:
			await cb.message.edit_text(text, reply_markup=kb)
		except Exception as edit_error:
			if "message is not modified" in str(edit_error):
				pass
			else:
				raise edit_error
				
		await cb.answer()
	except Exception as e:
		logger.error(f"Form handler error: {e}")
		await cb.answer("Ошибка при работе с формой")


async def open_and_render(message: Message, url: str, ctx: AppContext):
	try:
		user_id = message.from_user.id
		page = await ctx.browser.open(user_id, url)
		text, kb = render_page_message(page)
		await message.answer(text, reply_markup=kb)
	except Exception as e:
		logger.error(f"Open and render error for user {message.from_user.id if message.from_user else 'unknown'}, url {url}: {e}")
		await message.answer(f"Ошибка при открытии ссылки: {str(e)}")


@router.message(F.text.regexp(r'^/input([0-9]+)\s+(.+)$'))
async def cmd_input_compat(message: Message, ctx: AppContext):
	message.text = re.sub(r'^/input', '/enter', message.text, count=1)
	return await cmd_enter(message, ctx)


@router.message(F.text.regexp(r'^/input([0-9]+)$'))
async def cmd_input_help_compat(message: Message, ctx: AppContext):
	message.text = re.sub(r'^/input', '/enter', message.text, count=1)
	return await cmd_enter_help(message, ctx)
