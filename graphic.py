"""Draws the shareable pick graphic (1080x1350, Instagram portrait size) and the round logo."""
import base64
import io
import os

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
GREEN, NAVY, WHITE = "#2bff6e", "#12234f", "#ffffff"


def font(name, size):
    return ImageFont.truetype(os.path.join(HERE, name + ".ttf"), size)


def photo():
    return Image.open(os.path.join(HERE, "photo.jpg")).convert("RGB")


def logo_data():
    """Square crop around the face, as a data link. The page rounds it off."""
    img = photo().crop((80, 0, 600, 520)).resize((320, 320), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=86)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def wrap(text, f, width):
    lines = []
    for word in text.split():
        if lines and f.getlength(lines[-1] + " " + word) <= width:
            lines[-1] += " " + word
        else:
            lines.append(word)
    return lines


def draw_fit(d, text, name, box, biggest, fill, leading=1.0):
    """Largest wrapped text that fits inside box (x, y, width, height)."""
    x, y, w, h = box
    for size in range(biggest, 17, -2):
        f = font(name, size)
        lines = wrap(text, f, w)
        if max(f.getlength(s) for s in lines) <= w and len(lines) * size * leading <= h:
            break
    for i, line in enumerate(lines):
        d.text((x, y + i * size * leading), line, font=f, fill=fill)


def make(path, date, headline, price="", book="", game="", start="", lean=False):
    img = Image.new("RGB", (1080, 1350), GREEN)
    d = ImageDraw.Draw(img)
    draw_fit(d, "SlimPickz", "logo", (50, 20, 980, 230), 200, NAVY)
    me = photo().resize((520, 682), Image.LANCZOS)
    img.paste(me, (560, 270))
    d.text((55, 275), date, font=font("body", 36), fill=NAVY)
    draw_fit(d, headline, "headline", (55, 330, 470, 540 if lean else 570), 230, NAVY, 0.98)
    d.rectangle((0, 952, 1080, 1250), fill=NAVY)
    if lean:
        d.rectangle((0, 888, 1080, 952), fill=WHITE)
        d.text((55, 899), "Lean of the day. Not an official play.", font=font("body", 36), fill=NAVY)
    if price:
        d.text((55, 970), price, font=font("headline", 250), fill=GREEN)
        left = 55 + font("headline", 250).getlength(price) + 50
        room = 1025 - left
        draw_fit(d, "at " + book, "body", (left, 990, room, 60), 52, WHITE)
        draw_fit(d, game, "body", (left, 1065, room, 95), 38, WHITE, 1.2)
        draw_fit(d, start, "body", (left, 1175, room, 50), 38, GREEN)
    else:
        draw_fit(d, "No price was good enough. Sitting out is free.", "body", (55, 1000, 960, 210), 72, WHITE, 1.2)
    d.text((55, 1282), "21+  Estimates, not guarantees.  1-800-GAMBLER", font=font("body", 32), fill=NAVY)
    img.save(path)
