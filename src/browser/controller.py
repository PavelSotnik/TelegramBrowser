import asyncio
import logging
import re
from dataclasses import dataclass, field
from typing import List, Dict, Optional
from urllib.parse import urlparse

from playwright.async_api import async_playwright, Browser, Page as PWPage, TimeoutError as PlaywrightTimeoutError


logger = logging.getLogger(__name__)


@dataclass
class LinkInfo:
	index: int
	text: str
	url: str
	position: int = 0  # Позиция в тексте для вставки команды


@dataclass
class MediaItem:
	index: int
	type: str  # 'image', 'video', 'audio', 'document'
	url: str
	alt_text: str = ""
	size: str = ""
	format: str = ""


@dataclass
class JavaScriptElement:
	index: int
	type: str  # 'button', 'input', 'select', 'clickable'
	text: str
	selector: str  # CSS selector for interaction
	action: str = ""  # 'click', 'input', 'change'
	value: str = ""  # current value for inputs


@dataclass
class FormField:
	name: str
	type: str
	placeholder: str
	value: str = ""


@dataclass
class PageSnapshot:
	url: str
	title: str
	content_preview: str
	links: List[LinkInfo] = field(default_factory=list)
	forms: List[List[FormField]] = field(default_factory=list)  # list of forms
	media: List[MediaItem] = field(default_factory=list)  # images, videos, audio
	js_elements: List[JavaScriptElement] = field(default_factory=list)  # interactive JS elements
	can_go_back: bool = False
	can_go_forward: bool = False


class BrowserManager:
	def __init__(self) -> None:
		self._browser: Optional[Browser] = None
		self._user_pages: Dict[int, PWPage] = {}
		self._lock = asyncio.Lock()

	def _validate_url(self, url: str) -> str:
		"""Validate and normalize URL"""
		url = url.strip()
		if not url:
			raise ValueError("URL не может быть пустым")
		
		# Add protocol if missing
		if not url.startswith(("http://", "https://")):
			# Use HTTP for localhost and local IPs, HTTPS for everything else
			if url.startswith(("localhost", "127.0.0.1", "192.168.", "10.", "172.")):
				url = "http://" + url
			else:
				url = "https://" + url
		
		parsed = urlparse(url)
		if not parsed.netloc:
			raise ValueError("Некорректный URL")
		
		return url

	async def close(self) -> None:
		"""Close all browser resources"""
		try:
			# Close all user pages
			for user_id, page in self._user_pages.items():
				try:
					if not page.is_closed():
						await page.close()
				except Exception as e:
					logger.error(f"Error closing page for user {user_id}: {e}")
			
			# Close browser
			if self._browser:
				await self._browser.close()
				self._browser = None
			
			self._user_pages.clear()
			
		except Exception as e:
			logger.error(f"Error during browser cleanup: {e}")

	async def _ensure_browser(self) -> Browser:
		if self._browser is not None:
			return self._browser
		async with self._lock:
			if self._browser is None:
				pw = await async_playwright().start()
				self._browser = await pw.chromium.launch(headless=True)
		return self._browser

	async def _get_or_create_page(self, user_id: int) -> PWPage:
		browser = await self._ensure_browser()
		if user_id in self._user_pages and not self._user_pages[user_id].is_closed():
			return self._user_pages[user_id]
		context = await browser.new_context()
		page = await context.new_page()
		self._user_pages[user_id] = page
		return page

	async def open(self, user_id: int, url: str) -> PageSnapshot:
		try:
			validated_url = self._validate_url(url)
			page = await self._get_or_create_page(user_id)
			
			# Set timeout and retry logic
			await page.goto(
				validated_url, 
				wait_until="domcontentloaded", 
				timeout=30000  # 30 seconds
			)
			return await self._snapshot(page)
			
		except ValueError as e:
			logger.error(f"URL validation error for user {user_id}: {e}")
			# Return error page snapshot
			return PageSnapshot(
				url=url,
				title="Ошибка",
				content_preview=f"Ошибка валидации URL: {str(e)}"
			)
			
		except PlaywrightTimeoutError:
			logger.error(f"Timeout error for user {user_id} opening {url}")
			return PageSnapshot(
				url=url,
				title="Таймаут",
				content_preview="Страница загружается слишком долго. Попробуйте позже."
			)
			
		except Exception as e:
			logger.error(f"Network error for user {user_id} opening {url}: {e}")
			return PageSnapshot(
				url=url,
				title="Сетевая ошибка",
				content_preview=f"Не удалось загрузить страницу: {str(e)}"
			)

	async def navigate(self, user_id: int, action: str) -> PageSnapshot:
		try:
			page = await self._get_or_create_page(user_id)
			
			if action == "up":
				await page.mouse.wheel(0, -600)
			elif action == "down":
				await page.mouse.wheel(0, 800)
			elif action == "back":
				try:
					await page.go_back(timeout=10000)
				except Exception:
					# If back navigation fails, just return current snapshot
					pass
			elif action == "forward":
				try:
					await page.go_forward(timeout=10000)
				except Exception:
					# If forward navigation fails, just return current snapshot
					pass
			elif action == "reload":
				await page.reload(wait_until="domcontentloaded", timeout=30000)
			
			return await self._snapshot(page)
			
		except PlaywrightTimeoutError:
			logger.error(f"Navigation timeout for user {user_id}, action {action}")
			# Try to return current page state
			if user_id in self._user_pages:
				try:
					return await self._snapshot(self._user_pages[user_id])
				except Exception:
					pass
			return PageSnapshot(
				url="",
				title="Ошибка навигации",
				content_preview="Операция выполняется слишком долго"
			)
			
		except Exception as e:
			logger.error(f"Navigation error for user {user_id}, action {action}: {e}")
			if user_id in self._user_pages:
				try:
					return await self._snapshot(self._user_pages[user_id])
				except Exception:
					pass
			return PageSnapshot(
				url="",
				title="Ошибка навигации",
				content_preview=f"Ошибка при навигации: {str(e)}"
			)

	async def open_link_by_index(self, user_id: int, index: int) -> PageSnapshot:
		try:
			page = await self._get_or_create_page(user_id)
			links = await page.locator("a").all()
			
			if 0 <= index < len(links):
				await links[index].click(timeout=10000)
				# Wait a bit for page to load
				await page.wait_for_load_state("domcontentloaded", timeout=30000)
			else:
				logger.warning(f"Invalid link index {index} for user {user_id}")
			
			return await self._snapshot(page)
			
		except PlaywrightTimeoutError:
			logger.error(f"Link click timeout for user {user_id}, index {index}")
			if user_id in self._user_pages:
				try:
					return await self._snapshot(self._user_pages[user_id])
				except Exception:
					pass
			return PageSnapshot(
				url="",
				title="Ошибка",
				content_preview="Операция выполняется слишком долго"
			)
			
		except Exception as e:
			logger.error(f"Link click error for user {user_id}, index {index}: {e}")
			if user_id in self._user_pages:
				try:
					return await self._snapshot(self._user_pages[user_id])
				except Exception:
					pass
			return PageSnapshot(
				url="",
				title="Ошибка",
				content_preview=f"Ошибка при клике по ссылке: {str(e)}"
			)

	async def open_media_by_index(self, user_id: int, index: int) -> PageSnapshot:
		"""Open media by index - for documents, this will navigate to the document URL"""
		try:
			page = await self._get_or_create_page(user_id)
			snapshot = await self._snapshot(page)
			
			if 0 <= index < len(snapshot.media):
				media_item = snapshot.media[index]
				
				# For documents, navigate to the URL
				if media_item.type == "document":
					validated_url = self._validate_url(media_item.url)
					await page.goto(
						validated_url, 
						wait_until="domcontentloaded", 
						timeout=30000
					)
					return await self._snapshot(page)
				else:
					# For images, videos, audio - just return current snapshot
					# The UI should handle displaying these media types
					return snapshot
			else:
				logger.warning(f"Invalid media index {index} for user {user_id}")
				return snapshot
			
		except Exception as e:
			logger.error(f"Media open error for user {user_id}, index {index}: {e}")
			if user_id in self._user_pages:
				try:
					return await self._snapshot(self._user_pages[user_id])
				except Exception:
					pass
			return PageSnapshot(
				url="",
				title="Ошибка",
				content_preview=f"Ошибка при открытии медиа: {str(e)}"
			)

	async def handle_form_action(self, user_id: int, payload: str) -> PageSnapshot:
		try:
			# payload examples: "fill:formIndex:fieldIndex" or "submit:formIndex"
			page = await self._get_or_create_page(user_id)
			parts = payload.split(":")
			
			if not parts:
				return await self._snapshot(page)
			
			action = parts[0]
			if action == "fill" and len(parts) == 3:
				try:
					form_idx = int(parts[1])
					field_idx = int(parts[2])
					forms = page.locator("form")
					
					if await forms.count() > form_idx:
						form = forms.nth(form_idx)
						inputs = form.locator("input, textarea")
						
						if await inputs.count() > field_idx:
							# For demo: toggle a placeholder value
							el = inputs.nth(field_idx)
							ph = await el.get_attribute("placeholder") or ""
							await el.fill(ph or "test", timeout=5000)
				except (ValueError, IndexError) as e:
					logger.error(f"Form fill error for user {user_id}: {e}")
					
			elif action == "submit" and len(parts) == 2:
				try:
					form_idx = int(parts[1])
					forms = page.locator("form")
					
					if await forms.count() > form_idx:
						form = forms.nth(form_idx)
						await form.evaluate("form => form.submit()")
						# Wait for form submission to complete
						await page.wait_for_load_state("domcontentloaded", timeout=30000)
				except (ValueError, IndexError) as e:
					logger.error(f"Form submit error for user {user_id}: {e}")
					
			return await self._snapshot(page)
			
		except PlaywrightTimeoutError:
			logger.error(f"Form action timeout for user {user_id}, payload {payload}")
			if user_id in self._user_pages:
				try:
					return await self._snapshot(self._user_pages[user_id])
				except Exception:
					pass
			return PageSnapshot(
				url="",
				title="Ошибка формы",
				content_preview="Операция с формой выполняется слишком долго"
			)
			
		except Exception as e:
			logger.error(f"Form action error for user {user_id}, payload {payload}: {e}")
			if user_id in self._user_pages:
				try:
					return await self._snapshot(self._user_pages[user_id])
				except Exception:
					pass
			return PageSnapshot(
				url="",
				title="Ошибка формы",
				content_preview=f"Ошибка при работе с формой: {str(e)}"
			)

	async def handle_js_action(self, user_id: int, action_type: str, element_index: int, text_value: str = "") -> PageSnapshot:
		"""Handle JavaScript element interaction"""
		try:
			page = await self._get_or_create_page(user_id)
			
			# First get current snapshot to find the element
			snapshot = await self._snapshot(page)
			
			if 0 <= element_index < len(snapshot.js_elements):
				js_element = snapshot.js_elements[element_index]
				
				try:
					# Find element using CSS selector
					element_locator = page.locator(js_element.selector)
					
					if await element_locator.count() == 0:
						logger.warning(f"Element not found with selector {js_element.selector}")
						return await self._snapshot(page)
					
					# Wait for element to be visible and enabled
					await element_locator.first.wait_for(state="visible", timeout=5000)
					
					if action_type == "click":
						# Click the element
						await element_locator.first.click(timeout=10000)
						# Wait a moment for any JS effects
						await page.wait_for_timeout(500)
						
					elif action_type == "input":
						# Fill input element with provided text
						if js_element.type == "input" and text_value:
							await element_locator.first.clear()
							await element_locator.first.fill(text_value, timeout=5000)
							# Trigger change event
							await element_locator.first.dispatch_event("change")
							await page.wait_for_timeout(300)
						else:
							logger.warning(f"Input action requires text value and input element type")
						
					elif action_type == "change":
						# For select elements or other change-based interactions
						if js_element.type == "select" and text_value:
							await element_locator.first.select_option(value=text_value, timeout=5000)
						else:
							# Generic change trigger
							await element_locator.first.dispatch_event("change")
							await page.wait_for_timeout(300)
						
					else:
						logger.warning(f"Unknown action type: {action_type}")
					
				except Exception as e:
					logger.error(f"JS element interaction error: {e}")
					# Continue to return snapshot even if interaction failed
			
			else:
				logger.warning(f"Invalid JS element index {element_index} for user {user_id}")
			
			# Wait a bit for any page changes to settle
			await page.wait_for_timeout(1000)
			
			return await self._snapshot(page)
			
		except PlaywrightTimeoutError:
			logger.error(f"JS action timeout for user {user_id}, action {action_type}, element {element_index}")
			if user_id in self._user_pages:
				try:
					return await self._snapshot(self._user_pages[user_id])
				except Exception:
					pass
			return PageSnapshot(
				url="",
				title="Ошибка JS действия",
				content_preview="Операция с JavaScript элементом выполняется слишком долго"
			)
			
		except Exception as e:
			logger.error(f"JS action error for user {user_id}, action {action_type}, element {element_index}: {e}")
			if user_id in self._user_pages:
				try:
					return await self._snapshot(self._user_pages[user_id])
				except Exception:
					pass
			return PageSnapshot(
				url="",
				title="Ошибка JS действия",
				content_preview=f"Ошибка при взаимодействии с JavaScript элементом: {str(e)}"
			)

	async def _snapshot(self, page: PWPage) -> PageSnapshot:
		try:
			title = await page.title()
			url = page.url
			
			# Extract a text preview with error handling
			try:
				body_text = await page.locator("body").inner_text(timeout=5000)
				content_preview = (body_text.strip()[:800] + "…") if len(body_text) > 800 else body_text.strip()
			except Exception:
				content_preview = "(не удалось загрузить содержимое)"
			
			# Links with error handling
			links: List[LinkInfo] = []
			try:
				link_elements = page.locator("a")
				count = await link_elements.count()
				
				for i in range(min(count, 20)):
					try:
						el = link_elements.nth(i)
						text = (await el.inner_text(timeout=2000) or "").strip() or "(link)"
						url_attr = await el.get_attribute("href") or ""
						links.append(LinkInfo(index=i, text=text[:60], url=url_attr))
					except Exception:
						# Skip problematic links
						continue
			except Exception:
				# If we can't get links, continue with empty list
				pass
			
			# Forms with error handling
			forms: List[List[FormField]] = []
			try:
				forms_locator = page.locator("form")
				forms_count = await forms_locator.count()
				
				for f in range(min(forms_count, 3)):
					try:
						form = forms_locator.nth(f)
						inputs = form.locator("input, textarea")
						n = await inputs.count()
						fields: List[FormField] = []
						
						for j in range(min(n, 5)):
							try:
								inp = inputs.nth(j)
								type_attr = (await inp.get_attribute("type")) or "text"
								placeholder = (await inp.get_attribute("placeholder")) or ""
								name_attr = (await inp.get_attribute("name")) or f"field_{j}"
								fields.append(FormField(name=name_attr, type=type_attr, placeholder=placeholder))
							except Exception:
								# Skip problematic form fields
								continue
						
						forms.append(fields)
					except Exception:
						# Skip problematic forms
						continue
			except Exception:
				# If we can't get forms, continue with empty list
				pass
			
			# Media content with error handling
			media: List[MediaItem] = []
			try:
				# Images
				try:
					img_elements = page.locator("img")
					img_count = await img_elements.count()
					
					for i in range(min(img_count, 10)):
						try:
							img = img_elements.nth(i)
							src = await img.get_attribute("src")
							alt_text = await img.get_attribute("alt") or ""
							
							if src:
								# Make relative URLs absolute
								if src.startswith('//'):
									src = 'https:' + src
								elif src.startswith('/'):
									from urllib.parse import urljoin
									src = urljoin(url, src)
								
								media.append(MediaItem(
									index=len(media),
									type="image",
									url=src,
									alt_text=alt_text[:100]  # Limit alt text length
								))
						except Exception:
							continue
				except Exception:
					pass
				
				# Videos
				try:
					video_elements = page.locator("video")
					video_count = await video_elements.count()
					
					for i in range(min(video_count, 5)):
						try:
							video = video_elements.nth(i)
							src = await video.get_attribute("src")
							
							# Check for source elements if no direct src
							if not src:
								source_el = video.locator("source").first
								if await source_el.count():
									src = await source_el.get_attribute("src")
							
							if src:
								if src.startswith('//'):
									src = 'https:' + src
								elif src.startswith('/'):
									from urllib.parse import urljoin
									src = urljoin(url, src)
								
								media.append(MediaItem(
									index=len(media),
									type="video",
									url=src
								))
						except Exception:
							continue
				except Exception:
					pass
				
				# Audio
				try:
					audio_elements = page.locator("audio")
					audio_count = await audio_elements.count()
					
					for i in range(min(audio_count, 5)):
						try:
							audio = audio_elements.nth(i)
							src = await audio.get_attribute("src")
							
							# Check for source elements if no direct src
							if not src:
								source_el = audio.locator("source").first
								if await source_el.count():
									src = await source_el.get_attribute("src")
							
							if src:
								if src.startswith('//'):
									src = 'https:' + src
								elif src.startswith('/'):
									from urllib.parse import urljoin
									src = urljoin(url, src)
								
								media.append(MediaItem(
									index=len(media),
									type="audio",
									url=src
								))
						except Exception:
							continue
				except Exception:
					pass
				
				# Documents (PDFs, docs, etc.)
				try:
					doc_elements = page.locator("a[href$='.pdf'], a[href$='.doc'], a[href$='.docx'], a[href$='.xls'], a[href$='.xlsx'], a[href$='.ppt'], a[href$='.pptx']")
					doc_count = await doc_elements.count()
					
					for i in range(min(doc_count, 10)):
						try:
							doc = doc_elements.nth(i)
							href = await doc.get_attribute("href")
							text = await doc.inner_text() or "Document"
							
							if href:
								if href.startswith('//'):
									href = 'https:' + href
								elif href.startswith('/'):
									from urllib.parse import urljoin
									href = urljoin(url, href)
								
								# Determine format from extension
								format_ext = href.split('.')[-1].upper() if '.' in href else "DOC"
								
								media.append(MediaItem(
									index=len(media),
									type="document",
									url=href,
									alt_text=text[:100],
									format=format_ext
								))
						except Exception:
							continue
				except Exception:
					pass
				
			except Exception:
				# If we can't get media, continue with empty list
				pass
			
			# JavaScript interactive elements with error handling
			js_elements: List[JavaScriptElement] = []
			try:
				# Helper to build human-friendly element label
				async def _build_label(el) -> str:
					try:
						# 1) ARIA/Title/Data-tooltip first
						for attr in ("aria-label", "title", "data-tooltip", "data-title", "aria-description"):
							val = await el.get_attribute(attr)
							if val and val.strip():
								text_val = val.strip()
								break
						else:
							text_val = ""

						# 2) Associated label (for inputs mainly)
						if not text_val:
							try:
								el_id = await el.get_attribute("id")
								if el_id:
									label_loc = page.locator(f"label[for='{el_id}']").first
									if await label_loc.count():
										lbl = await label_loc.inner_text(timeout=500)
										if lbl and lbl.strip():
											text_val = lbl.strip()
							except Exception:
								pass

						# 3) Inner text / text content
						if not text_val:
							try:
								text_val = (await el.inner_text(timeout=700) or "").strip()
							except Exception:
								try:
									text_val = (await el.text_content() or "").strip()
								except Exception:
									text_val = ""

						# 4) Child image alt
						if not text_val:
							try:
								img = el.locator("img").first
								if await img.count():
									alt_val = await img.get_attribute("alt")
									if alt_val and alt_val.strip():
										text_val = alt_val.strip()
							except Exception:
								pass

						# Sanitize: drop CSS-like garbage and collapse whitespace
						if text_val:
							# Remove lines that look like CSS rules
							if ("{" in text_val and "}" in text_val) or len(text_val) > 200:
								text_val = ""
							else:
								text_val = re.sub(r"\s+", " ", text_val)

						return (text_val or "").strip()
					except Exception:
						return ""

				# Buttons (including input[type=button], input[type=submit], button elements)
				try:
					button_elements = page.locator("button, input[type='button'], input[type='submit'], input[type='reset'], [role='button']")
					button_count = await button_elements.count()
					
					for i in range(min(button_count, 15)):
						try:
							btn = button_elements.nth(i)
							
							# Get button text with better heuristics
							label = await _build_label(btn)
							if not label:
								label = (await btn.get_attribute("value") or "").strip()
							label = (label or "Кнопка").strip()[:50]
							
							# Generate CSS selector for the button
							id_attr = await btn.get_attribute("id")
							class_attr = await btn.get_attribute("class")
							
							if id_attr:
								selector = f"#{id_attr}"
							elif class_attr:
								classes = class_attr.split()[0] if class_attr.split() else ""
								selector = f".{classes}" if classes else f"button:nth-child({i+1})"
							else:
								tag_name = await btn.evaluate("el => el.tagName.toLowerCase()")
								selector = f"{tag_name}:nth-of-type({i+1})"
							
							js_elements.append(JavaScriptElement(
								index=len(js_elements),
								type="button",
								text=label or "Кнопка",
								selector=selector,
								action="click"
							))
						except Exception:
							continue
				except Exception:
					pass
				
				# Interactive inputs (text, number, email, password, search, textarea)
				try:
					input_elements = page.locator("input[type='text'], input[type='number'], input[type='email'], input[type='password'], input[type='search'], textarea")
					input_count = await input_elements.count()
					
					for i in range(min(input_count, 10)):
						try:
							input_el = input_elements.nth(i)
							
							# Prefer aria-label or associated label, then placeholder
							label_text = await _build_label(input_el)
							placeholder = await input_el.get_attribute("placeholder") or ""
							base_text = (label_text or placeholder or "Поле ввода").strip()
							current_value = await input_el.input_value() or ""
							
							id_attr = await input_el.get_attribute("id")
							name_attr = await input_el.get_attribute("name")
							
							if id_attr:
								selector = f"#{id_attr}"
							elif name_attr:
								selector = f"[name='{name_attr}']"
							else:
								selector = f"input:nth-of-type({i+1})"
							
							js_elements.append(JavaScriptElement(
								index=len(js_elements),
								type="input",
								text=base_text[:50],
								selector=selector,
								action="input",
								value=current_value[:100]
							))
						except Exception:
							continue
				except Exception:
					pass
				
				# Clickable elements with onclick handlers
				try:
					clickable_elements = page.locator("[onclick], [data-action], .clickable, .btn:not(button)")
					clickable_count = await clickable_elements.count()
					
					for i in range(min(clickable_count, 10)):
						try:
							click_el = clickable_elements.nth(i)
							
							label = await _build_label(click_el)
							if not label:
								label = "Кликабельный элемент"
							text = label.strip()[:50]
							
							id_attr = await click_el.get_attribute("id")
							class_attr = await click_el.get_attribute("class")
							
							if id_attr:
								selector = f"#{id_attr}"
							elif class_attr:
								classes = class_attr.split()[0] if class_attr.split() else ""
								selector = f".{classes}" if classes else f"*:nth-child({i+1})"
							else:
								selector = f"[onclick]:nth-of-type({i+1})"
							
							js_elements.append(JavaScriptElement(
								index=len(js_elements),
								type="clickable",
								text=text or "Click",
								selector=selector,
								action="click"
							))
						except Exception:
							continue
				except Exception:
					pass
				
			except Exception:
				# If we can't get JS elements, continue with empty list
				pass
			
			# Nav state with error handling
			can_go_back = False
			try:
				can_go_back = await page.evaluate("history.length > 1")
			except Exception:
				pass
			
			can_go_forward = False  # Playwright does not expose forward length; left as False
			
			return PageSnapshot(
				url=url,
				title=title or url,
				content_preview=content_preview,
				links=links,
				forms=forms,
				media=media,
				js_elements=js_elements,
				can_go_back=bool(can_go_back),
				can_go_forward=bool(can_go_forward),
			)
			
		except Exception as e:
			logger.error(f"Snapshot error: {e}")
			# Return basic error snapshot
			return PageSnapshot(
				url="",
				title="Ошибка",
				content_preview=f"Не удалось получить информацию о странице: {str(e)}"
			)
