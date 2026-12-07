"""Explicit API media actions and loopback-only project previews."""
from __future__ import annotations

import base64
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
from urllib.parse import unquote, urlsplit
import uuid


class MediaWorkspaceMixin:
    def media_preferences(self, values=None):
        settings = self.store.read("media_preferences", {})
        if values is not None:
            for key, value in values.items():
                if key not in ("image_model", "transcribe_model", "speech_model", "voice") or not isinstance(value, str) or len(value) > 200:
                    return {"ok": False, "msg": "媒体设置无效"}
                settings[key] = value.strip()
            self.store.write("media_preferences", settings)
        return {"ok": True, "preferences": settings}

    def _media_client(self):
        from .client import build_client
        from .config import HarnessConfig
        from dataclasses import replace
        cfg = self._connection_config()
        if self._connection_cleared or not cfg.base_url or not cfg.model:
            raise ValueError("请先在设置的“模型接入”中配置 API 地址、模型和密钥")
        if not cfg.api_key and urlsplit(cfg.base_url).hostname in ("localhost", "127.0.0.1", "::1"):
            cfg = replace(cfg, api_key="local")
        return build_client(cfg)

    def image_generate(self, prompt: str, model: str):
        try:
            if not prompt.strip() or not model.strip():
                raise ValueError("请填写图像模型与描述")
            with self._media_client() as client:
                result = client.images.generate(model=model.strip(), prompt=prompt.strip(), n=1, timeout=240)
            if not result.data:
                raise ValueError("模型没有返回图片")
            image = result.data[0]
            if image.b64_json:
                raw = base64.b64decode(image.b64_json)
                if len(raw) > 30 * 1024 * 1024:
                    raise ValueError("生成图片超过本地大小上限")
                path = self.store.root / "generated" / (uuid.uuid4().hex + ".png")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)
                return {"ok": True, "image": "data:image/png;base64," + image.b64_json, "path": str(path.resolve())}
            if image.url and urlsplit(image.url).scheme == "https":
                return {"ok": True, "image": image.url, "path": ""}
            raise ValueError("返回的图片格式不受支持")
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def audio_transcribe(self, path: str, model: str):
        try:
            file = Path(path)
            if not model.strip() or not file.is_file() or file.stat().st_size > 25 * 1024 * 1024:
                raise ValueError("请选择不超过 25 MB 的音频文件，并填写转写模型")
            with file.open("rb") as stream, self._media_client() as client:
                result = client.audio.transcriptions.create(model=model.strip(), file=stream)
            return {"ok": True, "text": result.text}
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def choose_audio(self, model: str):
        try:
            import webview
            paths = webview.windows[0].create_file_dialog(webview.OPEN_DIALOG, allow_multiple=False,
                file_types=("Audio (*.mp3;*.wav;*.m4a;*.ogg;*.webm;*.flac)",))
            if not paths:
                return {"ok": True, "text": ""}
            return self.audio_transcribe(paths[0], model)
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def audio_speak(self, text: str, model: str, voice: str = "alloy"):
        try:
            if not text.strip() or len(text) > 10000 or not model.strip():
                raise ValueError("请填写语音模型和不超过 10000 字的文本")
            with self._media_client() as client:
                response = client.audio.speech.create(model=model.strip(), voice=voice, input=text, response_format="mp3")
                raw = response.read()
            path = self.store.root / "generated" / (uuid.uuid4().hex + ".mp3")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            return {"ok": True, "audio": "data:audio/mpeg;base64," + base64.b64encode(raw).decode("ascii"), "path": str(path.resolve())}
        except Exception as exc:
            return {"ok": False, "msg": str(exc)}

    def preview_start(self):
        try:
            if not self.ws or not self.ws.root:
                raise ValueError("请先选择项目目录")
            self.preview_stop()
            root = self.ws.root.resolve()
            class Handler(SimpleHTTPRequestHandler):
                def __init__(self, *args, **kwargs):
                    super().__init__(*args, directory=str(root), **kwargs)
                def list_directory(self, path):
                    self.send_error(403, "Directory listing disabled")
                    return None
                def log_message(self, *args):
                    pass
                def send_head(self):
                    path = Path(unquote(urlsplit(self.path).path).lstrip("/"))
                    try:
                        target = (root / path).resolve()
                        target.relative_to(root)
                        if any(p.startswith(".") for p in path.parts):
                            raise ValueError("hidden path")
                    except ValueError:
                        self.send_error(403)
                        return
                    return super().send_head()
            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            self._preview_server = server
            threading.Thread(target=server.serve_forever, daemon=True, name="project-preview").start()
            return {"ok": True, "url": f"http://127.0.0.1:{server.server_port}/", "root": str(root)}
        except (ValueError, OSError) as exc:
            return {"ok": False, "msg": str(exc)}

    def preview_stop(self):
        server = getattr(self, "_preview_server", None)
        if server:
            server.shutdown()
            server.server_close()
            self._preview_server = None
        return {"ok": True}
