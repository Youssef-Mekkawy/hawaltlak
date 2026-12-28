"""Draws made-up transfer screenshots. No real payment data and no InstaPay artwork."""
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont


def draw(amount="2,700", reference="100200300459", date="24 Oct 2026 04:48 PM",
         sender="karim.adel@instapay", receiver="01000000001", label="Instapay",
         title="Transaction Successful", icon="phone", width=930):
    im = Image.new("RGB", (930, 1600), "white")
    d = ImageDraw.Draw(im)

    def text(x, y, t, size=34, fill="#1c1f24", anchor="lm"):
        d.text((x, y), t, font=ImageFont.load_default(size), fill=fill, anchor=anchor)

    text(465, 60, title, anchor="mm")
    d.ellipse((395, 170, 535, 310), fill="#12c79a")
    w = d.textlength(amount, font=ImageFont.load_default(86))
    x = 465 - (w + 130) / 2
    text(x, 480, amount, 86, "#000000")
    text(x + w + 18, 490, "EGP", 54, "#ee6c3d")
    text(465, 560, "Transfer Amount", 28, "#a5a9b2", "mm")
    text(230, 650, "From", 28, "#a5a9b2")
    text(230, 710, sender)
    text(230, 770, "KARIM ADEL", 32, "#a5a9b2")
    text(230, 890, "To", 28, "#a5a9b2")
    text(290, 890, label, 30)
    text(230, 950, "SARA MAGDY", 32)
    text(230, 1010, receiver)
    if icon == "phone":
        d.rounded_rectangle((85, 890, 125, 960), 8, outline="#ee5a1f", width=7)
    elif icon == "wallet":
        d.rounded_rectangle((72, 900, 142, 956), 8, outline="#ee5a1f", width=7)
    if reference:
        text(60, 1150, "Reference", 30, "#a5a9b2")
        text(870, 1150, reference, anchor="rm")
    if date:
        text(60, 1240, "Date:", 30, "#a5a9b2")
        text(870, 1240, date, anchor="rm")
        text(60, 1330, "Note", 30, "#a5a9b2")
        text(870, 1330, "Living Expenses", anchor="rm")
    img = cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)
    return cv2.resize(img, None, fx=width / 930, fy=width / 930, interpolation=cv2.INTER_AREA)


def iban(account="00000100000000123"):
    """A made-up Egyptian IBAN with correct check digits."""
    body = "00100001" + account
    n = int(body + "141600") % 97
    return f"EG{98 - n:02d}{body}"
