import { execFileSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import openapiTS, { astToString } from "openapi-typescript";

// Pixi supplies Python and the installed backend; no server or robot is needed.
const schema = JSON.parse(
  execFileSync("python", ["-m", "tari_engineering.export_openapi"], {
    encoding: "utf8",
    maxBuffer: 8 * 1024 * 1024,
  }),
);

const output = new URL("../src/api/schema.generated.ts", import.meta.url);
const ast = await openapiTS(schema, { alphabetize: true, defaultNonNullable: false });
const text =
  "// Generated from FastAPI OpenAPI. Do not edit manually.\n\n" +
  astToString(ast);

if (process.argv.includes("--check")) {
  if (readFileSync(output, "utf8") !== text) {
    console.error("API types are stale. Run generate-api.");
    process.exitCode = 1;
  } else {
    console.log("API types are up to date.");
  }
} else {
  writeFileSync(output, text, "utf8");
  console.log("Generated src/api/schema.generated.ts");
}
