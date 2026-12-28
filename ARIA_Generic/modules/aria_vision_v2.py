"""
ARIA Vision Engine v2
======================
Gives ARIA the ability to see - images, screen, files
✓ PRIMARY: LLaVA via Ollama (local, free, no API key needed)
✓ NO Claude API fallback (completely removed)
✓ Works entirely offline
✓ Faster and more reliable for local operations

Models supported:
  - llava:7b (recommended - good balance)
  - llava:13b (more detailed)
  - llava-phi:latest (very fast, decent quality)
"""

import base64
import os
import io
import datetime
import requests
import time
from PIL import ImageGrab, Image
from typing import Optional, Union


class VisionEngine:
    """
    Vision analysis engine - entirely local via Ollama LLaVA.
    No external API keys, no cloud calls, completely offline.
    """

    def __init__(self, ollama_host: str = "http://localhost:11434", 
                 model: str = "llava:7b"):
        """
        Initialize vision engine with Ollama.
        
        Args:
            ollama_host: URL to Ollama server (default: localhost)
            model: LLaVA model name (default: llava:7b)
                   Options: llava:7b, llava:13b, llava-phi:latest, etc.
        """
        self.host = ollama_host
        self.api_endpoint = f"{ollama_host}/api/generate"
        self.model = model
        self.timeout = 120  # Generous timeout for model processing
        self.last_result = None
        self.watching = False

    def _is_ollama_available(self) -> bool:
        """Check if Ollama is running and responsive"""
        try:
            resp = requests.get(f"{self.host}/api/tags", timeout=5)
            return resp.status_code == 200
        except Exception as e:
            print(f"[VisionEngine] Ollama check failed: {e}")
            return False

    def _list_available_models(self) -> list:
        """Get list of available models on Ollama"""
        try:
            resp = requests.get(f"{self.host}/api/tags", timeout=5)
            if resp.status_code == 200:
                models = resp.json().get('models', [])
                return [m.get('name', m) for m in models]
        except:
            pass
        return []

    def _has_llava_model(self) -> bool:
        """Check if any LLaVA model is installed"""
        models = self._list_available_models()
        return any('llava' in m.lower() for m in models)

    def _image_to_b64(self, img: Image.Image) -> str:
        """
        Convert PIL Image to base64 string.
        Optimizes for LLaVA by converting to JPEG at 85% quality.
        """
        buf = io.BytesIO()
        img_rgb = img.convert("RGB") if img.mode != "RGB" else img
        img_rgb.save(buf, format="JPEG", quality=85)
        buf.seek(0)
        return base64.b64encode(buf.getvalue()).decode()

    def analyse(self, img: Image.Image, 
                prompt: str = "Describe what you see in detail.") -> str:
        """
        Analyze an image using LLaVA via Ollama.
        
        Args:
            img: PIL Image object
            prompt: Natural language instruction for analysis
            
        Returns:
            Analysis text from LLaVA
        """
        if not self._is_ollama_available():
            return (
                "[VisionEngine Error] Ollama is not running.\n"
                "Start it with: ollama serve\n"
                f"Then pull the model: ollama pull {self.model}"
            )
        
        if not self._has_llava_model():
            available = self._list_available_models()
            return (
                f"[VisionEngine Error] No LLaVA model found.\n"
                f"Available models: {', '.join(available) if available else 'None'}\n"
                f"Install with: ollama pull {self.model}"
            )
        
        try:
            b64_image = self._image_to_b64(img)
            
            # LLaVA API format
            payload = {
                "model": self.model,
                "prompt": prompt,
                "images": [b64_image],
                "stream": False,
                "options": {
                    "num_predict": 500,      # Limit output tokens
                    "temperature": 0.7,       # Slightly creative
                    "top_p": 0.9,
                    "top_k": 40,
                }
            }
            
            print(f"[VisionEngine] Analyzing image with {self.model}...")
            start = time.time()
            
            resp = requests.post(
                self.api_endpoint,
                json=payload,
                timeout=self.timeout
            )
            
            elapsed = time.time() - start
            
            if resp.status_code == 200:
                result = resp.json().get("response", "").strip()
                self.last_result = result
                print(f"[VisionEngine] Analysis complete ({elapsed:.1f}s)")
                return result
            else:
                return f"[VisionEngine Error] HTTP {resp.status_code}: {resp.text}"
        
        except requests.exceptions.Timeout:
            return (
                f"[VisionEngine Timeout] Model took longer than {self.timeout}s.\n"
                "Try with a faster model: ollama pull llava-phi:latest"
            )
        except Exception as e:
            return f"[VisionEngine Error] {str(e)}"

    def screenshot(self, region: Optional[tuple] = None) -> Image.Image:
        """
        Capture the screen or a region of it.
        
        Args:
            region: Optional bounding box (left, top, right, bottom)
            
        Returns:
            PIL Image of the screenshot
        """
        try:
            return ImageGrab.grab(bbox=region)
        except Exception as e:
            print(f"[VisionEngine] Screenshot failed: {e}")
            return None

    def see_screen(self, prompt: str = "Describe what is currently on screen in detail.") -> str:
        """
        Capture and analyze the current screen.
        
        Args:
            prompt: What to ask about the screen
            
        Returns:
            Analysis text
        """
        img = self.screenshot()
        if img is None:
            return "[VisionEngine Error] Could not capture screenshot"
        
        return self.analyse(img, prompt)

    def see_image_file(self, path: str, 
                      prompt: str = "Describe this image in detail.") -> str:
        """
        Load and analyze an image file.
        
        Args:
            path: Path to image file (PNG, JPG, etc.)
            prompt: What to ask about the image
            
        Returns:
            Analysis text
        """
        try:
            img = Image.open(path)
            return self.analyse(img, prompt)
        except FileNotFoundError:
            return f"[VisionEngine Error] File not found: {path}"
        except Exception as e:
            return f"[VisionEngine Error] Could not open image: {e}"

    def see_image_bytes(self, image_bytes: bytes,
                       prompt: str = "Describe this image in detail.") -> str:
        """
        Analyze image from raw bytes.
        
        Args:
            image_bytes: Raw image data
            prompt: What to ask about the image
            
        Returns:
            Analysis text
        """
        try:
            img = Image.open(io.BytesIO(image_bytes))
            return self.analyse(img, prompt)
        except Exception as e:
            return f"[VisionEngine Error] Could not process image bytes: {e}"

    def watch_screen(self, callback, interval: int = 5, 
                    detection_threshold: float = 0.3):
        """
        Continuously monitor screen for changes.
        
        Args:
            callback: Function to call when changes detected
            interval: Seconds between checks
            detection_threshold: How much change triggers callback (0.0-1.0)
                                 0.3 = 30% different from previous
        
        Call this in a background thread. Stop by setting self.watching = False.
        """
        import time
        
        self.watching = True
        prev_desc = ""
        prev_hash = None
        
        print(f"[VisionEngine] Screen watch started (interval={interval}s)")
        
        while self.watching:
            try:
                img = self.screenshot()
                if img is None:
                    time.sleep(interval)
                    continue
                
                # Quick change detection using image hash
                # (faster than full analysis every time)
                current_hash = hash(img.tobytes())
                
                if prev_hash is not None and current_hash == prev_hash:
                    # No visible change, skip analysis
                    time.sleep(interval)
                    continue
                
                prev_hash = current_hash
                
                # Analyze what changed
                desc = self.analyse(
                    img,
                    "What has changed on screen? Briefly describe the current state in 1-2 sentences."
                )
                
                if desc != prev_desc:
                    callback({
                        "timestamp": datetime.datetime.now().isoformat(),
                        "description": desc,
                        "model": self.model
                    })
                    prev_desc = desc
                
                time.sleep(interval)
            
            except Exception as e:
                callback({
                    "error": f"Watch error: {e}",
                    "timestamp": datetime.datetime.now().isoformat()
                })
                time.sleep(interval)

    def compare_images(self, img1: Image.Image, img2: Image.Image,
                      focus: str = "differences") -> str:
        """
        Compare two images.
        
        Args:
            img1: First image (PIL Image)
            img2: Second image (PIL Image)
            focus: What to compare ("differences", "similarities", "changes")
            
        Returns:
            Comparison analysis
        """
        if focus == "differences":
            prompt = "Compare these two images. What are the key differences?"
        elif focus == "similarities":
            prompt = "Compare these two images. What are the similarities?"
        else:
            prompt = "What has changed between these two images?"
        
        # Create composite image for analysis
        w, h = img1.size
        composite = Image.new("RGB", (w * 2, h), color="white")
        img1_rgb = img1.convert("RGB")
        img2_rgb = img2.convert("RGB")
        composite.paste(img1_rgb, (0, 0))
        composite.paste(img2_rgb, (w, 0))
        
        return self.analyse(composite, prompt)

    def read_text_from_image(self, img: Image.Image) -> str:
        """
        Extract text from an image (OCR).
        
        Args:
            img: PIL Image
            
        Returns:
            Extracted text
        """
        prompt = "Read and transcribe all text visible in this image. Return only the text."
        return self.analyse(img, prompt)

    def read_text_from_screenshot(self) -> str:
        """Extract text from current screen."""
        img = self.screenshot()
        if img is None:
            return "[VisionEngine Error] Could not capture screenshot"
        return self.read_text_from_image(img)

    def count_objects(self, img: Image.Image, object_type: str) -> str:
        """
        Count specific objects in an image.
        
        Args:
            img: PIL Image
            object_type: What to count (e.g., "cars", "people", "windows")
            
        Returns:
            Count analysis
        """
        prompt = f"Count the {object_type} in this image. Be specific about the count."
        return self.analyse(img, prompt)

    def detect_objects(self, img: Image.Image) -> str:
        """
        Detect and list objects in an image.
        
        Args:
            img: PIL Image
            
        Returns:
            List of detected objects
        """
        prompt = "List all objects you can see in this image. Be comprehensive."
        return self.analyse(img, prompt)

    def get_dominant_colors(self, img: Image.Image) -> str:
        """
        Describe the dominant colors in an image.
        
        Args:
            img: PIL Image
            
        Returns:
            Color analysis
        """
        prompt = "Describe the dominant colors in this image and their approximate distribution."
        return self.analyse(img, prompt)

    # ── Status & Diagnostics ────────────────────────────────────────────────
    
    def get_status(self) -> dict:
        """Get current vision engine status"""
        models = self._list_available_models()
        llava_models = [m for m in models if 'llava' in m.lower()]
        
        return {
            "ollama_running": self._is_ollama_available(),
            "ollama_url": self.host,
            "active_model": self.model,
            "available_models": models,
            "llava_models": llava_models,
            "has_llava": self._has_llava_model(),
            "last_analysis": self.last_result[:100] if self.last_result else None,
            "last_check": datetime.datetime.now().isoformat()
        }

    def print_status(self):
        """Print human-readable status"""
        status = self.get_status()
        
        print("\n" + "="*60)
        print("ARIA VISION ENGINE STATUS")
        print("="*60)
        print(f"✓ Ollama Running:     {status['ollama_running']}")
        print(f"  URL:                {status['ollama_url']}")
        print(f"  Active Model:       {status['active_model']}")
        print(f"  Available Models:   {', '.join(status['available_models']) if status['available_models'] else 'None'}")
        print(f"  LLaVA Models:       {', '.join(status['llava_models']) if status['llava_models'] else 'None'}")
        print(f"  Last Check:         {status['last_check']}")
        print("="*60 + "\n")


# ══════════════════════════════════════════════════════════════════════════════
# QUICK START / DEMO
# ══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    print("""
╔════════════════════════════════════════════════════════════════╗
║              ARIA VISION ENGINE v2                            ║
║         100% Local • Ollama Only • No API Keys                 ║
╚════════════════════════════════════════════════════════════════╝
    """)
    
    # Initialize
    vision = VisionEngine(
        ollama_host="http://localhost:11434",
        model="llava:7b"
    )
    
    # Check status
    vision.print_status()
    
    print("\n" + "="*60)
    print("USAGE EXAMPLES")
    print("="*60)
    
    print("""
# Example 1: Analyze current screen
desc = vision.see_screen("What application is open?")
print(desc)

# Example 2: Analyze image file
analysis = vision.see_image_file("screenshot.png", "Identify any errors or warnings")
print(analysis)

# Example 3: Extract text from screen (OCR)
text = vision.read_text_from_screenshot()
print(text)

# Example 4: Count objects
count = vision.count_objects(image, "windows")
print(count)

# Example 5: Watch screen for changes
def on_change(change_info):
    print(f"Screen changed: {change_info['description']}")

import threading
watch_thread = threading.Thread(
    target=vision.watch_screen,
    args=(on_change, 5),  # 5 second interval
    daemon=True
)
watch_thread.start()
    """)
    
    print("\nVision engine ready! It's completely local and requires no API keys.")
