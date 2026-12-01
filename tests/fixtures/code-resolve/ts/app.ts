import make, { Widget as W } from "./lib/widget";
import { helper } from "@lib/index";
import * as h from "./lib/helpers.js";

interface Runner {
  run(): number;
}

class Service implements Runner {
  private w: W = new W();

  constructor(private other: W) {}

  run(): number {
    return this.w.run() + this.other.render();
  }
}

export function main(service: Service): number {
  const w = new W();
  w.run();
  make().render();
  return helper() + h.helper() + service.run();
}

export function untyped(thing: any): number {
  return thing.run();
}
