module Fixture

using LinearAlgebra
using Base.Iterators: take
import Statistics as Stats
include("helpers.jl")

abstract type Shape end

struct Circle <: Shape
    r::Float64
end

mutable struct Counter{T}
    n::T
end

Base.length(c::Counter) = c.n

function area(c::Circle)::Float64
    return pi * c.r^2
end

scale(c::Circle, k) = Circle(c.r * k)

macro twice(ex)
    return :($(esc(ex)); $(esc(ex)))
end

function main(f)
    c = Circle(1.0)
    @twice area(c)
    f(c)
    shout.([c])
    Base.@show norm([c.r])
end

end
