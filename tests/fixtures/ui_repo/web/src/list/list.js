// Renders a list of note titles into a container.
function renderList(container, titles) {
  container.replaceChildren(...titles.map((t) => Object.assign(document.createElement("li"), { textContent: t })));
}
