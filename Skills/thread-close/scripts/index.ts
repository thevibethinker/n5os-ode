import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const entrypoint = resolve(dirname(fileURLToPath(import.meta.url)), "close.py");
const result = Bun.spawnSync(["python3", entrypoint, ...process.argv.slice(2)], {
  stdin: "inherit",
  stdout: "inherit",
  stderr: "inherit",
});
process.exit(result.exitCode);
