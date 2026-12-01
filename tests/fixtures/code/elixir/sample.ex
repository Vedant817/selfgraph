defmodule Fixture.Sample do
  alias Fixture.Helpers

  def greet(name), do: Helpers.format(name)

  defp private_greet do
    greet("elixir")
  end
end
