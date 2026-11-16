// Print every list and open task as JSON, read THROUGH the running MCP server (read-only tools).
//   ./dc exec -T google-tasks node scripts/dump.ts            (MCP_URL defaults to this container's server)
//   ./dc exec -T google-tasks node scripts/dump.ts --count    just {"lists": n, "tasks": n}
process.env.MCP_URL ??= `http://127.0.0.1:${process.env.PORT ?? 8730}/mcp`;
const { connect } = await import('./mcp-client.ts');

const { call, close } = await connect();
try {
  const lists = await call<{ id: string; title: string }[]>('find-tasklists');
  const out = [];
  for (const l of lists) {
    const { tasks } = await call('find-tasks', { tasklist: l.id });
    out.push({
      title: l.title,
      tasks: tasks.map((t: any) => ({ id: t.id, title: t.title, due: t.due, notes: t.notes, parentId: t.parentId })),
    });
  }
  if (process.argv.includes('--count')) {
    console.log(JSON.stringify({ lists: out.length, tasks: out.reduce((n, l) => n + l.tasks.length, 0) }));
  } else console.log(JSON.stringify(out, null, 2));
} finally {
  await close();
}
