const http = require("node:http");
const fs = require("node:fs");
const path = require("node:path");

const PORT = Number(process.env.PORT || 8080);
const HOST = process.env.K_SERVICE ? "0.0.0.0" : "127.0.0.1";

const ROOT = __dirname;
const ROUTES = {
  "/": { file: path.join(ROOT, "ui", "index.html"), type: "text/html; charset=utf-8" },
  "/index.html": { file: path.join(ROOT, "ui", "index.html"), type: "text/html; charset=utf-8" },
  "/aryx_snapshot.json": { file: path.join(ROOT, "ui", "aryx_snapshot.json"), type: "application/json; charset=utf-8" },
  "/cricket_ontology.ttl": { file: path.join(ROOT, "ontology", "cricket_ontology.ttl"), type: "text/turtle; charset=utf-8" },
};

const server = http.createServer((req, res) => {
  const urlPath = (req.url || "/").split("?")[0];

  if (urlPath === "/healthz") {
    res.writeHead(200, { "Content-Type": "application/json; charset=utf-8" });
    res.end(JSON.stringify({ status: "ok" }));
    return;
  }

  const route = ROUTES[urlPath];
  if (!route) {
    res.writeHead(404, { "Content-Type": "text/plain; charset=utf-8" });
    res.end("Not Found");
    return;
  }

  fs.readFile(route.file, (err, content) => {
    if (err) {
      res.writeHead(500, { "Content-Type": "text/plain; charset=utf-8" });
      res.end("Internal Server Error");
      return;
    }
    res.writeHead(200, {
      "Content-Type": route.type,
      "Cache-Control": "public, max-age=300",
    });
    res.end(content);
  });
});

server.listen(PORT, HOST, () => {
  console.log(`Cricket-on-Aryx Studio listening at http://localhost:${PORT}`);
});
