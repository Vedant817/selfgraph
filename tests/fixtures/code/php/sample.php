<?php

namespace Fixture;

use Foo\Bar;

class Sample
{
    public function greet(): string
    {
        return $this->format(Bar::name());
    }

    private function format(string $name): string
    {
        return strtoupper($name);
    }
}
