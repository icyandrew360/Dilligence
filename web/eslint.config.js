import path from 'node:path';
import { fileURLToPath } from 'node:url';
import js from '@eslint/js';
import globals from 'globals';
import reactHooks from 'eslint-plugin-react-hooks';
import reactRefresh from 'eslint-plugin-react-refresh';
import tseslint from 'typescript-eslint';

const rootDir = path.dirname(fileURLToPath(import.meta.url));
const srcDir = path.join(rootDir, 'src');

/**
 * Resolve an import specifier (`@/...` or relative `./`/`../`) to a POSIX path
 * relative to `web/src/` (e.g. `features/issuers/api`), or `null` for external packages.
 */
function resolveSrcRelativeTarget(importerFilename, specifier) {
  if (typeof specifier !== 'string') {
    return null;
  }

  let resolvedAbs;
  if (specifier.startsWith('@/')) {
    resolvedAbs = path.resolve(srcDir, specifier.slice(2));
  } else if (specifier.startsWith('.')) {
    resolvedAbs = path.resolve(path.dirname(importerFilename), specifier);
  } else {
    return null;
  }

  const rel = path.relative(srcDir, resolvedAbs);
  if (rel.startsWith('..') || path.isAbsolute(rel)) {
    return null;
  }
  return rel.split(path.sep).join('/');
}

/**
 * Architectural boundary ESLint plugin mirroring `tests/core/test_architecture_boundaries.py`.
 * Enforces the `core -> components -> features` DAG and feature barrel encapsulation
 * for both `@/` alias imports and relative imports.
 */
const architecturePlugin = {
  rules: {
    'enforce-boundaries': {
      meta: {
        type: 'problem',
        docs: {
          description:
            'Enforce Section 1.3 vertical-slice boundaries: core -> components -> features and feature index.ts barrels.',
        },
        schema: [],
      },
      create(context) {
        const filename = context.filename;
        const importerRel = path.relative(srcDir, filename).split(path.sep).join('/');
        if (importerRel.startsWith('..') || path.isAbsolute(importerRel)) {
          return {};
        }

        const importerParts = importerRel.split('/');
        const importerLayer = importerParts[0];
        const importerFeature = importerLayer === 'features' ? importerParts[1] : null;

        function checkSpecifier(node, specifier) {
          const targetRel = resolveSrcRelativeTarget(filename, specifier);
          if (!targetRel) {
            return;
          }

          const cleanTarget = targetRel.replace(/\.(ts|tsx|js|jsx)$/, '');
          const targetParts = cleanTarget.split('/');
          const targetLayer = targetParts[0];

          if (
            importerLayer === 'core' &&
            (targetLayer === 'components' || targetLayer === 'features')
          ) {
            context.report({
              node,
              message: `Architecture boundary violation: src/core/ must never import from src/${targetLayer}/ ("${specifier}").`,
            });
            return;
          }

          if (importerLayer === 'components' && targetLayer === 'features') {
            context.report({
              node,
              message: `Architecture boundary violation: src/components/ must never import from src/features/ ("${specifier}").`,
            });
            return;
          }

          if (targetLayer === 'features' && targetParts.length >= 2) {
            const targetFeature = targetParts[1];
            const subpath = targetParts.slice(2);
            const isBarrel =
              subpath.length === 0 || (subpath.length === 1 && subpath[0] === 'index');

            if (!isBarrel && importerFeature !== targetFeature) {
              context.report({
                node,
                message: `Architecture boundary violation: import from "@/features/${targetFeature}" barrel instead of reaching into feature internals ("${specifier}").`,
              });
            }
          }
        }

        return {
          ImportDeclaration(node) {
            checkSpecifier(node.source, node.source.value);
          },
          ExportNamedDeclaration(node) {
            if (node.source) {
              checkSpecifier(node.source, node.source.value);
            }
          },
          ExportAllDeclaration(node) {
            if (node.source) {
              checkSpecifier(node.source, node.source.value);
            }
          },
          ImportExpression(node) {
            if (node.source.type === 'Literal') {
              checkSpecifier(node.source, node.source.value);
            }
          },
        };
      },
    },
  },
};

export default tseslint.config(
  {
    ignores: ['dist/**', 'node_modules/**', 'src/core/api/generated/**'],
  },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ['**/*.{ts,tsx}'],
    languageOptions: {
      ecmaVersion: 2022,
      globals: {
        ...globals.browser,
        ...globals.es2022,
      },
    },
    plugins: {
      'react-hooks': reactHooks,
      'react-refresh': reactRefresh,
      architecture: architecturePlugin,
    },
    rules: {
      ...reactHooks.configs.recommended.rules,
      'react-refresh/only-export-components': ['warn', { allowConstantExport: true }],
      'architecture/enforce-boundaries': 'error',
    },
  },
  {
    files: ['src/core/**/*.{ts,tsx}'],
    rules: {
      'no-restricted-imports': [
        'error',
        {
          patterns: [
            {
              group: ['@/components', '@/components/*', '**/components', '**/components/*'],
              message: 'src/core/ must never import from src/components/.',
            },
            {
              group: ['@/features', '@/features/*', '**/features', '**/features/*'],
              message: 'src/core/ must never import from src/features/.',
            },
          ],
        },
      ],
    },
  },
  {
    files: ['src/components/**/*.{ts,tsx}'],
    rules: {
      'no-restricted-imports': [
        'error',
        {
          patterns: [
            {
              group: ['@/features', '@/features/*', '**/features', '**/features/*'],
              message: 'src/components/ must never import from src/features/.',
            },
          ],
        },
      ],
    },
  },
  {
    files: ['src/**/*.{ts,tsx}'],
    rules: {
      'no-restricted-imports': [
        'error',
        {
          patterns: [
            {
              group: ['@/features/*/*'],
              message:
                'Cross-feature imports must use the "@/features/<feature>" index.ts barrel.',
            },
          ],
        },
      ],
    },
  },
  {
    files: ['scripts/**/*.mjs', 'vite.config.ts', 'eslint.config.js'],
    languageOptions: {
      globals: {
        ...globals.node,
      },
    },
  },
);
