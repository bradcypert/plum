"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { rankDocs } = require("../site/static/docs-search.js");
const index = JSON.parse(fs.readFileSync(path.join(process.argv[2], "search-index.json")));
const search = (query, channel = "development") => rankDocs(index, query, channel).map(({ url }) => url);

assert.equal(search("read a file")[0], "/api/Os.html#read_file");
assert(search("parse JSON").slice(0, 5).includes("/api/prelude.html#json_parse"));
assert(search("parse JSON").slice(0, 5).includes("/json-cli/#read-a-file-and-parse-json"));
assert(search("format on save").includes("/tooling/#formatting"));
assert.deepEqual(search("  "), []);
assert.deepEqual(search("noSuchPlumDeclarationEver"), []);
assert(search("read file").every((url) => !url.startsWith("/api/stable/")));
if (index.stable.length) {
  assert.equal(search("read file", "stable")[0], "/api/stable/Os.html#read_file");
  assert(search("parse JSON", "stable").every((url) =>
    !url.startsWith("/api/") || url.startsWith("/api/stable/")));
}
console.log("site search: task queries find guides and the selected API edition");
