const express = require("express");
const { Pool } = require("pg");

const pool = new Pool({
  host: process.env.DB_HOST || "localhost",
  port: parseInt(process.env.DB_PORT || "5432", 10),
  database: process.env.DB_NAME || "appdb",
  user: process.env.DB_USER || "postgres",
  password: process.env.DB_PASSWORD || "postgres",
});

const app = express();
app.use(express.json());

// نحاول كذا مرة لحد ما الداتا بيز تجهز
async function initDb(retries = 15) {
  for (let i = 0; i < retries; i++) {
    try {
      await pool.query(
        "CREATE TABLE IF NOT EXISTS notes (id SERIAL PRIMARY KEY, text TEXT NOT NULL)"
      );
      return;
    } catch (err) {
      if (i === retries - 1) throw err;
      await new Promise((r) => setTimeout(r, 2000));
    }
  }
}

app.get("/", (req, res) => res.json({ message: "Node demo app is running" }));

app.get("/health", async (req, res) => {
  try {
    await pool.query("SELECT 1");
    res.json({ status: "ok", db: "connected" });
  } catch (err) {
    res.status(500).json({ status: "error", db: "disconnected" });
  }
});

app.post("/notes", async (req, res) => {
  const text = req.body && req.body.text;
  if (!text) return res.status(422).json({ error: "text is required" });
  const r = await pool.query("INSERT INTO notes (text) VALUES ($1) RETURNING id", [text]);
  res.json({ id: r.rows[0].id, text });
});

app.get("/notes", async (req, res) => {
  const r = await pool.query("SELECT id, text FROM notes ORDER BY id");
  res.json(r.rows);
});

module.exports = { app, initDb, pool };

if (require.main === module) {
  const port = parseInt(process.env.PORT || "3000", 10);
  initDb()
    .then(() => app.listen(port, "0.0.0.0", () => console.log(`Listening on ${port}`)))
    .catch((err) => {
      console.error("Failed to start:", err.message);
      process.exit(1);
    });
}
