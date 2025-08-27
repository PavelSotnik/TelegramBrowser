import html
from typing import Optional
from aiogram.types import InlineKeyboardMarkup

from ..browser.controller import PageSnapshot


def escape_html(text: str) -> str:
	"""Экранирование HTML символов"""
	return html.escape(text) if text else ""


def render_page_message(page: PageSnapshot) -> tuple[str, Optional[InlineKeyboardMarkup]]:
	text_lines = []
	
	# Экранируем все поля для безопасности
	safe_title = escape_html(page.title)
	safe_url = escape_html(page.url)
	safe_content = escape_html(page.content_preview or "(пусто)")
	
	text_lines.append(f"<b>{safe_title}</b>")
	text_lines.append(f"<code>{safe_url}</code>")
	text_lines.append("")
	text_lines.append(safe_content)
	text_lines.append("")
	
	# Медиа контент
	if page.media:
		text_lines.append("<b>📁 Медиа контент:</b>")
		
		# Группируем медиа по типам
		images = [m for m in page.media if m.type == "image"]
		videos = [m for m in page.media if m.type == "video"]
		audio = [m for m in page.media if m.type == "audio"]
		documents = [m for m in page.media if m.type == "document"]
		
		# Изображения
		if images:
			text_lines.append(f"🖼️ <b>Изображения ({len(images)}):</b>")
			for media in images[:5]:  # Показываем первые 5
				safe_alt = escape_html(media.alt_text) if media.alt_text else "Изображение"
				text_lines.append(f"   📸 {safe_alt[:50]}{'...' if len(media.alt_text or '') > 50 else ''}")
				text_lines.append(f"       ┏🖱️ <code>/media{media.index}</code>")
		
		# Видео
		if videos:
			text_lines.append(f"🎬 <b>Видео ({len(videos)}):</b>")
			for media in videos:
				text_lines.append(f"   🎬 Видео {media.index}")
				text_lines.append(f"       ┏🖱️ <code>/media{media.index}</code>")
		
		# Аудио
		if audio:
			text_lines.append(f"🎵 <b>Аудио ({len(audio)}):</b>")
			for media in audio:
				text_lines.append(f"   🎵 Аудио {media.index}")
				text_lines.append(f"       ┏🖱️ <code>/media{media.index}</code>")
		
		# Документы
		if documents:
			text_lines.append(f"📄 <b>Документы ({len(documents)}):</b>")
			for media in documents:
				safe_alt = escape_html(media.alt_text) if media.alt_text else "Документ"
				format_info = f" ({media.format})" if media.format else ""
				text_lines.append(f"   📄 {safe_alt[:50]}{'...' if len(media.alt_text or '') > 50 else ''}{format_info}")
				text_lines.append(f"       ┏🖱️ <code>/media{media.index}</code>")
		
		text_lines.append("")
	
	# JavaScript интерактивные элементы
	if page.js_elements:
		text_lines.append("<b>⚡ Интерактивные элементы:</b>")
		
		# Группируем JS элементы по типам
		buttons = [js for js in page.js_elements if js.type == "button"]
		inputs = [js for js in page.js_elements if js.type == "input"]
		clickable = [js for js in page.js_elements if js.type == "clickable"]
		
		# Кнопки
		if buttons:
			text_lines.append(f"🔘 <b>Кнопки ({len(buttons)}):</b>")
			for js_elem in buttons[:10]:  # Показываем первые 10
				safe_text = escape_html(js_elem.text)
				text_lines.append(f"   🔘 {safe_text}")
				text_lines.append(f"       ┏🖱️ <code>/js{js_elem.index}</code> (клик)")
		
		# Поля ввода
		if inputs:
			text_lines.append(f"📝 <b>Поля ввода ({len(inputs)}):</b>")
			for js_elem in inputs[:10]:
				safe_text = escape_html(js_elem.text)
				current_val = f" (сейчас: '{js_elem.value[:20]}{'...' if len(js_elem.value) > 20 else ''}')" if js_elem.value else ""
				text_lines.append(f"   📝 {safe_text}{current_val}")
				text_lines.append(f"       ┏✏️ <code>/enter{js_elem.index} текст</code>")
		
		# Кликабельные элементы
		if clickable:
			text_lines.append(f"👆 <b>Кликабельные элементы ({len(clickable)}):</b>")
			for js_elem in clickable[:5]:  # Показываем первые 5
				safe_text = escape_html(js_elem.text)
				text_lines.append(f"   👆 {safe_text}")
				text_lines.append(f"       ┏🖱️ <code>/js{js_elem.index}</code> (клик)")
		
		text_lines.append("")
	
	if page.links:
		text_lines.append("<b>🔗 Ссылки (кликните по команде):</b>")
		for link in page.links[:10]:
			safe_text = escape_html(link.text)
			safe_link_url = escape_html(link.url)
			
			# Отображаем ссылку с командой для клика
			if safe_link_url.startswith(("http://", "https://")):
				text_lines.append(f"🔗 <a href='{safe_link_url}'>{safe_text}</a>")
				text_lines.append(f"   ┏📝 <code>/go{link.index}</code>")
			else:
				text_lines.append(f"🔗 {safe_text}")
				text_lines.append(f"   ┏📝 <code>/go{link.index}</code>")
		text_lines.append("")
			
	text = "\n".join(text_lines)
	# Инлайн-клавиатура отключена: используем только командный интерфейс
	return text, None
