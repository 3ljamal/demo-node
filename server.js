const path = require("path");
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
app.use(express.static(path.join(__dirname, "public")));

// أي خطأ في الداتا بيز يرجّع 500 بدل ما التطبيق يقع
const h = (fn) => (req, res) =>
  fn(req, res).catch((err) => {
    console.error(err.message);
    res.status(500).json({ error: "server error" });
  });

// نحاول كذا مرة لحد ما الداتا بيز تجهز
async function initDb(retries = 15) {
  for (let i = 0; i < retries; i++) {
    try {
      await pool.query(
        "CREATE TABLE IF NOT EXISTS notes (id SERIAL PRIMARY KEY, text TEXT NOT NULL, created_at TIMESTAMPTZ DEFAULT now())"
      );
      return;
    } catch (err) {
      if (i === retries - 1) throw err;
      await new Promise((r) => setTimeout(r, 2000));
    }
  }
}

app.get("/health", async (req, res) => {
  try {
    await pool.query("SELECT 1");
    res.json({ status: "ok", db: "connected" });
  } catch (err) {
    res.status(500).json({ status: "error", db: "disconnected" });
  }
});

app.get("/notes", h(async (req, res) => {
  const r = await pool.query("SELECT id, text, created_at FROM notes ORDER BY id DESC");
  res.json(r.rows);
}));

app.post("/notes", h(async (req, res) => {
  const text = req.body && typeof req.body.text === "string" ? req.body.text.trim() : "";
  if (!text) return res.status(422).json({ error: "text is required" });
  const r = await pool.query(
    "INSERT INTO notes (text) VALUES ($1) RETURNING id, text, created_at",
    [text.slice(0, 500)]
  );
  res.json(r.rows[0]);
}));

app.delete("/notes/:id", h(async (req, res) => {
  const id = parseInt(req.params.id, 10);
  if (!Number.isInteger(id)) return res.status(400).json({ error: "bad id" });
  await pool.query("DELETE FROM notes WHERE id = $1", [id]);
  res.json({ deleted: id });
}));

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
