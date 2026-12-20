import assert from "node:assert/strict";
import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { SpreadsheetFile, Workbook } from "@oai/artifact-tool";

const build = path.dirname(fileURLToPath(import.meta.url));
const out = path.dirname(build);
const source = path.resolve("research/background_selection/si");
const latest = path.join(source, "usdrub_local_reviewed_v5_full2290_20261208_v1");
const earlier = path.join(source, "usdrub_local_reviewed_v3_20261208_v1");
async function json(folder, name) {
  return JSON.parse(await fs.readFile(path.join(folder, name), "utf8"));
}
async function jsonl(folder, name) {
  return (await fs.readFile(path.join(folder, name), "utf8"))
    .split(/\r?\n/).filter(Boolean).map((line) => JSON.parse(line));
}

const [decisions, included, currentReview, earlierReview] = await Promise.all([
  jsonl(latest, "decisions.jsonl"), jsonl(latest, "selected_background.jsonl"),
  json(latest, "source_review.json"), json(earlier, "editorial_review.json"),
]);
const includedIds = new Set(included.map((row) => row.source_id));
const heldNotes = { ...earlierReview.held_includes, ...currentReview.hold };
const falseNegative = currentReview.reviewed_false_negative;
const counts = { exclude: 0, uncertain: 0, include: 0 };
const outcomes = {
  exclude: "Excluded by model",
  uncertain: "Uncertain",
  include: "Withheld after source review",
};
const remaining = decisions.filter((r) => !includedIds.has(r.source_id))
  .sort((a, b) => b.publication_time.localeCompare(a.publication_time) || a.source_id.localeCompare(b.source_id));
assert.equal(new Set(decisions.map((r) => r.source_id)).size, 2290);
assert.equal(includedIds.size, 23);
assert.equal(remaining.length, 2267);

function literal(value) {
  assert.ok(value.length <= 32767, "Excel text limit exceeded");
  return value.startsWith("=") ? `'${value}` : value;
}

const values = remaining.map((row) => {
  counts[row.decision]++;
  let note = heldNotes[row.source_id] ?? "";
  if (row.decision === "include") assert.ok(note, `Missing source review for ${row.source_id}`);
  if (row.source_id === falseNegative.source_id) note = `Reviewed miss. ${falseNegative.assessment}`;
  const timestamp = new Date(row.publication_time);
  assert.ok(Number.isFinite(timestamp.getTime()));
  return [timestamp, row.source_id.startsWith("markettwits:") ? "MarketTwits" : "MarketFeed",
    outcomes[row.decision], literal(row.text), literal(row.reason), literal(note), row.source_id, row.permalink];
});
assert.deepEqual(counts, { exclude: 2093, uncertain: 145, include: 29 });

const workbook = Workbook.create();
const sheet = workbook.worksheets.add("Outside Background");
sheet.showGridLines = false;
sheet.tabColor = "#1F3653";
const header = 9;
const first = header + 1;
const last = header + values.length;
const all = sheet.getRange(`A2:H${last}`);
all.format.font.name = "Arial";
all.format.font.size = 10;
all.format.font.color = "#192D42";
all.format.verticalAlignment = "top";
const widths = { A: 143, B: 105, C: 185, D: 435, E: 340, F: 320, G: 149, H: 223 };
for (const [col, width] of Object.entries(widths)) sheet.getRange(`${col}1:${col}${last}`).format.columnWidthPx = width;

sheet.getRange("A2").values = [["USD/RUB posts outside Background"]];
sheet.getRange("A2").format.font.size = 15;
sheet.getRange("A2").format.font.bold = true;
sheet.getRange("A2:H2").format.rowHeightPx = 29;
sheet.getRange("A3").values = [["MarketTwits and MarketFeed · 2023–2026 · GLM-5.3 Low"]];
sheet.getRange("A3").format.font.italic = true;
sheet.getRange("A5:B7").values = [[
  "Outside Background", remaining.length], ["Judged", decisions.length], ["In reviewed Background", includedIds.size]];
sheet.getRange("C5:D7").values = [
  ["Excluded by model", counts.exclude], ["Uncertain", counts.uncertain],
  ["Withheld after source review", counts.include],
];
sheet.getRange("B5:B7").setNumberFormat("#,##0");
sheet.getRange("D5:D7").setNumberFormat("#,##0");
sheet.getRange("B5:B7").format.horizontalAlignment = "left";
sheet.getRange("D5:D7").format.horizontalAlignment = "left";
sheet.getRange("A5:D7").format.rowHeightPx = 19;
sheet.getRange("A5:B5").format.font.bold = true;

sheet.getRange(`A${header}:H${last}`).values = [[
  "Published (UTC)", "Source", "Background outcome", "Original message", "Model reason",
  "Source review", "Source ID", "Source URL",
], ...values];
const table = sheet.tables.add(`A${header}:H${last}`, true, "USD_RUB_OutsideBackground");
table.style = "TableStyleMedium2";
table.showBandedRows = true;
table.showFilterButton = true;
const headings = sheet.getRange(`A${header}:H${header}`);
headings.format.fill = "#1F3653";
headings.format.font.color = "#FFFFFF";
headings.format.font.bold = true;
headings.format.verticalAlignment = "center";
headings.format.horizontalAlignment = "center";
headings.format.rowHeightPx = 26;
sheet.getRange(`A${first}:A${last}`).setNumberFormat("yyyy-mm-dd hh:mm:ss");
sheet.getRange(`D${first}:F${last}`).format.wrapText = true;
sheet.getRange(`H${first}:H${last}`).format.font.color = "#1E5385";
sheet.freezePanes.freezeRows(header);

function lines(text, width) {
  return text.split(/\r\n|\n|\r/).reduce((total, line) => total + Math.max(1, Math.ceil(line.length / width)), 0);
}
for (const [i, row] of values.entries()) {
  const n = Math.max(lines(row[3], 61), lines(row[4], 49), lines(row[5], 44));
  sheet.getRange(`A${first + i}:H${first + i}`).format.rowHeightPx = Math.max(32, Math.min(540, 15 * n + 9));
}

workbook.recalculate();
const check = await workbook.inspect({
  kind: "table", range: "Outside Background!A5:D9", include: "values,formulas",
  tableMaxRows: 5, tableMaxCols: 4, maxChars: 1600,
});
console.log(check.ndjson);
const preview = await workbook.render({
  sheetName: "Outside Background", range: "A1:H12", scale: 1, format: "png",
});
await fs.writeFile(path.join(build, "preview.png"), new Uint8Array(await preview.arrayBuffer()));
const file = await SpreadsheetFile.exportXlsx(workbook);
await file.save(path.join(out, "USD_RUB_Background_Not_Included.xlsx"));
console.log(JSON.stringify({ records: values.length, counts, lastExcelRow: last }));
