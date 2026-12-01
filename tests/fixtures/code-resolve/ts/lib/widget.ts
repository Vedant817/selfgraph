export class Widget {
  render(): number {
    return 2;
  }

  run(): number {
    return this.render();
  }
}

export default function make(): Widget {
  return new Widget();
}
