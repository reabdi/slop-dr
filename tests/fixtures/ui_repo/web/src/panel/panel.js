// Reveals the message when the button is clicked.
document.querySelector('[data-testid="reveal"]').addEventListener("click", () => {
  document.querySelector('[data-testid="message"]').hidden = false;
});
