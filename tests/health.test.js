const test = require("node:test");
const assert = require("node:assert");
const { app, initDb, pool } = require("../server");

test("GET /health returns db connected", async () => {
  await initDb();
  const server = app.listen(0);
  const { port } = server.address();
  try {
    const r = await fetch(`http://127.0.0.1:${port}/health`);
    assert.strictEqual(r.status, 200);
    const body = await r.json();
    assert.strictEqual(body.db, "connected");
  } finally {
    server.close();
    await pool.end();
  }
});
