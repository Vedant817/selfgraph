class Note {
  static tableName = "notes";
}
function use() {
  Note.findOne();
  Note.destroy();
}
