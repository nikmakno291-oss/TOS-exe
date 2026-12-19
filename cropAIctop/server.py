import ipaddress
import os
import socket
import sys
import threading
import webbrowser
import tkinter as tk
from tkinter import ttk, messagebox
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler

import requests

MODEL = "nvidia/nemotron-3.5-super-vl:free"
PORT = 8765
BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
WEB_DIR = os.path.join(BASE_DIR, "web")
app = None


def lan_ipv4():
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("1.1.1.1", 80))
        address = sock.getsockname()[0]
        sock.close()
        if not address.startswith("127."):
            return address
    except OSError:
        pass
    return "127.0.0.1"


class Handler(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=WEB_DIR, **kwargs)

    def log_message(self, fmt, *args):
        print("[HTTP] " + (fmt % args))

    def plain_error(self, status, message):
        body = message.encode("utf-8", errors="replace")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/api/chat":
            self.send_error(404)
            return
        upstream = None
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > 2_000_000:
                self.plain_error(413, "Некорректный размер запроса.")
                return
            import json
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            messages = payload.get("messages")
            if not isinstance(messages, list) or not messages:
                self.plain_error(400, "Нет сообщений для отправки.")
                return
            api_key = app.api_key_value
            if not api_key:
                self.plain_error(400, "Сначала укажи OpenRouter API key в приложении.")
                return

            body = {
                "model": MODEL,
                "stream": True,
                "messages": messages,
                "reasoning": {"enabled": True}
            }
            headers = {
                "Authorization": "Bearer " + api_key,
                "Content-Type": "application/json",
                "HTTP-Referer": "http://localhost",
                "X-Title": "cropAIctop"
            }
            upstream = requests.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers=headers,
                json=body,
                stream=True,
                timeout=(20, 300)
            )
            if upstream.status_code != 200:
                self.plain_error(upstream.status_code, upstream.text[:3000])
                return

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            for chunk in upstream.iter_lines(decode_unicode=True):
                if chunk:
                    if isinstance(chunk, str):
                        data = chunk.encode("utf-8")
                    else:
                        data = chunk
                    self.wfile.write(data + b"\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except requests.RequestException as exc:
            try:
                self.plain_error(502, "Ошибка подключения к OpenRouter: " + str(exc))
            except Exception:
                pass
        except Exception as exc:
            try:
                self.plain_error(500, "Ошибка сервера: " + str(exc))
            except Exception:
                pass
        finally:
            if upstream is not None:
                upstream.close()


class App:
    def __init__(self, root):
        global app
        app = self
        self.root = root
        self.server = None
        self.thread = None
        self.api_key_value = ""

        root.title("cropAIctop Server")
        root.geometry("570x450")
        root.minsize(520, 410)
        try:
            ttk.Style().theme_use("vista")
        except Exception:
            pass

        outer = ttk.Frame(root, padding=18)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="cropAIctop", font=("Segoe UI", 22, "bold")).pack(anchor="w")
        ttk.Label(
            outer, text="Локальный ИИ-сервер • OpenRouter", foreground="#666"
        ).pack(anchor="w", pady=(0, 15))

        ttk.Label(outer, text="OpenRouter API key").pack(anchor="w")
        self.api_key = tk.StringVar()
        self.key_entry = ttk.Entry(outer, textvariable=self.api_key, show="•")
        self.key_entry.pack(fill="x", pady=(4, 12))

        ttk.Label(
            outer, text="IPv4 компьютера (оставь «Авто» для автоматического определения)"
        ).pack(anchor="w")
        self.ip = tk.StringVar(value="Авто")
        ttk.Entry(outer, textvariable=self.ip).pack(fill="x", pady=(4, 12))

        ttk.Label(outer, text="Модель: " + MODEL).pack(anchor="w", pady=(0, 12))
        self.start_btn = ttk.Button(outer, text="Запустить сервер", command=self.start)
        self.start_btn.pack(fill="x", ipady=6)
        self.stop_btn = ttk.Button(
            outer, text="Остановить сервер", command=self.stop, state="disabled"
        )
        self.stop_btn.pack(fill="x", pady=6, ipady=4)

        self.status = tk.StringVar(value="Сервер остановлен")
        ttk.Label(
            outer, textvariable=self.status, font=("Segoe UI", 10, "bold")
        ).pack(anchor="w", pady=(8, 2))
        self.url = tk.StringVar(value="")
        ttk.Label(outer, textvariable=self.url, foreground="#0877bb").pack(anchor="w")
        ttk.Label(
            outer,
            text="Открой эту ссылку на телефоне или другом ПК в той же Wi-Fi-сети.",
            wraplength=520
        ).pack(anchor="w", pady=(8, 0))
        ttk.Label(
            outer,
            text="Ключ не сохраняется в файлы. Доступ к чату получат устройства в твоей локальной сети.",
            foreground="#777",
            wraplength=520
        ).pack(anchor="w", pady=(12, 0))

        root.protocol("WM_DELETE_WINDOW", self.close)

    def start(self):
        if not self.api_key.get().strip():
            messagebox.showwarning("Нужен API key", "Вставь OpenRouter API key.")
            return
        entered_ip = self.ip.get().strip()
        if entered_ip.lower() in ("", "авто", "auto"):
            bind_ip = "0.0.0.0"
            display_ip = lan_ipv4()
        else:
            try:
                ipaddress.IPv4Address(entered_ip)
                bind_ip = entered_ip
                display_ip = entered_ip
            except ipaddress.AddressValueError:
                messagebox.showerror(
                    "Неверный IPv4",
                    "Введи IPv4, например 192.168.1.25, или оставь «Авто»."
                )
                return

        try:
            self.api_key_value = self.api_key.get().strip()
            self.server = ThreadingHTTPServer((bind_ip, PORT), Handler)
            self.server.daemon_threads = True
            self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
            self.thread.start()
            self.status.set("Сервер запущен")
            self.url.set("http://" + display_ip + ":" + str(PORT))
            self.start_btn.config(state="disabled")
            self.stop_btn.config(state="normal")
            webbrowser.open("http://127.0.0.1:" + str(PORT))
        except OSError as exc:
            self.api_key_value = ""
            self.server = None
            messagebox.showerror(
                "Не удалось запустить сервер",
                str(exc) + "\nПроверь IPv4 и убедись, что порт 8765 свободен."
            )

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        self.api_key_value = ""
        self.status.set("Сервер остановлен")
        self.url.set("")
        self.start_btn.config(state="normal")
        self.stop_btn.config(state="disabled")

    def close(self):
        self.stop()
        self.root.destroy()


if __name__ == "__main__":
    window = tk.Tk()
    App(window)
    window.mainloop()
