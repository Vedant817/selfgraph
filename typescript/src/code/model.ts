export interface Span {
  start: number;
  end: number;
  line: number;
  column: number;
  end_line: number;
  end_column: number;
}

export interface Declaration {
  kind: string;
  name: string;
  qualified: string;
  parent: number | null;
  span: Span;
  signature: string;
  excerpt: string;
}

export interface SourceFile {
  root: number;
  path: string;
  source_id: string;
  language: string;
  text: string;
}

export interface FileModel {
  source: SourceFile;
  lines: number;
  declarations: Declaration[];
}
