"""Reads a CSV file with a name and a number in each line, and gives back a picture with a bar for each."""

import csv
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

WIDTH, LINE, LEFT, RIGHT = 900, 48, 220, 120


def run(message, context):
    if not context.files:
        return "Send a CSV file with a name and a number in each line."
    context.step("Read the file")
    file = context.files[0]
    rows = read(file["path"])
    if not rows:
        return f"I found no line with a name and a number in {file['name']}."

    context.step("Draw")
    title = message.strip() if message.strip() != file["name"] else Path(file["name"]).stem
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder, "chart.png")
        draw(title, rows).save(path)
        context.file(path)
    most, _ = max(rows, key=lambda row: row[1])
    return f"Here is the chart of {len(rows)} lines. **{most}** has the most."


def read(path: str) -> list[tuple[str, float]]:
    rows = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.reader(f):
            try:
                rows.append((row[0].strip(), float(row[1])))
            except (IndexError, ValueError):  # the headings, or an empty line
                continue
    return rows[:30]


def draw(title: str, rows: list[tuple[str, float]]) -> Image.Image:
    image = Image.new("RGB", (WIDTH, 80 + LINE * len(rows) + 20), "white")
    pen, large, small = ImageDraw.Draw(image), ImageFont.load_default(26), ImageFont.load_default(18)
    pen.text((24, 24), title[:60], "#1b1b1b", large)
    longest = max(value for _, value in rows) or 1
    for at, (name, value) in enumerate(rows):
        top = 80 + at * LINE
        pen.text((LEFT - 14, top + LINE / 2), name[:22], "#1b1b1b", small, anchor="rm")
        end = LEFT + max(2, (WIDTH - LEFT - RIGHT) * max(0, value) / longest)
        pen.rounded_rectangle((LEFT, top + 8, end, top + LINE - 8), 4, "#2f6fde")
        pen.text((end + 10, top + LINE / 2), f"{value:g}", "#1b1b1b", small, anchor="lm")
    return image
