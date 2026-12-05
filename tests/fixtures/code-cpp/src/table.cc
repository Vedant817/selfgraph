#include "store/api.h"

namespace store {

struct Table::Rep {
  int Weight() const { return 1; }
};

Table::Table() : rep_(nullptr), count_(0) {}

void Table::Add(const std::string& key) {
  count_ += rep_->Weight();
}

STORE_INLINE int
Table::Count() const {
  return count_;
}

int Table::Size(int scale) const { return count_ * scale; }

std::string TableName(const std::string& base) { return base + ".tbl"; }

}  // namespace store
