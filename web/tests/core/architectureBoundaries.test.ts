// @vitest-environment node
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { ESLint } from 'eslint';
import { describe, expect, it } from 'vitest';

const testsDir = path.dirname(fileURLToPath(import.meta.url));
const webRoot = path.resolve(testsDir, '..', '..');

const eslint = new ESLint({
  cwd: webRoot,
  overrideConfigFile: path.join(webRoot, 'eslint.config.js'),
});

async function lintSnippet(code: string, relativeFilePath: string) {
  const results = await eslint.lintText(code, {
    filePath: path.join(webRoot, relativeFilePath),
  });
  return results[0]?.messages ?? [];
}

describe('ESLint architecture boundaries (Section 1.3)', () => {
  it('forbids src/core/ from importing from src/components/ or src/features/', async () => {
    const coreToComponents = await lintSnippet(
      `import { StatusBadge } from '@/components/data-display/StatusBadge';\nexport const x = StatusBadge;\n`,
      'src/core/api/test-sample.ts',
    );
    expect(coreToComponents.some((m) => m.severity === 2)).toBe(true);

    const coreToFeaturesRel = await lintSnippet(
      `import { IssuersListPage } from '../../features/issuers';\nexport const y = IssuersListPage;\n`,
      'src/core/api/test-sample.ts',
    );
    expect(coreToFeaturesRel.some((m) => m.severity === 2)).toBe(true);
  });

  it('forbids src/components/ from importing from src/features/', async () => {
    const componentsToFeatures = await lintSnippet(
      `import { issuersRoutes } from '@/features/issuers';\nexport const x = issuersRoutes;\n`,
      'src/components/data-display/Sample.tsx',
    );
    expect(componentsToFeatures.some((m) => m.severity === 2)).toBe(true);
  });

  it('allows src/components/ to import from src/core/', async () => {
    const componentsToCore = await lintSnippet(
      `import { formatHalfOpenInterval } from '@/core/utils/dates';\nexport const label = formatHalfOpenInterval('2024-01-01', null);\n`,
      'src/components/data-display/Sample.tsx',
    );
    expect(componentsToCore.filter((m) => m.severity === 2)).toEqual([]);
  });

  it('forbids cross-feature internal imports while allowing index.ts barrel imports', async () => {
    const deepAlias = await lintSnippet(
      `import { fetchIssuer } from '@/features/issuers/api';\nexport const x = fetchIssuer;\n`,
      'src/features/instruments/pages/Sample.tsx',
    );
    expect(deepAlias.some((m) => m.severity === 2)).toBe(true);

    const deepRelative = await lintSnippet(
      `import { fetchIssuer } from '../../issuers/api';\nexport const x = fetchIssuer;\n`,
      'src/features/instruments/pages/Sample.tsx',
    );
    expect(deepRelative.some((m) => m.severity === 2)).toBe(true);

    const barrelImport = await lintSnippet(
      `import { IssuerFilingsTab } from '@/features/filings';\nexport const x = IssuerFilingsTab;\n`,
      'src/features/issuers/pages/Sample.tsx',
    );
    expect(barrelImport.filter((m) => m.severity === 2)).toEqual([]);

    const intraFeatureRelative = await lintSnippet(
      `import { issuerKeys } from '../queries';\nexport const x = issuerKeys;\n`,
      'src/features/issuers/pages/Sample.tsx',
    );
    expect(intraFeatureRelative.filter((m) => m.severity === 2)).toEqual([]);
  });
});
