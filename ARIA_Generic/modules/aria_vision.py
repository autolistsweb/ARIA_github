"""
ARIA Vision Engine
Gives ARIA the ability to see - images, screen, files
Primary: LLaVA via Ollama (local, free)
Fallback: Claude API (requires API key in Vault)
OCR grounding: pytesseract, with a real EasyOCR fallback when Tesseract is
unavailable or finds nothing (wired in 24/07/2026 — previously claimed here
but not actually connected). Added 24/07/2026 after
llava:7b confidently described browser tabs and a phone chat that weren't
in the actual test image. A vision-language model narrates a plausible
SCENE; it is not a reliable way to read literal text off a screenshot, and
on this machine's only installed vision model (llava:7b, no 13b available)
it demonstrably invents detail rather than admit uncertainty. OCR doesn't
have that failure mode — it either finds real characters or finds nothing;
it can't "invent" a word that isn't shaped like real text. Extracting OCR
text separately and handing it to the text model as verified fact (while
labelling LLaVA's output as an unverified guess) directly grounds the
"decipher the gist of what is shown" use case for text-heavy screenshots,
which is exactly the case that failed.
"""

import base64, os, io, datetime, requests
from PIL import ImageGrab, Image

OLLAMA_HOST = "http://localhost:11434"

class VisionEngine:

    def __init__(self, vault=None):
        self.vault       = vault
        self.llava_model = "llava:7b"
        self.ok          = self._check_llava()
        self._tesseract_ok, self._tesseract_reason = self._check_tesseract()
        self._easyocr_reader   = None
        self._last_ocr_backend = None

    def _check_tesseract(self):
        """Verify pytesseract can actually reach a Tesseract binary. Returns
        (ok, reason) so callers can report WHY it's unavailable rather than
        just silently skipping OCR."""
        try:
            import pytesseract
        except ImportError:
            return False, "pytesseract not installed"
        # The Windows installer doesn't add itself to PATH by default (see
        # UB-Mannheim's own install notes) — point pytesseract at the known
        # default install location if the plain command isn't already
        # resolvable, rather than silently failing.
        default_win = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
        try:
            pytesseract.get_tesseract_version()
            return True, "on PATH"
        except Exception:
            if os.path.exists(default_win):
                pytesseract.pytesseract.tesseract_cmd = default_win
                try:
                    pytesseract.get_tesseract_version()
                    return True, default_win
                except Exception as e:
                    return False, f"found binary but couldn't run it: {e}"
            return False, "tesseract binary not found on PATH or default install location"

    def extract_text(self, img: Image.Image) -> str:
        """OCR the image. Tries pytesseract first; if Tesseract isn't
        available (or ran and found nothing), falls back to EasyOCR - this
        fallback was previously only claimed in this module's docstring and
        never actually wired in (found + fixed 24/07/2026). Returns literal
        extracted text (possibly empty if there's no readable text or
        neither backend is available) — callers should treat '' as 'no OCR
        text', not as 'confirmed no text in image'. Deliberately has no LLM
        involvement: this is mechanical character recognition, not a
        description, so it can't hallucinate content the way the vision
        model can. self._last_ocr_backend records which engine actually
        produced the result ("Tesseract", "EasyOCR", or None), so callers
        can report accurately which tool did the work."""
        self._last_ocr_backend = None
        if self._tesseract_ok:
            try:
                import pytesseract
                text = pytesseract.image_to_string(img).strip()
                if text:
                    self._last_ocr_backend = "Tesseract"
                    return text
            except Exception:
                pass
        easyocr_text = self._extract_text_easyocr(img)
        if easyocr_text:
            self._last_ocr_backend = "EasyOCR"
            return easyocr_text
        return ""

    def _extract_text_easyocr(self, img: Image.Image) -> str:
        """Fallback OCR via EasyOCR. Lazily constructs the Reader on first
        use since it loads a detection+recognition model (slow) — only pay
        that cost when Tesseract is missing or found nothing."""
        try:
            import easyocr
            import numpy as np
            if self._easyocr_reader is None:
                self._easyocr_reader = easyocr.Reader(["en"], gpu=False, verbose=False)
            results = self._easyocr_reader.readtext(np.array(img.convert("RGB")))
            return " ".join(r[1] for r in results).strip()
        except Exception:
            return ""

    def _check_llava(self) -> bool:
        try:
            r = requests.get(f"{OLLAMA_HOST}/api/tags", timeout=5)
            models = [m["name"] for m in r.json().get("models", [])]
            return any("llava" in m.lower() for m in models)
        except:
            return False

    def _image_to_b64(self, img: Image.Image) -> str:
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=85)
        return base64.b64encode(buf.getvalue()).decode()

    def _analyse_llava(self, img: Image.Image, prompt: str) -> str:
        """Use LLaVA via Ollama to analyse an image."""
        try:
            b64 = self._image_to_b64(img)
            resp = requests.post(
                f"{OLLAMA_HOST}/api/generate",
                json={
                    "model":  self.llava_model,
                    "prompt": prompt,
                    "images": [b64],
                    "stream": False,
                },
                timeout=120
            )
            return resp.json().get("response", "").strip()
        except Exception as e:
            return f"LLaVA error: {e}"

    def _analyse_claude(self, img: Image.Image, prompt: str) -> str:
        """Use Claude API as fallback vision."""
        try:
            import anthropic
            # Get API key from vault
            api_key = None
            if self.vault and self.vault.unlocked:
                api_key = self.vault.retrieve("claude_api_key")
            if not api_key:
                return "Claude API fallback unavailable — store 'claude_api_key' in Vault."
            b64  = self._image_to_b64(img)
            client = anthropic.Anthropic(api_key=api_key)
            msg = client.messages.create(
                model="claude-opus-4-20250514",
                max_tokens=1024,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "image", "source": {"type": "base64",
                         "media_type": "image/jpeg", "data": b64}},
                        {"type": "text",  "text": prompt}
                    ]
                }]
            )
            return msg.content[0].text
        except Exception as e:
            return f"Claude API error: {e}"

    def analyse(self, img: Image.Image, prompt: str = "Describe what you see in detail.") -> str:
        """Analyse an image — tries LLaVA first, Claude if it fails."""
        if self.ok:
            result = self._analyse_llava(img, prompt)
            if result and not result.startswith("LLaVA error"):
                return result
        # Fallback to Claude
        return self._analyse_claude(img, prompt)

    def screenshot(self, region=None) -> Image.Image:
        """Capture the screen or a region of it."""
        return ImageGrab.grab(bbox=region)

    def see_screen(self, prompt: str = "Describe what is currently on screen in detail.") -> str:
        """Capture and analyse the current screen."""
        img = self.screenshot()
        return self.analyse(img, prompt)

    # Strengthened grounding prompt used for uploaded-image analysis
    # (_analyse_one_file in the main app). Duplicated here so see_screen_
    # grounded() can apply the exact same anti-hallucination instruction to
    # the live screen-view path, which previously called the vision model
    # directly on the user's raw chat text with none of this — a second,
    # untouched copy of the same bug fixed for file uploads (24/07/2026).
    GROUNDED_PROMPT = (
        "Describe ONLY what you can actually see in this image. Do not "
        "guess, assume, or invent any app, website, text, or content that "
        "isn't clearly visible. If text is too small or blurry to read, "
        "say so instead of guessing what it might say. If you are not "
        "confident about a detail, say \"I can't tell\" rather than "
        "stating it as fact. A short, accurate description is better than "
        "a long, detailed, wrong one."
    )

    def see_screen_grounded(self, user_prompt: str = ""):
        """Capture and analyse the current screen with the same OCR
        grounding + strengthened prompt used for uploaded images. Returns
        a dict: {"vision": <llava's scene description>, "ocr": <literal
        OCR text, may be empty>, "ocr_backend": "Tesseract"/"EasyOCR"/None}
        so the caller can build the same verified-text-vs-unverified-guess
        framing and disclaimer the file-upload path already uses."""
        img = self.screenshot()
        prompt = self.GROUNDED_PROMPT
        if user_prompt:
            prompt += f"\n\nThe user specifically asked: {user_prompt}"
        vision_text = self.analyse(img, prompt)
        img_ocr = img.copy()
        img_ocr.thumbnail((2600, 2600))
        ocr_text = self.extract_text(img_ocr)
        return {
            "vision": vision_text,
            "ocr": ocr_text,
            "ocr_backend": self._last_ocr_backend,
        }

    def see_image_file(self, path: str, prompt: str = "Describe this image in detail.") -> str:
        """Analyse an image file."""
        try:
            img = Image.open(path)
            return self.analyse(img, prompt)
        except Exception as e:
            return f"Could not open image: {e}"

    def watch_screen(self, callback, interval: int = 5):
        """
        Continuously watch the screen and call callback with description.
        Run in a background thread. Stop by setting self.watching = False.
        """
        import time
        self.watching = True
        prev_desc = ""
        while self.watching:
            try:
                img  = self.screenshot()
                desc = self.analyse(img, "What has changed on screen? Briefly describe the current state.")
                if desc != prev_desc:
                    callback(desc)
                    prev_desc = desc
            except Exception as e:
                callback(f"Watch error: {e}")
            time.sleep(interval)
