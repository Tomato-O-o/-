CREATE TABLE IF NOT EXISTS media (
    sha TEXT PRIMARY KEY, technical TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS film (
    version TEXT PRIMARY KEY, name TEXT NOT NULL, sha TEXT NOT NULL REFERENCES media,
    category TEXT NOT NULL, snapshot TEXT NOT NULL, scanned TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS film_sha ON film(sha);
CREATE TABLE IF NOT EXISTS current_file (
    name TEXT PRIMARY KEY, version TEXT NOT NULL REFERENCES film
);
CREATE TABLE IF NOT EXISTS shot (
    version TEXT NOT NULL REFERENCES film, pos INTEGER NOT NULL, asset TEXT,
    start_ms INTEGER, stop_ms INTEGER, detail TEXT NOT NULL, PRIMARY KEY(version,pos)
);
CREATE INDEX IF NOT EXISTS shot_source ON shot(asset,start_ms,stop_ms);
CREATE TABLE IF NOT EXISTS scan (
    id INTEGER PRIMARY KEY, at TEXT NOT NULL, report TEXT NOT NULL
);
-- Only a trusted backend may supply these records. HTTP cannot write rights or evidence.
CREATE TABLE IF NOT EXISTS rights (
    shop TEXT NOT NULL, asset TEXT NOT NULL, purpose TEXT NOT NULL, revision INTEGER NOT NULL,
    starts INTEGER NOT NULL, expires INTEGER NOT NULL, source TEXT NOT NULL,
    active INTEGER NOT NULL CHECK(active IN (0,1)), PRIMARY KEY(shop,asset,purpose,revision)
);
CREATE TABLE IF NOT EXISTS evidence (
    version TEXT NOT NULL REFERENCES film, shop TEXT NOT NULL, item TEXT NOT NULL,
    facts TEXT NOT NULL, revision INTEGER NOT NULL, expires INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('通用成片','商品专属','可调整底片')),
    proof TEXT NOT NULL, PRIMARY KEY(version,shop,item,revision)
);
CREATE TABLE IF NOT EXISTS usage (
    shop TEXT NOT NULL, item TEXT NOT NULL, sha TEXT NOT NULL, version TEXT NOT NULL REFERENCES film,
    action TEXT NOT NULL, request TEXT NOT NULL, receipt TEXT NOT NULL, at TEXT NOT NULL,
    PRIMARY KEY(shop,request)
);
CREATE INDEX IF NOT EXISTS used_media ON usage(shop,item,sha);
CREATE TABLE IF NOT EXISTS topic (
    id TEXT NOT NULL, revision INTEGER NOT NULL, snapshot TEXT NOT NULL, PRIMARY KEY(id,revision)
);
CREATE TABLE IF NOT EXISTS job (
    id TEXT PRIMARY KEY, plan TEXT NOT NULL, revision INTEGER NOT NULL, spec TEXT NOT NULL,
    stage TEXT NOT NULL, lease TEXT, until INTEGER, receipt TEXT, UNIQUE(plan,revision,spec)
);
