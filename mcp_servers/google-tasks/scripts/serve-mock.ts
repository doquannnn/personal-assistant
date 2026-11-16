// The MCP server (HTTP) against the in-memory fake Google Tasks API, for trying the agent
// without a Google account. Data lives only in this process: restart = empty.
//   node scripts/serve-mock.ts          (compose: PA_GTASKS_MOCK=1 ./start.sh)
import { startMock } from '../test/mock-google.ts';

const mock = await startMock();
Object.assign(process.env, {
  GTASKS_API_BASE: mock.base,
  GOOGLE_TOKEN_URL: mock.tokenUrl,
  GOOGLE_CLIENT_ID: 'mock',
  GOOGLE_CLIENT_SECRET: 'mock',
  GOOGLE_REFRESH_TOKEN: 'mock',
});
console.error(`google-tasks-mcp: MOCK Google Tasks API at ${mock.base} (in memory, not your account)`);
process.argv.push('--http');
// Dynamic import: google-tasks.ts reads GTASKS_API_BASE when it is first loaded.
await import('../src/server.ts');
