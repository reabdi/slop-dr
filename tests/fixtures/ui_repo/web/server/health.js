// Health endpoint handler for the notes server.
function health(req, res) {
  res.end("ok");
}
module.exports = { health };
