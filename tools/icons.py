"""Makes an app's four icons (needs Pillow). The unit scales the whole canvas, so the drawing keeps to the sizes that other apps have."""
import os
from PIL import Image, ImageDraw, ImageFont

SIZES = {"app_pane": (84, 56), "icon": (84, 56), "mini": (80, 54), "tile_icon": (176, 120)}      # canvas, drawing


def disc(colour):
    big = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    d.ellipse([12, 12, 1012, 1012], fill=colour)
    return big, d


def letter(text, colour):
    big, d = disc(colour)
    d.text((512, 512), text, font=ImageFont.load_default(620), fill="white", anchor="mm")
    return big


def link(colour="#1f6aa8"):
    """a laptop's screen and an arrow into it"""
    big, d = disc(colour)
    d.rounded_rectangle([232, 300, 792, 680], 36, outline="white", width=52)
    d.rounded_rectangle([172, 716, 852, 772], 28, fill="white")
    d.polygon([(512, 600), (412, 480), (612, 480)], fill="white")
    d.rectangle([484, 384, 540, 490], fill="white")
    return big


def save(pic, folder):
    os.makedirs(folder, exist_ok=True)
    pic = pic.crop(pic.getchannel("A").getbbox())
    for name, (canvas, size) in SIZES.items():
        im = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
        im.alpha_composite(pic.resize((size, size), Image.LANCZOS), ((canvas - size) // 2,) * 2)
        im.save(os.path.join(folder, name + ".png"))
