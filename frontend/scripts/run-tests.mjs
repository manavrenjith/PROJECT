import esbuild from 'esbuild';
import { mkdir, rm } from 'node:fs/promises';
import { spawnSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(__dirname, '..');
const tmpDir = path.join(frontendRoot, 'node_modules', '.tmp-test');
const outfile = path.join(tmpDir, 'adaptive.test.mjs');

await mkdir(tmpDir, { recursive: true });

const entryPoints = [
  path.join(frontendRoot, 'src', '__tests__', 'adaptive.test.tsx'),
  path.join(frontendRoot, 'src', '__tests__', 'adminMetrics.test.ts'),
  path.join(frontendRoot, 'src', '__tests__', 'adaptiveUiStates.test.tsx'),
];

try {
  for (const ep of entryPoints) {
    const out = path.join(tmpDir, `${path.basename(ep)}.mjs`);
    await esbuild.build({
      entryPoints: [ep],
      outfile: out,
      bundle: true,
      platform: 'node',
      format: 'esm',
      packages: 'external',
      jsx: 'automatic',
      target: 'node22',
      define: {
        'import.meta.env': JSON.stringify({
          VITE_API_BASE_URL: '/api/v1',
          VITE_MOCK_API: '0',
        }),
      },
    });

    const res = spawnSync(process.execPath, ['--test', out], {
      stdio: 'inherit',
      cwd: frontendRoot,
    });
    if ((res.status ?? 1) !== 0) {
      process.exitCode = res.status ?? 1;
    }
  }
} finally {
  await rm(tmpDir, { recursive: true, force: true });
}
