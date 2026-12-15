"""Generate a high-resolution Command glyph icon for Windows packaging."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SIZE = 1024


def main():
    glyph = Image.new("L", (SIZE, SIZE))
    font = ImageFont.truetype("C:/Windows/Fonts/seguisym.ttf", 700)
    ImageDraw.Draw(glyph).text((0, -150), "⌘", font=font, fill=255)
    glyph = glyph.crop(glyph.getbbox())
    glyph.thumbnail((650, 650), Image.Resampling.LANCZOS)
    icon = Image.new("RGBA", (SIZE, SIZE))
    ImageDraw.Draw(icon).rounded_rectangle((24, 24, SIZE-25, SIZE-25), radius=220, fill="#202124")
    position = ((SIZE-glyph.width)//2, (SIZE-glyph.height)//2)
    icon.paste("#FFFFFF", position + (position[0]+glyph.width, position[1]+glyph.height), glyph)
    icon.save(ROOT / "assets/assistant.ico", sizes=[(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
    icon.resize((256, 256), Image.Resampling.LANCZOS).save(ROOT / "assets/assistant-icon.png")


if __name__ == "__main__":
    main()
