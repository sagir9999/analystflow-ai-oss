import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const frontendDir = path.resolve(__dirname, "..");
const repoRoot = path.resolve(frontendDir, "..");
const backendDir = path.join(repoRoot, "backend");

function getFreePort(excludePort = null) {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const addr = server.address();
      if (!addr || typeof addr === "string") {
        server.close(() => reject(new Error("Failed to resolve ephemeral port")));
        return;
      }
      const { port } = addr;
      server.close((err) => {
        if (err) {
          reject(err);
          return;
        }
        if (excludePort !== null && port === excludePort) {
          getFreePort(excludePort).then(resolve, reject);
          return;
        }
        resolve(port);
      });
    });
  });
}

function resolveBackendBinaries() {
  const venvScripts = path.join(
    backendDir,
    ".venv",
    process.platform === "win32" ? "Scripts" : "bin",
  );
  const pythonBin = path.join(venvScripts, process.platform === "win32" ? "python.exe" : "python");
  const alembicBin = path.join(venvScripts, process.platform === "win32" ? "alembic.exe" : "alembic");
  if (!fs.existsSync(pythonBin)) {
    throw new Error(`Backend venv python binary not found at ${pythonBin}`);
  }
  if (!fs.existsSync(alembicBin)) {
    throw new Error(`Backend venv alembic binary not found at ${alembicBin}`);
  }
  return { pythonBin, alembicBin };
}

function runStepSync(bin, args, cwd, env, label) {
  const res = spawnSync(bin, args, {
    cwd,
    env,
    encoding: "utf-8",
    stdio: "pipe",
  });
  if (res.status !== 0) {
    throw new Error(`${label} failed (exit ${res.status}):\n${res.stdout}\n${res.stderr}`);
  }
}

async function waitForReady(url, label, proc, logPath, timeoutMs = 25_000) {
  const deadline = Date.now() + timeoutMs;
  let lastError = "no response";
  while (Date.now() < deadline) {
    if (proc && proc.exitCode !== null) {
      const logTail = fs.existsSync(logPath)
        ? fs.readFileSync(logPath, "utf-8").slice(-2000)
        : "<no log>";
      throw new Error(`${label} exited prematurely with code ${proc.exitCode}.\n${logTail}`);
    }
    try {
      const resp = await fetch(url, { cache: "no-store" });
      if (resp.status === 200) {
        const body = await resp.json();
        if (body?.foundation_ready === true) {
          return;
        }
        lastError = `foundation_ready=${String(body?.foundation_ready)}`;
      } else {
        lastError = `HTTP ${resp.status}`;
      }
    } catch (err) {
      lastError = err instanceof Error ? err.message : String(err);
    }
    await new Promise((r) => setTimeout(r, 350));
  }
  throw new Error(`${label} readiness probe at ${url} timed out: ${lastError}`);
}

async function stopChildProcess(proc) {
  if (!proc || proc.exitCode !== null) return;
  proc.kill("SIGTERM");
  const deadline = Date.now() + 4000;
  while (proc.exitCode === null && Date.now() < deadline) {
    await new Promise((r) => setTimeout(r, 100));
  }
  if (proc.exitCode === null) {
    proc.kill("SIGKILL");
  }
}

function assertOwnedTempDir(targetPath) {
  const resolved = path.resolve(targetPath);
  const expectedBase = path.resolve(os.tmpdir());
  if (
    path.dirname(resolved) !== expectedBase ||
    !path.basename(resolved).startsWith("analystflow-e2e-")
  ) {
    throw new Error(`Refusing cleanup of non-harness temp directory: ${resolved}`);
  }
}

async function main() {
  const nextBin = path.join(frontendDir, "node_modules", "next", "dist", "bin", "next");
  const playwrightCli = path.join(frontendDir, "node_modules", "@playwright", "test", "cli.js");
  if (!fs.existsSync(path.join(frontendDir, ".next", "BUILD_ID"))) {
    throw new Error("Missing built Next.js output (.next/BUILD_ID). Run `npm run build` first.");
  }

  const { pythonBin, alembicBin } = resolveBackendBinaries();
  const bePort = await getFreePort();
  const fePort = await getFreePort(bePort);
  const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), "analystflow-e2e-"));
  const posixTmp = tmpRoot.replace(/\\/g, "/");
  const beLogPath = path.join(tmpRoot, "backend.log");
  const feLogPath = path.join(tmpRoot, "frontend.log");

  const beEnv = {
    ...process.env,
    LOCAL_RUNTIME_ROOT: tmpRoot,
    DATABASE_URL: `sqlite:///${posixTmp}/database/analystflow.db`,
    CHECKPOINT_DATABASE_URL: `sqlite:///${posixTmp}/checkpoints/langgraph.db`,
    BACKEND_HOST: "127.0.0.1",
    BACKEND_PORT: String(bePort),
    FRONTEND_URL: `http://127.0.0.1:${fePort}`,
    CORS_ALLOWED_ORIGINS: JSON.stringify([`http://127.0.0.1:${fePort}`]),
    LOG_LEVEL: "WARNING",
  };

  const feEnv = {
    ...process.env,
    NEXT_PUBLIC_APP_NAME: "AnalystFlow AI",
    BACKEND_API_BASE_URL: `http://127.0.0.1:${bePort}`,
    BACKEND_ALLOWED_PORTS: String(bePort),
    ANALYSTFLOW_ALLOWED_ORIGIN: `http://127.0.0.1:${fePort}`,
    NODE_ENV: "production",
    PORT: String(fePort),
    HOSTNAME: "127.0.0.1",
    E2E_BASE_URL: `http://127.0.0.1:${fePort}`,
  };

  let beProc = null;
  let feProc = null;
  let pwProc = null;
  let beLogFd = null;
  let feLogFd = null;

  const cleanup = async () => {
    await stopChildProcess(pwProc);
    await stopChildProcess(feProc);
    await stopChildProcess(beProc);
    for (const fd of [feLogFd, beLogFd]) {
      if (fd !== null) {
        try {
          fs.closeSync(fd);
        } catch {
          // ignore already closed descriptor
        }
      }
    }
    feLogFd = null;
    beLogFd = null;
    assertOwnedTempDir(tmpRoot);
    fs.rmSync(tmpRoot, { recursive: true, force: true });
  };

  const onSignal = (sig) => {
    void cleanup().finally(() => process.exit(sig === "SIGINT" ? 130 : 143));
  };
  process.once("SIGINT", onSignal);
  process.once("SIGTERM", onSignal);

  try {
    runStepSync(alembicBin, ["upgrade", "head"], backendDir, beEnv, "alembic upgrade head");
    runStepSync(
      pythonBin,
      ["-m", "analystflow", "provision-dev-identity"],
      backendDir,
      beEnv,
      "provision-dev-identity",
    );
    runStepSync(
      pythonBin,
      ["-m", "analystflow", "provision-dev-workspace"],
      backendDir,
      beEnv,
      "provision-dev-workspace",
    );

    beLogFd = fs.openSync(beLogPath, "a");
    feLogFd = fs.openSync(feLogPath, "a");

    beProc = spawn(pythonBin, ["-m", "analystflow"], {
      cwd: backendDir,
      env: beEnv,
      stdio: ["ignore", beLogFd, beLogFd],
    });
    feProc = spawn(process.execPath, [nextBin, "start", "-H", "127.0.0.1", "-p", String(fePort)], {
      cwd: frontendDir,
      env: feEnv,
      stdio: ["ignore", feLogFd, feLogFd],
    });

    await waitForReady(`http://127.0.0.1:${bePort}/health/ready`, "Backend", beProc, beLogPath);
    await waitForReady(
      `http://127.0.0.1:${fePort}/api/bff/health/ready`,
      "Frontend BFF",
      feProc,
      feLogPath,
    );

    const pwArgs = [playwrightCli, "test", ...process.argv.slice(2)];
    const exitCode = await new Promise((resolve) => {
      pwProc = spawn(process.execPath, pwArgs, {
        cwd: frontendDir,
        env: feEnv,
        stdio: "inherit",
      });
      pwProc.on("exit", (code) => resolve(code ?? 1));
    });
    if (exitCode !== 0) {
      for (const [label, logPath] of [
        ["Backend log tail", beLogPath],
        ["Frontend log tail", feLogPath],
      ]) {
        if (fs.existsSync(logPath)) {
          const content = fs.readFileSync(logPath, "utf-8").trim();
          if (content) {
            console.error(`\n--- ${label} ---\n${content.slice(-4000)}\n--- End ${label} ---`);
          }
        }
      }
      process.exitCode = exitCode;
    }
  } finally {
    process.removeListener("SIGINT", onSignal);
    process.removeListener("SIGTERM", onSignal);
    await cleanup();
  }
}

main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
