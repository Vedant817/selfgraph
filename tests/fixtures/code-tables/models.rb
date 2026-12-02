class Record
  self.table_name = "records"
end

def use
  Record.where(active: true)
  Record.create()
  Record.save()
end
