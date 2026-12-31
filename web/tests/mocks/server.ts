import { setupServer } from 'msw/node';

/**
 * Shared MSW server instance for Vitest unit and integration tests.
 * Feature test suites register route handlers via `server.use(...)`.
 */
export const server = setupServer();
