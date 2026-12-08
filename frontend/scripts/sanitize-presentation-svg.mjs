import { readFileSync, writeFileSync } from "node:fs";
import { Resvg } from "@resvg/resvg-js";

const resvg = new Resvg(readFileSync(process.argv[2]), {
  fitTo: { mode: "width", value: 1400 },
  font: { loadSystemFonts: false },
});
writeFileSync(process.argv[3], resvg.render().asPng());
