const { add } = require("./math");
const math = require("./math");

function total() {
  return add(1, 2) + math.add(3, 4);
}

module.exports = total;
