require "json"
require_relative "helpers"

module Fixture
  class Sample
    def greet(name)
      format(name)
    end

    def self.build
      new
    end
  end
end
