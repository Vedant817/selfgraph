package fixture

import kotlin.math.max

interface Greeter {
    fun greet(): String
}

class Sample : Greeter {
    override fun greet(): String {
        return max(1, 2).toString()
    }
}

fun String.shout(): String = uppercase()
