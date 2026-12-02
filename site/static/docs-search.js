const commonWords = new Set(["a", "an", "and", "for", "how", "i", "in", "of", "the", "to", "with"]);

function searchWords(text) {
  return text.replace(/([a-z0-9])([A-Z])/g, "$1 $2").toLowerCase().match(/[a-z0-9]+/g) || [];
}

function rankDocs(index, query, channel) {
  const words = [...new Set(searchWords(query).filter((word) => !commonWords.has(word)))];
  if (!words.length) return [];
  const phrase = words.join(" ");
  const docs = (index[channel] || index.development).concat(index.guides);
  return docs.flatMap((entry) => {
    const title = searchWords(entry.title);
    const page = searchWords(entry.page);
    const text = searchWords(entry.text);
    const matches = words.map((word) => {
      if (title.includes(word)) return 16;
      if (page.includes(word)) return 5;
      return text.includes(word) ? 2 : 0;
    });
    if (matches.includes(0)) return [];
    const phraseBonus = title.join(" ").includes(phrase) ? 8 : 0;
    return [{ entry, score: matches.reduce((a, b) => a + b, 0) + phraseBonus }];
  }).sort((a, b) => b.score - a.score).slice(0, 30).map(({ entry }) => entry);
}

if (typeof module !== "undefined") module.exports = { rankDocs };

if (typeof document !== "undefined") {
  const form = document.querySelector("[data-search-page]");
  if (form) {
    const params = new URLSearchParams(window.location.search);
    const query = params.get("q")?.trim() || "";
    const input = form.elements.q;
    const channel = form.elements.channel;
    input.value = query;
    if (channel && params.get("channel") === "stable") channel.value = "stable";

    if (query) {
      const status = document.querySelector("[data-search-status]");
      const results = document.querySelector("[data-search-results]");
      status.textContent = "Searching…";
      fetch("/search-index.json").then((response) => {
        if (!response.ok) throw new Error("Search index unavailable");
        return response.json();
      }).then((index) => {
        const matches = rankDocs(index, query, channel?.value || "development");
        status.textContent = matches.length ? `Showing ${matches.length} result${matches.length === 1 ? "" : "s"}.`
          : "No results. Try a shorter query or a function name.";
        for (const match of matches) {
          const item = document.createElement("li");
          const link = document.createElement("a");
          link.href = match.url;
          link.textContent = match.title;
          item.append(link);
          if (match.page !== match.title) {
            const context = document.createElement("span");
            context.className = "result-context";
            context.textContent = match.page;
            item.append(context);
          }
          if (match.text) {
            const snippet = document.createElement("p");
            snippet.textContent = match.text.length > 180 ? match.text.slice(0, 177) + "…" : match.text;
            item.append(snippet);
          }
          results.append(item);
        }
      }).catch(() => {
        status.textContent = "Search is unavailable. Try again or browse the guides and API.";
      });
    }
  }
}
