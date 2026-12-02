@Entity
@Table(name = "events")
class Event {}
@Entity
class Log {}
@Entity
@Table(name = tableName())
class Dynamic {}
@Entity
@jakarta.persistence.Table(name = tableName())
class Scoped {}
