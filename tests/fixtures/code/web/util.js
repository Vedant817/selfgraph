const fs = require("fs");

class Loader {
  read = (file) => load(file);
}

function load(file) {
  return fs.readFileSync(file, "utf8");
}

module.exports = { load, Loader };
