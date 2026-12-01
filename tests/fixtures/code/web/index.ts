import { render } from "./view";
import * as path from "node:path";

export interface Greeter {
  greet(name: string): string;
}

export class Console implements Greeter {
  greet(name: string): string {
    return render(path.basename(name));
  }
}

export const shout = (text: string): string => text.toUpperCase();

export function start(): void {
  const console = new Console();
  console.greet(shout("hi"));
}
