from collections import Counter
from datetime import datetime
from functools import lru_cache
from pathlib import Path
import json
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.table import Table, TableStyleInfo
from PIL import Image, ImageDraw, ImageFont


ROOT = Path("research/background_selection/si")
LATEST = ROOT / "usdrub_local_reviewed_v5_full2290_20261208_v1"
EARLIER = ROOT / "usdrub_local_reviewed_v3_20261208_v1"
BUILD = Path(__file__).resolve().parent
OUT = BUILD.parent / "USD_RUB_Background_Not_Included.xlsx"


def jsonl(path):
    with path.open(encoding="utf-8-sig") as file:
        return [json.loads(line) for line in file if line.strip()]


def read(path):
    return json.loads(path.read_bytes())


decisions = jsonl(LATEST / "decisions.jsonl")
selected = {row["source_id"] for row in jsonl(LATEST / "selected_background.jsonl")}
current_review = read(LATEST / "source_review.json")
notes = {**read(EARLIER / "editorial_review.json")["held_includes"], **current_review["hold"]}
miss = current_review["reviewed_false_negative"]
notes[miss["source_id"]] = f"Reviewed miss. {miss['assessment']}"
outside = sorted((row for row in decisions if row["source_id"] not in selected),
                 key=lambda row: (datetime.fromisoformat(row["publication_time"]), row["source_id"]),
                 reverse=True)
counts = Counter(row["decision"] for row in outside)
assert len({r["source_id"] for r in decisions}) == len(decisions) == 2290
assert len(selected) == 23 and len(outside) == 2267
assert counts == {"exclude": 2093, "uncertain": 145, "include": 29}
assert set(notes) - {miss["source_id"]} == {r["source_id"] for r in outside if r["decision"] == "include"}

labels = {"exclude": "Excluded by model", "uncertain": "Uncertain", "include": "Withheld after source review"}
header = 9
columns = [
    ("Published (UTC)", 21),
    ("Source", 16),
    ("Background outcome", 29),
    ("Original message", 62),
    ("Model reason", 53),
    ("Source review", 44),
    ("Source ID", 23),
    ("Source URL", 42),
]
sheet_title = "Outside Background"
workbook = Workbook()
sheet = workbook.active
sheet.title = sheet_title
sheet.sheet_view.showGridLines = False
sheet.sheet_properties.tabColor = "1F3653"
sheet.freeze_panes = "D10"

ink = "192D42"
navy = "1F3653"
blue = "1E5385"
sheet["A2"] = "USD/RUB posts outside Background"
sheet["A2"].font = Font(name="Arial", size=15, bold=True, color=navy)
sheet.row_dimensions[2].height = 23
sheet["A3"] = "MarketTwits and MarketFeed · 2023–2026 · GLM-5.3 Low"
sheet["A3"].font = Font(name="Arial", italic=True, size=10, color=ink)
for i, (metric, count, category, subtotal) in enumerate((
    ("Outside Background", len(outside), "Excluded by model", counts["exclude"]),
    ("Judged", len(decisions), "Uncertain", counts["uncertain"]),
    ("In Background", len(selected), "Withheld after source review", counts["include"]),
), start=5):
    for j, value in enumerate((metric, count, category, subtotal), start=1):
        cell = sheet.cell(i, j, value)
        cell.font = Font(name="Arial", size=10, color=ink, bold=i == 5 and j < 3)
        cell.alignment = Alignment(horizontal="left", vertical="center")
        if j in (2, 4):
            cell.number_format = "#,##0"
    sheet.row_dimensions[i].height = 17

for i, (caption, width) in enumerate(columns, start=1):
    cell = sheet.cell(header, i, caption)
    sheet.column_dimensions[cell.column_letter].width = width
    cell.fill = PatternFill("solid", fgColor=navy)
    cell.font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
    cell.alignment = Alignment(horizontal="center", vertical="center")
sheet.row_dimensions[header].height = 22

body_font = Font(name="Arial", size=10, color=ink)
link_font = Font(name="Arial", size=10, color=blue, underline="single")
wrap = Alignment(vertical="top", wrap_text=True)
top = Alignment(vertical="top")
font_dir = Path("C:/Windows/Fonts")
regular = ImageFont.truetype(str(font_dir / "arial.ttf"), 13)
bold = ImageFont.truetype(str(font_dir / "arialbd.ttf"), 13)
large = ImageFont.truetype(str(font_dir / "arialbd.ttf"), 19)
widths = [151, 116, 206, 441, 378, 315, 168, 301]


@lru_cache(maxsize=2048)
def glyph_width(character):
    return regular.getlength(character)


def wrapped_lines(text, width):
    output = []
    for paragraph in text.splitlines():
        line = ""
        used = 0.0
        for word in paragraph.split():
            length = sum(map(glyph_width, word))
            if line and used + glyph_width(" ") + length > width:
                output.append(line)
                line, used = "", 0.0
            if length > width:
                for char in word:
                    char_width = glyph_width(char)
                    if used + char_width > width:
                        output.append(line)
                        line, used = "", 0.0
                    line += char
                    used += char_width
            else:
                used += length + (glyph_width(" ") if line else 0)
                line = f"{line} {word}" if line else word
        output.append(line)
    return output or [""]


data_rows = []
for index, row in enumerate(outside, start=header + 1):
    side = "MarketTwits" if row["source_id"].startswith("markettwits:") else "MarketFeed"
    when = datetime.fromisoformat(row["publication_time"]).replace(tzinfo=None)
    data = (when, side, labels[row["decision"]], row["text"], row["reason"],
            notes.get(row["source_id"], ""), row["source_id"], row["permalink"])
    data_rows.append(data)
    for j, value in enumerate(data, start=1):
        cell = sheet.cell(index, j, value)
        if isinstance(value, str):
            assert len(value) <= 32767
            cell.data_type = "s"
        cell.font = body_font
        cell.alignment = wrap if j in (4, 5, 6) else top
        if j == 1:
            cell.number_format = "yyyy-mm-dd hh:mm:ss"
        if j == 8:
            cell.hyperlink = value
            cell.font = link_font
    height = max(len(wrapped_lines(data[j], widths[j] - 18)) for j in (3, 4, 5))
    sheet.row_dimensions[index].height = max(25, min(409, 12.5 * height + 9))

table = Table(displayName="USDRUBOutsideBackground", ref=f"A{header}:H{header + len(outside)}")
table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True,
                                     showColumnStripes=False, showFirstColumn=False, showLastColumn=False)
sheet.add_table(table)
workbook.save(OUT)

check = load_workbook(OUT)
checked = check[sheet_title]
assert checked.max_row == header + len(data_rows) and checked.freeze_panes == "D10"
assert checked.tables["USDRUBOutsideBackground"].ref == f"A{header}:H{header + len(data_rows)}"
assert [checked[f"{col}{row}"].value for row in range(5, 8) for col in ("B", "D")] == [2267, 2093, 2290, 145, 23, 29]
for offset, expected in enumerate(data_rows, start=header + 1):
    actual = [checked.cell(offset, j).value for j in range(1, 9)]
    assert actual[0] == expected[0]
    assert tuple("" if value is None else value for value in actual[1:]) == expected[1:]
    assert checked.cell(offset, 8).hyperlink.target == expected[7]
    assert not any(checked.cell(offset, j).data_type == "f" for j in range(1, 9))
check.close()

# Render a bounded preview of the worksheet's summary and first few rows.
origin = [14]
for width in widths:
    origin.append(origin[-1] + width)
preview = Image.new("RGB", (origin[-1] + 14, 640), "white")
draw = ImageDraw.Draw(preview)
draw.text((14, 23), sheet["A2"].value, fill=f"#{navy}", font=large)
draw.text((14, 50), sheet["A3"].value, fill=f"#{ink}", font=regular)
for i in range(5, 8):
    for j in range(1, 5):
        draw.text((origin[j - 1] + 3, 72 + 19 * (i - 5)), str(sheet.cell(i, j).value),
                  fill=f"#{ink}", font=bold if i == 5 and j <= 2 else regular)
y = 142
draw.rectangle((origin[0], y, origin[-1], y + 26), fill=f"#{navy}")
for j, (caption, _) in enumerate(columns):
    draw.text((origin[j] + 5, y + 6), caption, fill="white", font=bold)
y += 26
for i, values in enumerate(data_rows[:3], start=header + 1):
    height = round(sheet.row_dimensions[i].height * 4 / 3)
    if i % 2:
        draw.rectangle((origin[0], y, origin[-1], y + height), fill="#EAF1F8")
    for j, value in enumerate(values):
        display = value.strftime("%Y-%m-%d %H:%M:%S") if isinstance(value, datetime) else str(value)
        if j in (3, 4, 5):
            display = "\n".join(wrapped_lines(display, widths[j] - 18))
        draw.multiline_text((origin[j] + 5, y + 4), display, fill=f"#{blue if j == 7 else ink}",
                            font=regular, spacing=3)
    y += height
preview.crop((0, 0, preview.width, min(preview.height, y + 10))).save(BUILD / "preview.png")
print(f"Verified {len(data_rows):,} Excel rows with exact original text, decisions, timestamps and clickable URLs.")
