#!/usr/bin/env node
/**
 * Generate TypeScript OpenAPI schema types into src/core/api/generated/schema.d.ts.
 *
 * Resolution order for the OpenAPI specification source:
 *   1. First CLI argument (e.g. `npm run gen:api -- /path/to/openapi.json`)
 *   2. `OPENAPI_SOURCE` environment variable (URL or local file path)
 *   3. `http://localhost:8000/openapi.json` (default local FastAPI server)
 */

import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const webRoot = path.resolve(scriptDir, '..');
const outputPath = path.join(webRoot, 'src', 'core', 'api', 'generated', 'schema.d.ts');
const source = process.argv[2] || process.env.OPENAPI_SOURCE || 'http://localhost:8000/openapi.json';

fs.mkdirSync(path.dirname(outputPath), { recursive: true });

const binName = process.platform === 'win32' ? 'openapi-typescript.cmd' : 'openapi-typescript';
const localBin = path.join(webRoot, 'node_modules', '.bin', binName);

execFileSync(localBin, [source, '-o', outputPath], {
  cwd: webRoot,
  stdio: 'inherit',
});

const generated = fs.readFileSync(outputPath, 'utf8');
const header = [
  '/* eslint-disable */',
  '// AUTO-GENERATED FILE — DO NOT HAND-EDIT.',
  '// Regenerate via `npm run gen:api` (or `make web-gen-types` from repo root).',
  '',
].join('\n');

if (!generated.startsWith('/* eslint-disable */')) {
  fs.writeFileSync(outputPath, `${header}${generated}`, 'utf8');
}

console.log(`Generated OpenAPI types at ${path.relative(webRoot, outputPath)} from ${source}`);
