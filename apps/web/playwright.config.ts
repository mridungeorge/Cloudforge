import { defineConfig } from "@playwright/test";
import { tmpdir } from "node:os";
import path from "node:path";

const apiPort = Number(process.env.E2E_API_PORT ?? 8821);
const webPort = Number(process.env.E2E_WEB_PORT ?? 8822);
const root = path.resolve(import.meta.dirname, "../..");
const python =
  process.env.PYTHON ??
  path.join(root, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");

export default defineConfig({
  testDir: "e2e",
  timeout: 90_000,
  use: { baseURL: `http://127.0.0.1:${webPort}`, viewport: { width: 1920, height: 940 } },
  // Never reuse a server already listening: it may be something else on this machine.
  webServer: [
    {
      command: `"${python}" apps/web/e2e/api_server.py ${apiPort}`,
      cwd: root,
      url: `http://127.0.0.1:${apiPort}/health`,
      env: {
        CLOUDFORGE_DB: path.join(tmpdir(), `cloudforge-e2e-${Date.now()}.db`),
        // Reset links go to the API log, so the sign-in page offers "Forgot your password?".
        CLOUDFORGE_MAIL: "log",
        // Every test signs somebody up from one address, which the real hourly limit would refuse.
        CLOUDFORGE_LOGINS_PER_HOUR: "500",
      },
      reuseExistingServer: false,
    },
    {
      command: `pnpm exec next build && pnpm exec next start -H 127.0.0.1 -p ${webPort}`,
      url: `http://127.0.0.1:${webPort}`,
      env: { CLOUDFORGE_API_URL: `http://127.0.0.1:${apiPort}` },
      reuseExistingServer: false,
      timeout: 300_000,
    },
  ],
});
