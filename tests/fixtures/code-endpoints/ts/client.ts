import axios from "axios";

export async function loadUser(id: string): Promise<void> {
  await fetch("/users/42", { method: "PATCH" });
  await fetch(`/users/${id}`);
  await fetch("https://api.example.com/orders", { method: "POST" });
  await fetch("/orders", options);
  await axios.delete("/items/7?force=1");
}

export async function health(): Promise<void> {
  await fetch("/health");
}
