package app

import app.util.AligningHelper
import app.util.Formatter
import app.util.shout

class Builder {
  fun newParagraph(): Int = 1

  fun build(text: String): Int {
    fun newParagraph(level: Int): Int = level
    newParagraph(2)
    newParagraph()
    val helper = AligningHelper(text)
    helper.align()
    if (!check(text)) return 0
    text.shout()
    return Formatter.format(text).length
  }

  fun check(text: String): Boolean = text.isEmpty()
}
