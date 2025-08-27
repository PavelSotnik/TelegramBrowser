#!/usr/bin/env python3
"""
Простой HTTP сервер для тестирования медиа страницы браузер-бота
"""
import http.server
import socketserver
import webbrowser
from pathlib import Path

PORT = 8001

class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=Path(__file__).parent, **kwargs)

def main():
    try:
        with socketserver.TCPServer(("", PORT), Handler) as httpd:
            print(f"🌐 Сервер запущен на http://localhost:{PORT}")
            print(f"📄 Тестовая страница: http://localhost:{PORT}/test_media.html")
            print("🔄 Для остановки нажмите Ctrl+C")
            
            # Автоматически открыть страницу в браузере (опционально)
            # webbrowser.open(f'http://localhost:{PORT}/test_media.html')
            
            httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n🛑 Сервер остановлен")
    except OSError as e:
        print(f"❌ Ошибка запуска сервера: {e}")
        print(f"💡 Возможно порт {PORT} уже занят. Попробуйте изменить PORT в коде.")

if __name__ == "__main__":
    main()
