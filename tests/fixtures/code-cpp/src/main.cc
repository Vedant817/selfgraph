#include "store/api.h"

using store::Table;

int run() {
  Table* table = new Table();
  table->Add(store::TableName("a"));
  table->Size();
  return table->Count();
}
