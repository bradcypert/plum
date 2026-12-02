const modules = document.querySelector(".api-browse");
const wide = window.matchMedia("(min-width: 801px)");
function syncModuleList() {
  modules.open = wide.matches;
}
syncModuleList();
wide.addEventListener("change", syncModuleList);
document.addEventListener("keydown", (event) => {
  if (event.key === "/" && !event.altKey && !event.ctrlKey && !event.metaKey &&
      !event.target.closest("input, textarea, select, [contenteditable]")) {
    event.preventDefault();
    document.getElementById("q").focus();
  }
});
