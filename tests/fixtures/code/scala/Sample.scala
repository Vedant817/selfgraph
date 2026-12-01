package fixture

import scala.collection.mutable

object Sample {
  def greet(name: String): String = format(name)

  def format(name: String): String = name.toUpperCase

  trait Named {
    def name: String
  }
}
