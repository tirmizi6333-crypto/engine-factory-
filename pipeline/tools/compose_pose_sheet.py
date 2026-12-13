#!/usr/bin/env python3
"""Join the pose panels written by pose_sheet.py into one labelled sheet. usage: compose_pose_sheet.py <out.png> [title]"""
import json, sys, os
from PIL import Image, ImageDraw, ImageFont
out = sys.argv[1]; title = sys.argv[2] if len(sys.argv) > 2 else ""
panels = json.load(open(out + ".panels.json"))
ims = [Image.open(p).convert("RGB") for p, _ in panels]; w, h = ims[0].size
cols = 3; rows = (len(ims) + cols - 1) // cols; top = 30; lab = 20
S = Image.new("RGB", (cols * w, top + rows * (h + lab)), (30, 31, 34)); d = ImageDraw.Draw(S)
try: f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 14); fb = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 15)
except Exception: f = fb = ImageFont.load_default()
d.text((8, 7), title, fill=(235, 235, 235), font=fb)
for i, (im, (_, label)) in enumerate(zip(ims, panels)):
    x, y = (i % cols) * w, top + (i // cols) * (h + lab)
    d.text((x + 6, y + 2), label, fill=(255, 210, 120), font=f); S.paste(im, (x, y + lab))
S.save(out)
for p, _ in panels: os.remove(p)
os.remove(out + ".panels.json"); print(out)
