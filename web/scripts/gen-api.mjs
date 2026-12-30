import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const webRoot = path.resolve(scriptDir, "..");
const outPath = path.join(webRoot, "src", "api", "schema.d.ts");
const openapiBin = path.join(webRoot, "node_modules", ".bin", "openapi-typescript");

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "mini-chef-openapi-"));
const specPath = path.join(tmpDir, "openapi.json");

try {
  execFileSync(
    "uv",
    ["run", "--directory", "../engine", "python", "-m", "engine.export_openapi", "--output", specPath],
    { cwd: webRoot, stdio: "inherit" },
  );
  fs.mkdirSync(path.dirname(outPath), { recursive: true });
  execFileSync(openapiBin, [specPath, "-o", outPath], {
    cwd: webRoot,
    stdio: "inherit",
  });
} finally {
  fs.rmSync(tmpDir, { recursive: true, force: true });
}
