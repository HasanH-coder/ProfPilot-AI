// Shared by the editor canvas and the exporter (scripts/render-powerpoint.mjs); backend/app/powerpoint/preview.py
// ports it as column_aligns.

const numeric = /^[^A-Za-z]*\d[^A-Za-z]*$/;

/** A ruled table's column aligns right when every body cell is a number ("73.1%", "−3.0", "16/24"), else left. */
export function columnAligns(rows) {
  const body = rows.slice(1);
  return rows[0].map((_, column) => body.length && body.every((row) => numeric.test(row[column].trim())) ? "right" : "left");
}
