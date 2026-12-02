import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const router = resolve(dirname(fileURLToPath(import.meta.url)), "router.py");
// Run only as an entrypoint; importing this module has no side effects.
if (import.meta.main) {
  const result = Bun.spawnSync(["python3", router, ...process.argv.slice(2)], {
    stdin: "inherit",
    stdout: "inherit",
    stderr: "inherit",
  });
  process.exit(result.exitCode);
}
